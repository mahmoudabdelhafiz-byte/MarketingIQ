"""WhatsApp conversations (through Kapso) next to email replies, plus WhatsApp alerts to admins.

Rules this module keeps:
- No cold WhatsApp. A conversation exists only when the person wrote first, or when a user
  starts one with an approved template for someone who agreed (for example in an email reply).
- Free-form messages only inside WhatsApp's 24-hour window after the person's last message;
  outside it, only an approved template can be sent.
- Every outgoing message is sent by a person pressing Send; AI only suggests the text.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.application.errors import AuthorizationError, ConflictError, NotFoundError
from marketingiq.application.plans import AI, ensure_allowance
from marketingiq.application.prompt_runner import PromptRunError, PromptRunner
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import AuditLog, MembershipRole, OrganizationCompany, Product
from marketingiq.domain.whatsapp import (
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppDirection,
    WhatsAppMessage,
)
from marketingiq.infrastructure.kapso import KapsoClient, KapsoError, digits, parse_events
from marketingiq.prompts import load_prompt

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)
WHATSAPP_AI_ACTION = "whatsapp.ai_reply"
ALERT_EVERY = {"approvals": timedelta(hours=6), "tenders": timedelta(hours=20)}
STATUS_ORDER = {"sent": 1, "delivered": 2, "read": 3}

ClientFactory = Callable[[str], KapsoClient]


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def window_open(conversation: WhatsAppConversation, now: datetime) -> bool:
    last = _aware(conversation.last_inbound_at)
    return last is not None and now - last < WINDOW


def _phone(value: str | None) -> str:
    number = digits(value)
    if not 8 <= len(number) <= 15:
        raise ConflictError("WHATSAPP_PHONE_INVALID")
    return number


class WhatsAppService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        cipher: TokenCipher,
        *,
        public_base_url: str | None = None,
        client_factory: ClientFactory | None = None,
        runner: PromptRunner | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.cipher = cipher
        self.base_url = (public_base_url or "").rstrip("/")
        self.client_factory = client_factory or KapsoClient
        self._runner = runner
        self.clock = clock

    @property
    def org_id(self) -> str:
        return self.tenant.organization_id

    # ------------------------------------------------------------------ connection

    def connection(self) -> WhatsAppConnection | None:
        return self.session.scalar(
            select(WhatsAppConnection).where(WhatsAppConnection.organization_id == self.org_id)
        )

    def describe(self) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        item = self.connection()
        if item is None:
            return {"connected": False}
        return {
            "connected": True,
            "active": item.active,
            "phone_number_id": item.phone_number_id,
            "display_number": item.display_number,
            "webhook_registered": item.webhook_registered,
            "webhook_url": self._webhook_url(item),
            "intro_template": item.intro_template,
            "alerts_template": item.alerts_template,
            "template_language": item.template_language,
            "alerts_phone": item.alerts_phone,
            "last_inbound_at": item.last_inbound_at,
            "last_error": item.last_error,
        }

    def save(self, values: dict[str, Any]) -> dict[str, Any]:
        self._admin()
        item = self.connection()
        api_key = (values.get("api_key") or "").strip()
        phone_number_id = (values.get("phone_number_id") or "").strip()
        if item is None:
            if not api_key or not phone_number_id:
                raise ConflictError("WHATSAPP_KEY_AND_NUMBER_REQUIRED")
            secret = secrets.token_urlsafe(32)
            item = WhatsAppConnection(
                organization_id=self.org_id,
                api_key_encrypted=self.cipher.encrypt(api_key),
                phone_number_id=phone_number_id[:64],
                webhook_token=secrets.token_urlsafe(24),
                webhook_secret_encrypted=self.cipher.encrypt(secret),
            )
            self.session.add(item)
        else:
            if api_key:
                item.api_key_encrypted = self.cipher.encrypt(api_key)
                item.webhook_registered = False
            if phone_number_id and phone_number_id != item.phone_number_id:
                item.phone_number_id = phone_number_id[:64]
                item.webhook_registered = False
        item.display_number = (values.get("display_number") or "").strip()[:32] or None
        for field in ("intro_template", "alerts_template"):
            name = (values.get(field) or "").strip()
            setattr(item, field, name[:120] or None)
        item.template_language = (values.get("template_language") or "en").strip()[:10] or "en"
        alerts = (values.get("alerts_phone") or "").strip()
        item.alerts_phone = _phone(alerts) if alerts else None
        if values.get("active") is not None:
            item.active = bool(values["active"])
        self.session.flush()
        if not item.webhook_registered:
            self._register(item)
        return self.describe()

    def disconnect(self) -> None:
        self._admin()
        item = self.connection()
        if item is not None:
            self.session.delete(item)
            self.session.flush()

    def _register(self, item: WhatsAppConnection) -> None:
        if not self.base_url:
            item.last_error = "The public app address is not set, so Kapso can't reach ReachFits."
            return
        try:
            client = self.client_factory(self.cipher.decrypt(item.api_key_encrypted))
            client.register_webhook(
                item.phone_number_id,
                self._webhook_url(item),
                self.cipher.decrypt(item.webhook_secret_encrypted),
            )
        except KapsoError as error:
            item.last_error = f"{error.code}: {error.detail}"[:300]
            return
        item.webhook_registered = True
        item.last_error = None

    def _webhook_url(self, item: WhatsAppConnection) -> str | None:
        return f"{self.base_url}/webhooks/whatsapp/{item.webhook_token}" if self.base_url else None

    def _client(self) -> tuple[WhatsAppConnection, KapsoClient]:
        item = self.connection()
        if item is None or not item.active:
            raise ConflictError("WHATSAPP_NOT_CONNECTED")
        try:
            key = self.cipher.decrypt(item.api_key_encrypted)
        except TokenCipherError:
            raise ConflictError("WHATSAPP_KEY_UNREADABLE") from None
        return item, self.client_factory(key)

    # ------------------------------------------------------------------ conversations

    def conversations(self, include_archived: bool = False) -> list[dict[str, Any]]:
        require_permission(self.tenant, Permission.READ)
        stmt = select(WhatsAppConversation).where(
            WhatsAppConversation.organization_id == self.org_id
        )
        if not include_archived:
            stmt = stmt.where(WhatsAppConversation.archived.is_(False))
        rows = self.session.scalars(
            stmt.order_by(WhatsAppConversation.last_message_at.desc()).limit(300)
        )
        now = self.clock()
        companies = self._company_names()
        return [self._conversation_output(c, now, companies) for c in rows]

    def conversation(self, conversation_id: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        item = self._conversation(conversation_id)
        messages = self.session.scalars(
            select(WhatsAppMessage)
            .where(WhatsAppMessage.conversation_id == item.id)
            .order_by(WhatsAppMessage.sent_at)
            .limit(500)
        )
        if item.unread:
            item.unread = False
            self.session.flush()
        out = self._conversation_output(item, self.clock(), self._company_names())
        out["messages"] = [
            {
                "id": m.id,
                "direction": m.direction,
                "body": m.body,
                "type": m.message_type,
                "template_name": m.template_name,
                "status": m.status,
                "error": m.error,
                "sent_at": m.sent_at,
            }
            for m in messages
        ]
        return out

    def update(self, conversation_id: str, values: dict[str, Any]) -> dict[str, Any]:
        require_permission(self.tenant, Permission.RECORD_ENGAGEMENT)
        item = self._conversation(conversation_id)
        if "contact_name" in values:
            item.contact_name = (values.get("contact_name") or "").strip()[:200] or None
        if "archived" in values and values["archived"] is not None:
            item.archived = bool(values["archived"])
        if values.get("organization_company_id"):
            company = self.session.scalar(
                select(OrganizationCompany).where(
                    OrganizationCompany.id == values["organization_company_id"],
                    OrganizationCompany.organization_id == self.org_id,
                )
            )
            if company is None:
                raise NotFoundError("Company not found")
            item.organization_company_id = company.id
        if values.get("product_id"):
            item.product_id = self._product(values["product_id"]).id
        self.session.flush()
        return self._conversation_output(item, self.clock(), self._company_names())

    def send(self, conversation_id: str, body: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.SEND_OUTBOUND_EMAIL)
        text = (body or "").strip()
        if not text:
            raise ConflictError("WHATSAPP_MESSAGE_EMPTY")
        item = self._conversation(conversation_id)
        now = self.clock()
        if not window_open(item, now):
            raise ConflictError("WHATSAPP_WINDOW_CLOSED")
        connection, client = self._client()
        try:
            wamid = client.send_text(connection.phone_number_id, item.wa_phone, text[:4096])
        except KapsoError as error:
            raise ConflictError(error.code) from None
        self._record_out(item, text[:4096], wamid, now, "text")
        return self.conversation(item.id)

    def start(
        self,
        phone: str,
        contact_name: str | None = None,
        *,
        inbound_reply_id: str | None = None,
        organization_company_id: str | None = None,
        consent_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Open a chat with someone who agreed to be contacted on WhatsApp, using the approved
        intro template (WhatsApp allows nothing else as a first message)."""
        require_permission(self.tenant, Permission.SEND_OUTBOUND_EMAIL)
        if not consent_confirmed:
            raise ConflictError("WHATSAPP_CONSENT_REQUIRED")
        number = _phone(phone)
        connection, client = self._client()
        if not connection.intro_template:
            raise ConflictError("WHATSAPP_INTRO_TEMPLATE_MISSING")
        now = self.clock()
        item = self._find_or_create(number, contact_name)
        if inbound_reply_id:
            item.inbound_reply_id = inbound_reply_id[:36]
        if organization_company_id:
            item.organization_company_id = organization_company_id[:36]
        name = (contact_name or item.contact_name or "").strip() or "there"
        try:
            wamid = client.send_template(
                connection.phone_number_id,
                number,
                connection.intro_template,
                connection.template_language,
                [name],
            )
        except KapsoError as error:
            raise ConflictError(error.code) from None
        self._record_out(
            item, f"[Template: {connection.intro_template}]", wamid, now, "template",
            template=connection.intro_template,
        )
        self.session.add(
            AuditLog(
                organization_id=self.org_id,
                actor_user_id=self.tenant.actor_user_id or None,
                action="whatsapp.conversation.started",
                entity_type="whatsapp_conversation",
                entity_id=item.id,
                metadata_json={"consent_confirmed": True, "template": connection.intro_template},
                created_at=now,
            )
        )
        self.session.flush()
        return self.conversation(item.id)

    def suggest(self, conversation_id: str) -> dict[str, str]:
        require_permission(self.tenant, Permission.SEND_OUTBOUND_EMAIL)
        item = self._conversation(conversation_id)
        runner = self._runner or PromptRunner.from_env()
        if not runner.configured:
            raise ConflictError("AI_NOT_CONFIGURED")
        ensure_allowance(self.session, self.org_id, AI)
        product = self._product(item.product_id) if item.product_id else self._first_product()
        history = list(
            self.session.scalars(
                select(WhatsAppMessage)
                .where(WhatsAppMessage.conversation_id == item.id)
                .order_by(WhatsAppMessage.sent_at.desc())
                .limit(12)
            )
        )[::-1]
        payload = {
            "product": {
                "name": product.name if product else None,
                "value_proposition": (product.value_proposition or "")[:1200] if product else "",
                "facts": (product.knowledge_base or "")[:3000] if product else "",
                "booking_link": product.booking_url if product else None,
            },
            "contact_name": item.contact_name,
            "conversation": [
                {"from": "contact" if m.direction == "INBOUND" else "us", "text": m.body[:800]}
                for m in history
                if m.message_type != "template"
            ],
        }
        try:
            result = runner.run(load_prompt("whatsapp-reply"), payload, max_tokens=500)
        except PromptRunError as error:
            raise ConflictError(f"AI_{error.code}") from None
        self.session.add(
            AuditLog(
                organization_id=self.org_id,
                actor_user_id=self.tenant.actor_user_id or None,
                action=WHATSAPP_AI_ACTION,
                entity_type="whatsapp_conversation",
                entity_id=item.id,
                metadata_json={
                    "source": "AI",
                    "prompt": result.prompt_ref,
                    "input_tokens": result.input_tokens or 0,
                    "output_tokens": result.output_tokens or 0,
                },
                created_at=self.clock(),
            )
        )
        self.session.flush()
        reply = str(result.data.get("reply") or "").strip()[:4096]
        return {"reply": reply, "language": str(result.data.get("language") or "en")[:5]}

    # ------------------------------------------------------------------ helpers

    def _admin(self) -> None:
        require_permission(self.tenant, Permission.READ)
        if self.tenant.role != MembershipRole.ORGANIZATION_ADMIN:
            raise AuthorizationError("Only organization admins can set up WhatsApp")

    def _conversation(self, conversation_id: str) -> WhatsAppConversation:
        item = self.session.scalar(
            select(WhatsAppConversation).where(
                WhatsAppConversation.id == conversation_id,
                WhatsAppConversation.organization_id == self.org_id,
            )
        )
        if item is None:
            raise NotFoundError("Conversation not found")
        return item

    def _find_or_create(self, number: str, name: str | None) -> WhatsAppConversation:
        return find_or_create_conversation(self.session, self.org_id, number, name)

    def _record_out(
        self,
        item: WhatsAppConversation,
        body: str,
        wamid: str | None,
        now: datetime,
        kind: str,
        template: str | None = None,
    ) -> None:
        self.session.add(
            WhatsAppMessage(
                organization_id=self.org_id,
                conversation_id=item.id,
                direction=WhatsAppDirection.OUTBOUND.value,
                wamid=wamid,
                message_type=kind,
                body=body,
                template_name=template,
                status="sent",
                sent_by_user_id=self.tenant.actor_user_id or None,
                sent_at=now,
            )
        )
        item.last_message_at = now
        item.last_preview = body[:200]
        self.session.flush()

    def _product(self, product_id: str) -> Product:
        product = self.session.scalar(
            select(Product).where(Product.id == product_id, Product.organization_id == self.org_id)
        )
        if product is None:
            raise NotFoundError("Product not found")
        return product

    def _first_product(self) -> Product | None:
        return self.session.scalar(
            select(Product)
            .where(Product.organization_id == self.org_id)
            .order_by(Product.created_at)
            .limit(1)
        )

    def _company_names(self) -> dict[str, str]:
        from marketingiq.domain.models import Company

        rows = self.session.execute(
            select(OrganizationCompany.id, Company.canonical_name)
            .join(Company, Company.id == OrganizationCompany.company_id)
            .where(OrganizationCompany.organization_id == self.org_id)
        )
        return {rid: name for rid, name in rows}

    def _conversation_output(
        self, item: WhatsAppConversation, now: datetime, companies: dict[str, str]
    ) -> dict[str, Any]:
        last_in = _aware(item.last_inbound_at)
        closes = last_in + WINDOW if last_in else None
        return {
            "id": item.id,
            "wa_phone": item.wa_phone,
            "contact_name": item.contact_name,
            "organization_company_id": item.organization_company_id,
            "company_name": companies.get(item.organization_company_id or ""),
            "product_id": item.product_id,
            "inbound_reply_id": item.inbound_reply_id,
            "last_message_at": item.last_message_at,
            "last_preview": item.last_preview,
            "unread": item.unread,
            "archived": item.archived,
            "window_open": window_open(item, now),
            "window_closes_at": closes if closes and closes > now else None,
        }


def find_or_create_conversation(
    session: Session, org_id: str, number: str, name: str | None
) -> WhatsAppConversation:
    item = session.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.organization_id == org_id,
            WhatsAppConversation.wa_phone == number,
        )
    )
    if item is None:
        item = WhatsAppConversation(organization_id=org_id, wa_phone=number)
        session.add(item)
    if name and not item.contact_name:
        item.contact_name = name.strip()[:200]
    session.flush()
    return item


# ---------------------------------------------------------------------- webhook


def handle_webhook(
    session: Session,
    token: str,
    raw_body: bytes,
    signature: str | None,
    event: str | None,
    cipher: TokenCipher,
    now: datetime | None = None,
) -> int:
    """Store inbound messages and delivery updates. Returns how many records changed.
    Raises AuthorizationError when the token or signature doesn't match."""
    import json

    from marketingiq.infrastructure.kapso import verify_signature

    connection = session.scalar(
        select(WhatsAppConnection).where(WhatsAppConnection.webhook_token == token[:64])
    )
    if connection is None:
        raise AuthorizationError("Unknown webhook")
    try:
        secret = cipher.decrypt(connection.webhook_secret_encrypted)
    except TokenCipherError:
        raise AuthorizationError("Webhook secret unreadable") from None
    if not verify_signature(raw_body, signature, secret):
        raise AuthorizationError("Bad signature")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return 0
    moment = now or _now()
    changed = 0
    for record in parse_events(event, payload):
        if record["phone_number_id"] and record["phone_number_id"] != connection.phone_number_id:
            continue
        kind = record["event"]
        if kind.endswith("message.received") or record["direction"] == "inbound":
            changed += _store_inbound(session, connection, record, moment)
        elif record["wamid"]:
            changed += _update_status(session, connection, record, kind)
    session.flush()
    return changed


def _store_inbound(
    session: Session, connection: WhatsAppConnection, record: dict[str, Any], now: datetime
) -> int:
    org_id = connection.organization_id
    if record["wamid"]:
        exists = session.scalar(
            select(func.count())
            .select_from(WhatsAppMessage)
            .where(
                WhatsAppMessage.organization_id == org_id, WhatsAppMessage.wamid == record["wamid"]
            )
        )
        if exists:
            return 0
    number = record["from"]
    if not number:
        return 0
    item = find_or_create_conversation(session, org_id, number, record.get("contact_name"))
    sent_at = now
    try:
        if record.get("timestamp"):
            sent_at = datetime.fromtimestamp(int(record["timestamp"]), UTC)
    except (TypeError, ValueError, OverflowError):
        sent_at = now
    body = record["body"] or f"[{record['type']}]"
    session.add(
        WhatsAppMessage(
            organization_id=org_id,
            conversation_id=item.id,
            direction=WhatsAppDirection.INBOUND.value,
            wamid=record["wamid"],
            message_type=record["type"],
            body=body,
            status="received",
            sent_at=sent_at,
        )
    )
    item.last_message_at = sent_at
    item.last_inbound_at = sent_at
    item.last_preview = body[:200]
    item.unread = True
    item.archived = False
    connection.last_inbound_at = now
    return 1


def _update_status(
    session: Session, connection: WhatsAppConnection, record: dict[str, Any], kind: str
) -> int:
    message = session.scalar(
        select(WhatsAppMessage).where(
            WhatsAppMessage.organization_id == connection.organization_id,
            WhatsAppMessage.wamid == record["wamid"],
        )
    )
    if message is None:
        return 0
    status = kind.rsplit(".", 1)[-1] if "." in kind else record["status"]
    if status == "failed":
        message.status = "failed"
        message.error = "WhatsApp did not deliver this message."
        return 1
    if STATUS_ORDER.get(status, 0) > STATUS_ORDER.get(message.status, 0):
        message.status = status
        return 1
    return 0


# ---------------------------------------------------------------------- admin alerts


def send_alert(
    session: Session,
    organization_id: str,
    kind: str,
    text: str,
    cipher: TokenCipher,
    now: datetime | None = None,
    client_factory: ClientFactory | None = None,
) -> bool:
    """WhatsApp an admin (approved alerts template, one text parameter), rate-limited per kind.
    Does nothing when the organization has no alerts number and template."""
    connection = session.scalar(
        select(WhatsAppConnection).where(WhatsAppConnection.organization_id == organization_id)
    )
    if (
        connection is None
        or not connection.active
        or not connection.alerts_phone
        or not connection.alerts_template
    ):
        return False
    moment = now or _now()
    sent = dict(connection.alerts_sent or {})
    last = sent.get(kind)
    if last:
        try:
            previous = _aware(datetime.fromisoformat(str(last)))
        except ValueError:
            previous = None
        if previous and moment - previous < ALERT_EVERY.get(kind, timedelta(hours=6)):
            return False
    try:
        client = (client_factory or KapsoClient)(cipher.decrypt(connection.api_key_encrypted))
        client.send_template(
            connection.phone_number_id,
            connection.alerts_phone,
            connection.alerts_template,
            connection.template_language,
            [text[:900]],
        )
    except (KapsoError, TokenCipherError) as error:
        connection.last_error = f"Alert not sent: {getattr(error, 'code', 'KEY')}"[:300]
        session.flush()
        return False
    sent[kind] = moment.isoformat()
    connection.alerts_sent = sent
    session.flush()
    return True


def approval_alerts(
    session: Session,
    cipher: TokenCipher,
    now: datetime | None = None,
    client_factory: ClientFactory | None = None,
) -> int:
    """For each organization with WhatsApp alerts: drafts waiting for approval."""
    from marketingiq.domain.agent import AgentItemStatus, AgentRun, AgentRunStatus

    orgs = list(
        session.scalars(
            select(WhatsAppConnection.organization_id).where(
                WhatsAppConnection.alerts_phone.is_not(None),
                WhatsAppConnection.alerts_template.is_not(None),
                WhatsAppConnection.active.is_(True),
            )
        )
    )
    sent = 0
    for org_id in orgs:
        runs = session.scalars(
            select(AgentRun).where(
                AgentRun.organization_id == org_id,
                AgentRun.status.in_([AgentRunStatus.RUNNING, AgentRunStatus.WAITING_APPROVAL]),
            )
        )
        waiting = sum(
            1
            for run in runs
            for item in run.items or []
            if item.get("status") == AgentItemStatus.DRAFT_READY
        )
        if not waiting:
            continue
        text = (
            f"{waiting} email draft{'' if waiting == 1 else 's'} waiting for your approval in "
            "ReachFits. Nothing is sent until you approve each one."
        )
        if send_alert(session, org_id, "approvals", text, cipher, now, client_factory):
            sent += 1
    return sent
