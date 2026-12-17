"""Each organization's own mailboxes: emails go out from them and replies are read from them.

Several mailboxes share the sending. Each has a daily limit; a new mailbox warms up (10 emails
the first day, 5 more each day) and is paused automatically when too many emails bounce.

Only the operator's own organization (``uses_platform_mailbox``) may use the server's SMTP and
IMAP settings. Every other organization must add its own mailbox before anything is sent, so one
customer can never send from another's address. Passwords are encrypted and never returned.
"""

from __future__ import annotations

import imaplib
import os
import re
import ssl
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.application.errors import ConflictError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.accounts import MailSecurity, OrganizationMailbox
from marketingiq.domain.engagement import EngagementEventType, OutreachEngagementEvent
from marketingiq.domain.follow_ups import FollowUpStatus, OutboundFollowUp
from marketingiq.domain.models import MembershipRole, Organization, User
from marketingiq.domain.outbound import OutboundMessage, OutboundSendAttempt, OutboundSendStatus
from marketingiq.infrastructure.outbound import SMTPEmailSender

TIMEOUT = 15
MAX_MAILBOXES = 20
MAX_DAILY_LIMIT = 200


def _cipher() -> TokenCipher | None:
    try:
        return TokenCipher(os.environ.get("AUTH_SECRET", ""))
    except TokenCipherError:
        return None


def _not_configured() -> SMTPEmailSender:
    return SMTPEmailSender(
        host="",
        port=587,
        username="",
        password="",
        from_email="",
        from_name="",
        use_ssl=False,
        starttls=False,
    )


WARMUP_START = 10  # emails on a new mailbox's first day
WARMUP_STEP = 5  # more each day until the mailbox's daily limit
BOUNCE_WINDOW = 50  # recent emails looked at for the bounce check
BOUNCE_PAUSE_RATE = 0.08  # pause a mailbox when 8% or more of them bounced
BOUNCE_PAUSE_MIN = 4


def mailboxes_for(
    session: Session, organization_id: str, *, active_only: bool = False
) -> list[OrganizationMailbox]:
    query = select(OrganizationMailbox).where(
        OrganizationMailbox.organization_id == organization_id
    )
    if active_only:
        query = query.where(OrganizationMailbox.active.is_(True))
    return list(session.scalars(query.order_by(OrganizationMailbox.created_at)))


def mailbox_for(session: Session, organization_id: str) -> OrganizationMailbox | None:
    """The organization's first mailbox (kept for callers that need just one)."""
    boxes = mailboxes_for(session, organization_id)
    return boxes[0] if boxes else None


def _day_start(now: datetime) -> datetime:
    moment = now.astimezone(UTC)
    return datetime(moment.year, moment.month, moment.day, tzinfo=UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def daily_cap(box: OrganizationMailbox, now: datetime) -> int:
    """Today's limit: the mailbox's daily limit, lower while it is warming up."""
    started = _aware(box.warmup_started_at)
    if started is None:
        return box.daily_limit
    days = max(0, (now.astimezone(UTC) - started).days)
    return min(box.daily_limit, WARMUP_START + WARMUP_STEP * days)


def sent_today(session: Session, box_id: str, now: datetime) -> int:
    """First emails and follow-ups sent from this mailbox since midnight (UTC)."""
    start = _day_start(now)
    first = session.scalar(
        select(func.count(OutboundSendAttempt.id)).where(
            OutboundSendAttempt.mailbox_id == box_id,
            OutboundSendAttempt.status == OutboundSendStatus.SENT,
            OutboundSendAttempt.requested_at >= start,
        )
    )
    follow = session.scalar(
        select(func.count(OutboundFollowUp.id))
        .join(OutboundSendAttempt, OutboundSendAttempt.id == OutboundFollowUp.initial_attempt_id)
        .where(
            OutboundSendAttempt.mailbox_id == box_id,
            OutboundFollowUp.status == FollowUpStatus.SENT,
            OutboundFollowUp.sent_at >= start,
        )
    )
    return int(first or 0) + int(follow or 0)


def bounce_check(session: Session, box: OrganizationMailbox) -> bool:
    """Pause the mailbox when too many recent emails bounced. Returns True when paused."""
    query = select(OutboundSendAttempt.id).where(
        OutboundSendAttempt.mailbox_id == box.id,
        OutboundSendAttempt.status == OutboundSendStatus.SENT,
    )
    if box.resumed_at is not None:
        query = query.where(OutboundSendAttempt.requested_at >= _aware(box.resumed_at))
    recent = list(
        session.scalars(
            query
            .order_by(OutboundSendAttempt.requested_at.desc())
            .limit(BOUNCE_WINDOW)
        )
    )
    if len(recent) < 10:
        return False
    bounced = session.scalar(
        select(func.count(func.distinct(OutreachEngagementEvent.send_attempt_id))).where(
            OutreachEngagementEvent.send_attempt_id.in_(recent),
            OutreachEngagementEvent.event_type == EngagementEventType.BOUNCED,
        )
    )
    bounced = int(bounced or 0)
    if bounced >= BOUNCE_PAUSE_MIN and bounced / len(recent) >= BOUNCE_PAUSE_RATE:
        box.active = False
        box.paused_reason = (
            f"Paused automatically: {bounced} of the last {len(recent)} emails bounced. "
            "Check the contact list and the mailbox's sending setup, then resume it."
        )
        session.flush()
        return True
    return False


def choose_mailbox(
    session: Session,
    organization_id: str,
    now: datetime,
    preferred_id: str | None = None,
) -> OrganizationMailbox | None:
    """The mailbox for the next email. None: the organization has no mailbox of its own.

    Follow-ups and answers keep the mailbox of the first email (same conversation) whatever
    today's count. New emails go to the active mailbox with the most room left today.
    """
    boxes = mailboxes_for(session, organization_id)
    if not boxes:
        return None
    if preferred_id:
        preferred = next((b for b in boxes if b.id == preferred_id and b.active), None)
        if preferred is not None:
            return preferred
    candidates = []
    for box in boxes:
        if not box.active or bounce_check(session, box):
            continue
        room = daily_cap(box, now) - sent_today(session, box.id, now)
        if room > 0:
            candidates.append((room, box))
    if not candidates:
        if not any(box.active for box in boxes):
            raise ConflictError("MAILBOXES_PAUSED")
        raise ConflictError("DAILY_SENDING_LIMIT_REACHED")
    candidates.sort(key=lambda pair: -pair[0])
    return candidates[0][1]


def smtp_sender_for(mailbox: OrganizationMailbox, cipher: TokenCipher) -> SMTPEmailSender:
    try:
        password = cipher.decrypt(mailbox.smtp_password)
    except TokenCipherError:
        return _not_configured()
    sender = SMTPEmailSender(
        host=mailbox.smtp_host,
        port=mailbox.smtp_port,
        username=mailbox.smtp_username,
        password=password,
        from_email=mailbox.from_email,
        from_name=mailbox.from_name or "",
        use_ssl=mailbox.smtp_security == MailSecurity.SSL.value,
        starttls=mailbox.smtp_security == MailSecurity.STARTTLS.value,
    )
    sender.mailbox_id = mailbox.id
    return sender


def platform_daily_limit() -> int | None:
    raw = (os.environ.get("SMTP_DAILY_LIMIT") or "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else None


def make_resolver(cipher: TokenCipher | None = None):
    """Resolver for OutboundSenderRegistry: one of the organization's own mailboxes (rotated
    within daily limits), else the server's mailbox for organizations allowed to use it, else a
    sender that is not configured."""

    def resolve(
        session: Session,
        organization_id: str,
        platform_sender,
        mailbox_id: str | None = None,
        now: datetime | None = None,
    ):
        moment = now or datetime.now(UTC)
        key = cipher or _cipher()
        box = choose_mailbox(session, organization_id, moment, mailbox_id)
        if box is not None:
            return smtp_sender_for(box, key) if key is not None else _not_configured()
        organization = session.get(Organization, organization_id)
        if organization is None or not organization.uses_platform_mailbox:
            return _not_configured()
        limit = platform_daily_limit()
        if limit is not None and mailbox_id is None:
            used = session.scalar(
                select(func.count(OutboundSendAttempt.id)).where(
                    OutboundSendAttempt.mailbox_id.is_(None),
                    OutboundSendAttempt.status == OutboundSendStatus.SENT,
                    OutboundSendAttempt.requested_at >= _day_start(moment),
                )
            )
            if int(used or 0) >= limit:
                raise ConflictError("DAILY_SENDING_LIMIT_REACHED")
        return platform_sender

    return resolve


def mailbox_output(
    item: OrganizationMailbox | None, session: Session | None = None, now: datetime | None = None
) -> dict[str, Any] | None:
    if item is None:
        return None
    moment = now or datetime.now(UTC)
    started = _aware(item.warmup_started_at)
    cap = daily_cap(item, moment)
    return {
        "id": item.id,
        "from_name": item.from_name,
        "from_email": item.from_email,
        "smtp_host": item.smtp_host,
        "smtp_port": item.smtp_port,
        "smtp_security": item.smtp_security,
        "smtp_username": item.smtp_username,
        "imap_host": item.imap_host,
        "imap_port": item.imap_port,
        "imap_security": item.imap_security,
        "imap_username": item.imap_username,
        "imap_folder": item.imap_folder,
        "reply_detection": bool(item.imap_host and item.imap_username and item.imap_password),
        "verified_at": item.verified_at,
        "last_error": item.last_error,
        "last_checked_at": item.last_checked_at,
        "daily_limit": item.daily_limit,
        "today_limit": cap,
        "warming_up": started is not None and cap < item.daily_limit,
        "warmup_started_at": started,
        "sent_today": sent_today(session, item.id, moment) if session is not None else None,
        "active": item.active,
        "paused_reason": item.paused_reason,
        "dkim_selector": item.dkim_selector,
        "domain_health": item.domain_health,
        "domain_checked_at": item.domain_checked_at,
    }


def _host(value: Any) -> str:
    host = str(value or "").strip().lower()
    if not host or "@" in host or " " in host or len(host) > 255:
        raise ConflictError("MAILBOX_HOST_INVALID")
    return host


def _port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ConflictError("MAILBOX_PORT_INVALID") from None
    if not 1 <= port <= 65535:
        raise ConflictError("MAILBOX_PORT_INVALID")
    return port


def _security(value: Any) -> str:
    text = str(value or "").upper()
    if text not in {item.value for item in MailSecurity}:
        raise ConflictError("MAILBOX_SECURITY_INVALID")
    return text


class MailboxService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        cipher: TokenCipher,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.cipher = cipher
        self.now = now or datetime.now(UTC)

    def _admin(self) -> None:
        require_permission(self.tenant, Permission.READ)
        if self.tenant.role != MembershipRole.ORGANIZATION_ADMIN:
            from marketingiq.application.errors import AuthorizationError

            raise AuthorizationError("Only organization admins can change the mailbox")

    def describe(self) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        organization = self.session.get(Organization, self.tenant.organization_id)
        boxes = mailboxes_for(self.session, self.tenant.organization_id)
        outputs = [mailbox_output(box, self.session, self.now) for box in boxes]
        return {
            "mailboxes": outputs,
            # Kept for older screens: the first mailbox.
            "mailbox": outputs[0] if outputs else None,
            "uses_platform_mailbox": bool(organization and organization.uses_platform_mailbox),
            "platform_daily_limit": platform_daily_limit(),
            "today_capacity": sum(o["today_limit"] for o in outputs if o["active"]),
            "sent_today": sum(o["sent_today"] or 0 for o in outputs),
        }

    def _get(self, mailbox_id: str | None) -> OrganizationMailbox | None:
        if not mailbox_id:
            return None
        item = self.session.scalar(
            select(OrganizationMailbox).where(
                OrganizationMailbox.id == mailbox_id,
                OrganizationMailbox.organization_id == self.tenant.organization_id,
            )
        )
        if item is None:
            from marketingiq.application.errors import NotFoundError

            raise NotFoundError("Mailbox not found")
        return item

    def save(self, values: dict[str, Any], mailbox_id: str | None = None) -> OrganizationMailbox:
        """Add a mailbox (no id) or change one. Up to MAX_MAILBOXES per organization."""
        self._admin()
        item = self._get(mailbox_id)
        if item is None and len(mailboxes_for(self.session, self.tenant.organization_id)) >= (
            MAX_MAILBOXES
        ):
            raise ConflictError("MAILBOX_LIMIT_REACHED")
        from_email = str(values.get("from_email") or "").strip().lower()
        if "@" not in from_email or len(from_email) > 320 or " " in from_email:
            raise ConflictError("MAILBOX_FROM_INVALID")
        smtp_password = str(values.get("smtp_password") or "")
        if item is None and not smtp_password:
            raise ConflictError("MAILBOX_PASSWORD_REQUIRED")
        if item is None:
            item = OrganizationMailbox(organization_id=self.tenant.organization_id, active=True)
            # A new address starts with a gentle warm-up unless the admin says it is
            # already established.
            item.warmup_started_at = None if values.get("established") else self.now
            self.session.add(item)
        limit = values.get("daily_limit")
        item.daily_limit = max(1, min(int(limit), MAX_DAILY_LIMIT)) if limit else 40
        item.from_name = " ".join(str(values.get("from_name") or "").split())[:120] or None
        item.from_email = from_email
        item.smtp_host = _host(values.get("smtp_host"))
        item.smtp_port = _port(values.get("smtp_port") or 587)
        item.smtp_security = _security(values.get("smtp_security") or "STARTTLS")
        item.smtp_username = str(values.get("smtp_username") or from_email).strip()[:320]
        if smtp_password:
            item.smtp_password = self.cipher.encrypt(smtp_password)
        imap_host = str(values.get("imap_host") or "").strip()
        if imap_host:
            item.imap_host = _host(imap_host)
            item.imap_port = _port(values.get("imap_port") or 993)
            item.imap_security = _security(values.get("imap_security") or "SSL")
            item.imap_username = (
                str(values.get("imap_username") or item.smtp_username).strip()[:320]
            )
            imap_password = str(values.get("imap_password") or "")
            if imap_password:
                item.imap_password = self.cipher.encrypt(imap_password)
            elif not item.imap_password:
                # Most providers use the same login for sending and reading.
                item.imap_password = item.smtp_password
            item.imap_folder = str(values.get("imap_folder") or "INBOX").strip()[:120]
        else:
            item.imap_host = item.imap_port = item.imap_security = None
            item.imap_username = item.imap_password = item.imap_folder = None
        if "dkim_selector" in values:
            selector = str(values.get("dkim_selector") or "").strip().lower()
            item.dkim_selector = selector[:63] if re.fullmatch(r"[a-z0-9._-]+", selector) else None
        item.verified_at = None
        item.last_error = None
        self.session.flush()
        return item

    def check_domain(self, mailbox_id: str, lookup: Any = None) -> dict[str, Any]:
        """Check the sending domain's MX, SPF, DKIM and DMARC records and keep the result on
        every mailbox of the organization that sends from that domain."""
        from marketingiq.infrastructure.domain_health import check_domain

        self._admin()
        item = self._get(mailbox_id)
        if item is None:
            raise ConflictError("MAILBOX_NOT_SET_UP")
        result = check_domain(item.from_email, item.smtp_host, item.dkim_selector, lookup)
        domain = result["domain"]
        for box in mailboxes_for(self.session, self.tenant.organization_id):
            if box.from_email.rsplit("@", 1)[-1].lower() == domain and (
                box.id == item.id or box.dkim_selector == item.dkim_selector
            ):
                box.domain_health = result
                box.domain_checked_at = self.now
        self.session.flush()
        return result

    def delete(self, mailbox_id: str | None = None) -> None:
        self._admin()
        item = self._get(mailbox_id) or mailbox_for(self.session, self.tenant.organization_id)
        if item is not None:
            self.session.delete(item)
            self.session.flush()

    def set_active(self, mailbox_id: str, active: bool) -> OrganizationMailbox:
        """Pause or resume a mailbox. Resuming after an automatic pause restarts the bounce
        count from the next emails."""
        self._admin()
        item = self._get(mailbox_id)
        item.active = bool(active)
        item.paused_reason = None if active else "Paused by an admin."
        if active:
            # Older bounces no longer count: the check looks at emails sent from now on.
            item.resumed_at = self.now
        self.session.flush()
        return item

    def test(self, mailbox_id: str | None = None) -> dict[str, Any]:
        """Send a test email to the signed-in user and sign in to the inbox."""
        self._admin()
        item = self._get(mailbox_id) or mailbox_for(self.session, self.tenant.organization_id)
        if item is None:
            raise ConflictError("MAILBOX_NOT_SET_UP")
        user = self.session.get(User, self.tenant.actor_user_id)
        result: dict[str, Any] = {"sending": None, "reading": None}
        sender = smtp_sender_for(item, self.cipher)
        try:
            sender.send(
                OutboundMessage(
                    recipient=user.email,
                    subject="Your mailbox is connected",
                    body=(
                        "This test email was sent through the mailbox you connected. "
                        "Prospect emails will be sent the same way, and replies will be read "
                        "from this inbox."
                    ),
                    idempotency_key=f"mailbox-test-{item.id}-{int(self.now.timestamp())}",
                )
            )
            result["sending"] = "OK"
        except Exception as error:  # noqa: BLE001 - shown to the admin as a category only
            result["sending"] = _smtp_problem(error)
        if item.imap_host and item.imap_password:
            result["reading"] = self._test_imap(item)
        ok = result["sending"] == "OK" and result["reading"] in (None, "OK")
        item.last_checked_at = self.now
        item.verified_at = self.now if ok else None
        item.last_error = (
            None if ok else f"sending: {result['sending']}; reading: {result['reading']}"[:300]
        )
        self.session.flush()
        return result

    def _test_imap(self, item: OrganizationMailbox) -> str:
        try:
            password = self.cipher.decrypt(item.imap_password or "")
        except TokenCipherError:
            return "PASSWORD_UNREADABLE"
        client = None
        try:
            if item.imap_security == MailSecurity.SSL.value:
                client = imaplib.IMAP4_SSL(
                    item.imap_host,
                    item.imap_port or 993,
                    ssl_context=ssl.create_default_context(),
                    timeout=TIMEOUT,
                )
            else:
                client = imaplib.IMAP4(item.imap_host, item.imap_port or 143, timeout=TIMEOUT)
                client.starttls(ssl_context=ssl.create_default_context())
            client.login(item.imap_username or "", password)
            status, _ = client.select(item.imap_folder or "INBOX", readonly=True)
            return "OK" if status == "OK" else "FOLDER_NOT_FOUND"
        except imaplib.IMAP4.error:
            return "LOGIN_FAILED"
        except (OSError, ssl.SSLError):
            return "SERVER_UNREACHABLE"
        finally:
            if client is not None:
                try:
                    client.logout()
                except (imaplib.IMAP4.error, OSError):
                    pass


def _smtp_problem(error: Exception) -> str:
    from marketingiq.domain.outbound import (
        OutboundProviderAuthenticationError,
        OutboundProviderNotConfigured,
        OutboundProviderRejected,
    )

    if isinstance(error, OutboundProviderAuthenticationError):
        return "LOGIN_FAILED"
    if isinstance(error, OutboundProviderNotConfigured):
        return "NOT_CONFIGURED"
    if isinstance(error, OutboundProviderRejected):
        return "REJECTED"
    return "SERVER_UNREACHABLE"


def organization_postal_address(session: Session, organization_id: str) -> str | None:
    """The address printed under the opt-out line of the organization's outreach emails."""
    from marketingiq.domain.models import Organization

    organization = session.get(Organization, organization_id)
    return (organization.postal_address or None) if organization else None
