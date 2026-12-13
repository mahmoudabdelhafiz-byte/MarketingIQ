"""WhatsApp through Kapso: connection, signed webhook, 24-hour window, consent, alerts."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_opportunities import seed

from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.errors import AuthorizationError, ConflictError
from marketingiq.application.prompt_runner import PromptResult
from marketingiq.application.whatsapp import (
    WhatsAppService,
    approval_alerts,
    handle_webhook,
    send_alert,
)
from marketingiq.domain.whatsapp import WhatsAppConnection, WhatsAppMessage
from marketingiq.infrastructure.kapso import KapsoError, parse_events, verify_signature

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
CIPHER = TokenCipher("test-secret-for-whatsapp")


class FakeKapso:
    calls: list = []
    fail: str | None = None

    def __init__(self, api_key):
        self.api_key = api_key

    def register_webhook(self, phone_number_id, url, secret):
        FakeKapso.calls.append(("webhook", phone_number_id, url))

    def send_text(self, phone_number_id, to, body):
        if FakeKapso.fail:
            raise KapsoError(FakeKapso.fail)
        FakeKapso.calls.append(("text", to, body))
        return f"wamid.out{len(FakeKapso.calls)}"

    def send_template(self, phone_number_id, to, name, language, parameters=None):
        FakeKapso.calls.append(("template", to, name, language, parameters))
        return f"wamid.tpl{len(FakeKapso.calls)}"


class FakeRunner:
    configured = True

    def run(self, prompt, payload, max_tokens=500):
        assert payload["conversation"][-1]["text"] == "Do you integrate with Navis N4?"
        return PromptResult({"reply": "Yes, through our N4 adapter.", "language": "en"},
                            "whatsapp-reply/v1", "m", 100, 20)


@pytest.fixture(autouse=True)
def reset_fake():
    FakeKapso.calls = []
    FakeKapso.fail = None


def service(session, tenant, clock=lambda: NOW):
    return WhatsAppService(
        session, tenant, CIPHER, public_base_url="https://app.test",
        client_factory=FakeKapso, runner=FakeRunner(), clock=clock,
    )


def connect(session, tenant, **extra):
    values = {"api_key": "kp_live_123", "phone_number_id": "647015955153740",
              "display_number": "+966 50 000 0000", **extra}
    return service(session, tenant).save(values)


def signed(payload, secret):
    raw = json.dumps(payload).encode()
    return raw, hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def inbound(wamid, text, ts=None):
    return {
        "message": {"id": wamid, "timestamp": str(int((ts or NOW).timestamp())), "type": "text",
                    "from": "966500000001", "text": {"body": text},
                    "kapso": {"direction": "inbound", "status": "received"}},
        "conversation": {"id": "conv_1", "contact_name": "Ahmed", "phone_number": "966500000001",
                         "phone_number_id": "647015955153740"},
        "phone_number_id": "647015955153740",
    }


def secret_of(session):
    item = session.scalar(select(WhatsAppConnection))
    return item.webhook_token, CIPHER.decrypt(item.webhook_secret_encrypted)


def test_signature_and_payload_parsing():
    raw = b'{"a":1}'
    sig = hmac.new(b"s", raw, hashlib.sha256).hexdigest()
    assert verify_signature(raw, sig, "s") and verify_signature(raw, "sha256=" + sig, "s")
    assert not verify_signature(raw, sig, "other") and not verify_signature(raw, None, "s")
    batch = {"type": "whatsapp.message.received", "batch": True,
             "data": [inbound("w1", "hi"), inbound("w2", "there")]}
    records = parse_events(None, batch)
    assert [r["wamid"] for r in records] == ["w1", "w2"] and records[0]["from"] == "966500000001"


def test_connect_registers_webhook_and_hides_the_key(session):
    org, admin, product, tenant = seed(session)
    result = connect(session, tenant, alerts_phone="+966 55 111 2222")
    assert result["connected"] and result["webhook_registered"]
    assert result["webhook_url"].startswith("https://app.test/webhooks/whatsapp/")
    assert result["alerts_phone"] == "966551112222" and "api_key" not in result
    assert FakeKapso.calls[0][0] == "webhook"
    stored = session.scalar(select(WhatsAppConnection))
    assert "kp_live_123" not in stored.api_key_encrypted


def test_inbound_messages_window_and_replies(session):
    org, admin, product, tenant = seed(session)
    connect(session, tenant)
    token, secret = secret_of(session)
    raw, sig = signed(inbound("wamid.in1", "Do you integrate with Navis N4?"), secret)
    with pytest.raises(AuthorizationError):
        handle_webhook(session, token, raw, "bad", "whatsapp.message.received", CIPHER, NOW)
    with pytest.raises(AuthorizationError):
        handle_webhook(session, "nope", raw, sig, "whatsapp.message.received", CIPHER, NOW)
    assert handle_webhook(session, token, raw, sig, "whatsapp.message.received", CIPHER, NOW) == 1
    assert handle_webhook(session, token, raw, sig, "whatsapp.message.received", CIPHER, NOW) == 0

    svc = service(session, tenant, clock=lambda: NOW + timedelta(hours=1))
    convos = svc.conversations()
    assert len(convos) == 1 and convos[0]["unread"] and convos[0]["window_open"]
    assert convos[0]["contact_name"] == "Ahmed"
    cid = convos[0]["id"]
    assert svc.suggest(cid)["reply"] == "Yes, through our N4 adapter."
    detail = svc.send(cid, "Yes, through our N4 adapter.")
    assert [m["direction"] for m in detail["messages"]] == ["INBOUND", "OUTBOUND"]
    assert FakeKapso.calls[-1] == ("text", "966500000001", "Yes, through our N4 adapter.")
    assert svc.conversation(cid)["unread"] is False

    out = session.scalar(select(WhatsAppMessage).where(WhatsAppMessage.direction == "OUTBOUND"))
    status = {"message": {"id": out.wamid, "kapso": {"direction": "outbound", "status": "read"}},
              "phone_number_id": "647015955153740"}
    raw2, sig2 = signed(status, secret)
    handle_webhook(session, token, raw2, sig2, "whatsapp.message.read", CIPHER, NOW)
    assert out.status == "read"

    late = service(session, tenant, clock=lambda: NOW + timedelta(hours=25))
    with pytest.raises(ConflictError, match="WHATSAPP_WINDOW_CLOSED"):
        late.send(cid, "Following up")


def test_starting_a_chat_needs_consent_and_an_approved_template(session):
    org, admin, product, tenant = seed(session)
    connect(session, tenant)
    svc = service(session, tenant)
    with pytest.raises(ConflictError, match="WHATSAPP_CONSENT_REQUIRED"):
        svc.start("+966500000009", "Sara")
    with pytest.raises(ConflictError, match="WHATSAPP_INTRO_TEMPLATE_MISSING"):
        svc.start("+966500000009", "Sara", consent_confirmed=True)
    connect(session, tenant, intro_template="reachfits_intro", template_language="ar")
    with pytest.raises(ConflictError, match="WHATSAPP_PHONE_INVALID"):
        svc.start("123", "Sara", consent_confirmed=True)
    convo = svc.start("+966 50 000 0009", "Sara", consent_confirmed=True)
    assert FakeKapso.calls[-1] == ("template", "966500000009", "reachfits_intro", "ar", ["Sara"])
    assert convo["window_open"] is False  # free-form only after she replies
    assert convo["messages"][0]["template_name"] == "reachfits_intro"


def test_admin_alerts_are_rate_limited(session):
    from marketingiq.domain.agent import AgentRun, AgentRunStatus

    org, admin, product, tenant = seed(session)
    assert not send_alert(session, org.id, "approvals", "x", CIPHER, NOW, FakeKapso)
    connect(session, tenant, alerts_template="reachfits_alert", alerts_phone="+966551112222")
    session.add(AgentRun(
        organization_id=org.id, created_by_user_id=admin.id, product_id=product.id,
        instruction="test", target_count=2, countries=[], credit_budget=0, credits_used=0,
        discovery_rounds=0, status=AgentRunStatus.WAITING_APPROVAL, events=[],
        items=[{"status": "DRAFT_READY"}, {"status": "SENT"}],
    ))
    session.flush()
    assert approval_alerts(session, CIPHER, NOW, FakeKapso) == 1
    sent = FakeKapso.calls[-1]
    assert sent[0] == "template" and sent[2] == "reachfits_alert"
    assert sent[4][0].startswith("1 email draft waiting")
    assert approval_alerts(session, CIPHER, NOW + timedelta(hours=2), FakeKapso) == 0
    assert approval_alerts(session, CIPHER, NOW + timedelta(hours=7), FakeKapso) == 1


def test_only_admins_connect(session):
    from marketingiq.application.tenant import TenantContext
    from marketingiq.domain.models import MembershipRole

    org, admin, product, tenant = seed(session)
    user = TenantContext(org.id, admin.id, MembershipRole.MARKETING_USER)
    with pytest.raises(AuthorizationError):
        service(session, user).save({"api_key": "k", "phone_number_id": "1"})
