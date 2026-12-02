"""Sending at volume: several mailboxes with daily limits, warm-up and bounce pause; larger
agent runs; subscribers' own data keys."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_follow_ups import sent_email
from test_outbound import FakeSender

from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.data_keys import DataKeyService, make_data_resolver
from marketingiq.application.engagement import OutreachEngagementService
from marketingiq.application.errors import ConflictError
from marketingiq.application.mailboxes import (
    MailboxService,
    choose_mailbox,
    daily_cap,
    make_resolver,
)
from marketingiq.application.plans import CREDITS, within_allowance
from marketingiq.application.research import ProviderRegistry
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.accounts import OrganizationDataKey, OrganizationMailbox
from marketingiq.domain.engagement import EngagementEventType
from marketingiq.domain.models import MembershipRole, Organization
from marketingiq.domain.outbound import OutboundSendAttempt, OutboundSendStatus

SECRET = "a-secure-test-secret-that-is-long-enough"


def _admin(seeded):
    return TenantContext(
        seeded["organization"].id, seeded["user"].id, MembershipRole.ORGANIZATION_ADMIN
    )


def _box(service, email, *, limit=40, established=True):
    return service.save(
        {
            "from_email": email,
            "smtp_host": "smtp.example.test",
            "smtp_port": 587,
            "smtp_security": "STARTTLS",
            "smtp_password": "secret-password",
            "daily_limit": limit,
            "established": established,
        }
    )


def _copies(session, attempt, box, count, now):
    """Pretend `count` more emails went out from `box` today."""
    rows = []
    for index in range(count):
        row = OutboundSendAttempt(
            organization_id=attempt.organization_id,
            organization_company_id=attempt.organization_company_id,
            company_id=attempt.company_id,
            draft_id=attempt.draft_id,
            review_event_id=attempt.review_event_id,
            contact_id=attempt.contact_id,
            contact_email_id=attempt.contact_email_id,
            provider_key="SMTP",
            idempotency_key=f"copy-{box.id[:8]}-{index}",
            status=OutboundSendStatus.SENT,
            requested_by_user_id=attempt.requested_by_user_id,
            requested_at=now - timedelta(minutes=index + 1),
            mailbox_id=box.id,
        )
        session.add(row)
        rows.append(row)
    session.flush()
    return rows


def test_rotation_daily_limits_and_conversation_mailbox(session):
    seeded, _draft, attempt = sent_email(session, FakeSender())
    now = datetime.now(UTC)
    service = MailboxService(session, _admin(seeded), TokenCipher(SECRET), now=now)
    first = _box(service, "one@sender.test", limit=3)
    second = _box(service, "two@sender.test", limit=2)
    org = seeded["organization"].id

    assert choose_mailbox(session, org, now) is first  # most room left today
    _copies(session, attempt, first, 3, now)
    assert choose_mailbox(session, org, now) is second
    _copies(session, attempt, second, 2, now)
    with pytest.raises(ConflictError, match="DAILY_SENDING_LIMIT_REACHED"):
        choose_mailbox(session, org, now)
    # A follow-up stays in the conversation's mailbox even when it is full.
    assert choose_mailbox(session, org, now, preferred_id=first.id) is first

    resolver = make_resolver(TokenCipher(SECRET))
    sender = resolver(session, org, object(), first.id)
    assert sender.mailbox_id == first.id and sender.from_email == "one@sender.test"

    described = service.describe()
    assert described["today_capacity"] == 5 and described["sent_today"] == 5
    service.set_active(first.id, False)
    service.set_active(second.id, False)
    with pytest.raises(ConflictError, match="MAILBOXES_PAUSED"):
        choose_mailbox(session, org, now)


def test_new_mailboxes_warm_up():
    box = OrganizationMailbox(daily_limit=40, warmup_started_at=datetime(2026, 12, 1, tzinfo=UTC))
    assert daily_cap(box, datetime(2026, 12, 1, 9, tzinfo=UTC)) == 10
    assert daily_cap(box, datetime(2026, 12, 4, 9, tzinfo=UTC)) == 25
    assert daily_cap(box, datetime(2027, 1, 1, tzinfo=UTC)) == 40
    box.warmup_started_at = None
    assert daily_cap(box, datetime(2026, 12, 1, tzinfo=UTC)) == 40


def test_mailbox_pauses_itself_when_emails_bounce(session):
    seeded, _draft, attempt = sent_email(session, FakeSender())
    now = datetime.now(UTC)
    tenant = _admin(seeded)
    service = MailboxService(session, tenant, TokenCipher(SECRET), now=now)
    box = _box(service, "bouncy@sender.test", limit=100)
    rows = _copies(session, attempt, box, 20, now - timedelta(days=1))
    engagement = OutreachEngagementService(session, tenant, now=now)
    for row in rows[:4]:
        engagement.record(
            row.organization_company_id,
            row.id,
            event_type=EngagementEventType.BOUNCED,
            event_key=f"bounce-{row.id}",
        )
    with pytest.raises(ConflictError, match="MAILBOXES_PAUSED|DAILY_SENDING_LIMIT_REACHED"):
        choose_mailbox(session, seeded["organization"].id, now)
    assert box.active is False and "bounced" in box.paused_reason
    service.set_active(box.id, True)  # the admin fixed the list: earlier bounces no longer count
    assert choose_mailbox(session, seeded["organization"].id, now) is box


def test_send_records_the_mailbox_used(session):
    from test_campaigns import seed_campaign
    from test_outbound import approved_draft, outbound_service

    from marketingiq.application.outbound import OutboundSenderRegistry

    seeded = seed_campaign(session)
    sender = FakeSender()
    sender.mailbox_id = "box-123"
    calls = []

    def resolver(session_, organization_id, platform_sender, mailbox_id=None):
        calls.append(mailbox_id)
        return sender

    service = outbound_service(session, seeded, sender)
    service.registry = OutboundSenderRegistry([FakeSender()], resolver=resolver)
    draft, _ = approved_draft(session, seeded)
    attempt = service.send(
        seeded["relationship"].id, draft.id, provider_key="SMTP", idempotency_key="box-key-01"
    )
    assert attempt.mailbox_id == "box-123" and calls == [None]


# Subscribers' own data keys ----------------------------------------------------------------


class Provider:
    def __init__(self, key):
        self.key = key
        self.configured = True


def test_subscribers_use_their_own_data_keys(session):
    from test_campaigns import seed_campaign

    seeded = seed_campaign(session)
    org = session.get(Organization, seeded["organization"].id)
    cipher = TokenCipher(SECRET)
    base = ProviderRegistry(
        [Provider("PUBLIC_WEB"), Provider("HUNTER"), Provider("REOON")],
        resolver=make_data_resolver(cipher),
    )
    # The operator's organization: the platform's providers.
    assert base.for_organization(session, org.id) is base

    org.uses_platform_data = False
    org.credit_limit = 0
    session.flush()
    own = base.for_organization(session, org.id)
    assert own.get("PUBLIC_WEB") is base.get("PUBLIC_WEB")
    assert not own.get("HUNTER").configured and not own.get("REOON").configured
    # Their own keys are billed by the provider, so the plan's credit limit does not apply.
    assert within_allowance(session, org.id, CREDITS)

    keys = DataKeyService(session, _admin(seeded), cipher)
    with pytest.raises(ConflictError, match="DATA_KEY_REJECTED"):
        keys.save("hunter", "wrong-key-123", check=lambda key: "INVALID")
    keys.save("hunter", "hunter-key-abcd", check=lambda key: "OK")
    stored = session.scalar(select(OrganizationDataKey))
    assert "hunter-key" not in stored.api_key and stored.last_four == "abcd"
    hunter = base.for_organization(session, org.id).get("HUNTER")
    assert hunter.configured and hunter._api_key == "hunter-key-abcd"
    listed = keys.describe()
    assert listed["uses_platform_data"] is False
    assert "hunter-key-abcd" not in str(listed)
    from marketingiq.application.errors import AuthorizationError

    reader = TenantContext(org.id, seeded["user"].id, MembershipRole.READ_ONLY)
    with pytest.raises(AuthorizationError):
        DataKeyService(session, reader, cipher).save("HUNTER", "x" * 20, check=lambda k: "OK")


# Larger agent runs ---------------------------------------------------------------------------


def test_runs_can_ask_for_up_to_fifty_companies_with_a_matching_budget(session):
    from test_campaign_agent import agent, seed

    from marketingiq.application.campaign_agent import discovery_rounds_for

    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 40 companies for CardIQ in UAE")
    assert run.target_count == 40 and run.credit_budget == 40 * 13
    assert discovery_rounds_for(40) == 12 and discovery_rounds_for(5) == 3
    with pytest.raises(ConflictError, match="AGENT_COUNT_OUT_OF_RANGE"):
        svc.start("Contact 60 companies for CardIQ in UAE")
