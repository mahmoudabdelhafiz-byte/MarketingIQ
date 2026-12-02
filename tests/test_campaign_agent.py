"""Campaign agent: instruction → researched companies → drafts that wait for approval."""

from datetime import UTC, datetime, timedelta

import pytest
from test_ai_campaigns import FakeAIProvider
from test_campaigns import seed_campaign
from test_discovery import FakeDiscovery
from test_outbound import FakeSender

from marketingiq.application.campaign_agent import (
    AgentDependencies,
    CampaignAgentService,
    parse_instruction,
    send_due,
)
from marketingiq.application.errors import ConflictError
from marketingiq.application.local_calendar import next_send_time
from marketingiq.application.orchestration import AutomationOrchestrationService
from marketingiq.application.outbound import OutboundSenderRegistry
from marketingiq.application.research import ProviderRegistry
from marketingiq.application.tenant import TenantContext
from marketingiq.application.unsubscribe import UnsubscribeLinks
from marketingiq.domain.agent import AgentRunStatus, ScheduledSend, ScheduledSendStatus
from marketingiq.domain.decision_makers import ContactStatus
from marketingiq.domain.models import (
    CompanyIdentifier,
    MembershipRole,
    OrganizationMembership,
    ProductStatus,
)

NOW = datetime(2026, 11, 30, 5, 0, tzinfo=UTC)  # Monday 08:00 in Riyadh and Cairo, 09:00 Dubai
LINKS = UnsubscribeLinks("a-secure-test-secret-that-is-long-enough", "https://miq.example.test")


# ---------------------------------------------------------------------------------- parsing
class P:
    def __init__(self, id, name, slug):
        self.id, self.name, self.slug = id, name, slug


def test_instruction_is_read_for_count_product_and_country():
    products = [P("1", "CardIQ", "cardiq"), P("2", "Unifyri", "unifyri")]
    parsed = parse_instruction("Contact 5 companies for CardIQ Identity in Saudi", products)
    assert parsed["count"] == 5 and parsed["product_id"] == "1" and parsed["countries"] == ["SA"]
    parsed = parse_instruction("find three unifyri leads in Dubai and Cairo", products)
    assert parsed["count"] == 3 and parsed["product_id"] == "2"
    assert set(parsed["countries"]) == {"AE", "EG"}
    assert parse_instruction("do something", products)["product_id"] is None


# ---------------------------------------------------------------------------------- send window
def test_next_send_time_uses_the_recipients_working_hours():
    assert next_send_time(NOW, "SA") == datetime(2026, 11, 30, 6, 30, tzinfo=UTC)
    inside = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)  # 10:00 Riyadh
    assert next_send_time(inside, "SA") == inside
    late = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)  # 12:00 Riyadh
    assert next_send_time(late, "SA") == datetime(2026, 12, 1, 6, 30, tzinfo=UTC)
    thursday_late = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)  # then Fri/Sat weekend
    assert next_send_time(thursday_late, "SA") == datetime(2026, 12, 6, 6, 30, tzinfo=UTC)
    # UAE: 2-3 Dec national days, Friday is a working day
    assert next_send_time(datetime(2026, 12, 1, 12, 0, tzinfo=UTC), "AE") == datetime(
        2026, 12, 4, 5, 30, tzinfo=UTC
    )


# ---------------------------------------------------------------------------------- the flow
def seed(session, *, country="AE"):
    seeded = seed_campaign(session, role=MembershipRole.ORGANIZATION_ADMIN)
    product = seeded["product"]
    product.name, product.slug, product.status = "CardIQ", "cardiq-test", ProductStatus.ACTIVE
    seeded["company"].country_code = country
    seeded["contact"].contact_status = ContactStatus.READY_FOR_DRAFT
    session.add(
        OrganizationMembership(
            organization_id=seeded["organization"].id,
            user_id=seeded["user"].id,
            role=MembershipRole.ORGANIZATION_ADMIN,
        )
    )
    session.add(
        CompanyIdentifier(
            company_id=seeded["company"].id,
            kind="DOMAIN",
            value="acme.example",
            normalized_value="acme.example",
            is_primary=True,
        )
    )
    session.flush()
    return seeded


def agent(session, seeded, *, discovery=None, sender=None, now=NOW):
    deps = AgentDependencies(
        provider_registry=ProviderRegistry([]),
        discovery_provider=discovery or FakeDiscovery([]),
        extra_discovery_providers={},
        campaign_ai_provider_factory=FakeAIProvider,
        sender_registry=OutboundSenderRegistry([sender or FakeSender()]),
        unsubscribe_links=LINKS,
    )
    tenant = TenantContext(
        seeded["organization"].id, seeded["user"].id, MembershipRole.ORGANIZATION_ADMIN
    )
    return CampaignAgentService(session, tenant, deps, now=now)


@pytest.fixture
def no_research(monkeypatch):
    calls = []

    def fake(self, relationship_id, product_id, **kwargs):
        calls.append(kwargs)
        return {"stop_reason": "HUMAN_CAMPAIGN_GATE"}

    def fake_step(self, relationship_id, product_id, step, **kwargs):
        calls.append({"step": step.value, **kwargs})
        return {"step": step.value}

    monkeypatch.setattr(AutomationOrchestrationService, "run_until_gate", fake)
    monkeypatch.setattr(AutomationOrchestrationService, "execute_step", fake_step)
    return calls


def queue_seeded(run, seeded):
    run.items = [
        {
            "relationship_id": seeded["relationship"].id,
            "company": "Acme Logistics",
            "domain": "acme.example",
            "found_because": "Logistics group in the UAE",
            "source_urls": ["https://acme.example/about"],
            "status": "QUEUED",
            "note": None,
        }
    ]


def test_discovery_adds_new_companies_with_their_sources(session):
    seeded = seed(session)
    discovery = FakeDiscovery([("newco.example", "NewCo"), ("other.example", "Other Co")])
    svc = agent(session, seeded, discovery=discovery)
    run = svc.start("Contact 2 companies for CardIQ in UAE", credit_budget=0)
    assert run.target_count == 2 and run.countries == ["AE"]
    svc.advance(run.id)
    assert [i["domain"] for i in run.items] == ["newco.example", "other.example"]
    assert all(i["status"] == "QUEUED" for i in run.items)
    criteria = discovery.calls[0][0]
    assert criteria.countries == ("AE",) and "CardIQ" in criteria.query


def test_full_run_stops_for_approval_then_sends_in_working_hours(session, no_research):
    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=20)
    queue_seeded(run, seeded)

    svc.advance(run.id)  # research
    assert run.items[0]["status"] == "RESEARCHED"
    assert no_research[0] == {"step": "RESEARCH_PUBLIC", "allow_provider_credits": True}
    assert no_research[1]["allow_provider_credits"] is True
    svc.advance(run.id)  # draft
    item = run.items[0]
    assert item["status"] == "DRAFT_READY" and item["draft_id"]
    assert item["contact_id"] == seeded["contact"].id and item["email"]
    assert item["needs_lawful_basis"] is False
    svc.advance(run.id)  # target reached
    assert run.status == AgentRunStatus.WAITING_APPROVAL

    sender = FakeSender()
    svc = agent(session, seeded, sender=sender)
    svc.approve(run.id, seeded["relationship"].id, subject="Edited subject")
    assert run.items[0]["status"] == "APPROVED" and run.status == AgentRunStatus.COMPLETED
    send = session.get(ScheduledSend, run.items[0]["scheduled_send_id"])
    assert send.send_at.replace(tzinfo=UTC) == datetime(
        2026, 11, 30, 5, 30, tzinfo=UTC
    )  # Dubai 09:30
    assert sender.calls == []  # nothing goes out before its time

    later = datetime(2026, 11, 30, 5, 31, tzinfo=UTC)
    counts = send_due(session, OutboundSenderRegistry([sender]), LINKS, later, organization_id=None)
    assert counts == {"sent": 1, "failed": 0}
    assert len(sender.calls) == 1 and sender.calls[0].subject == "Edited subject"
    assert send.status == ScheduledSendStatus.SENT
    assert run.items[0]["status"] == "SENT"


def test_saudi_recipient_needs_a_lawful_basis_at_approval(session, no_research):
    seeded = seed(session, country="SA")
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    queue_seeded(run, seeded)
    svc.advance(run.id)
    svc.advance(run.id)
    assert no_research[0]["allow_provider_credits"] is False
    assert any("credit budget is used up" in e["text"] for e in run.events)
    assert run.items[0]["needs_lawful_basis"] is True
    with pytest.raises(ConflictError, match="AGENT_LAWFUL_BASIS_REQUIRED"):
        svc.approve(run.id, seeded["relationship"].id)
    svc.approve(
        run.id,
        seeded["relationship"].id,
        lawful_basis="CONSENT",
        lawful_basis_source="Asked for details on LinkedIn on 30 Nov",
    )
    send = session.get(ScheduledSend, run.items[0]["scheduled_send_id"])
    assert send.lawful_basis == "CONSENT" and send.country == "SA"


def test_reject_and_skip_reasons(session, no_research):
    seeded = seed(session)
    seeded["contact"].contact_status = ContactStatus.EMAIL_UNVERIFIED
    session.flush()
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    queue_seeded(run, seeded)
    svc.advance(run.id)
    svc.advance(run.id)
    assert run.items[0]["status"] == "SKIPPED"
    assert "verified" in run.items[0]["note"]

    seeded["contact"].contact_status = ContactStatus.READY_FOR_DRAFT
    run2 = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    queue_seeded(run2, seeded)
    svc.advance(run2.id)
    svc.advance(run2.id)
    svc.reject(run2.id, seeded["relationship"].id, "Wrong angle")
    assert run2.items[0]["status"] == "REJECTED"


def test_cancel_stops_scheduled_sends(session, no_research):
    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    queue_seeded(run, seeded)
    svc.advance(run.id)
    svc.advance(run.id)
    svc.approve(run.id, seeded["relationship"].id)
    svc.cancel_send(run.id, seeded["relationship"].id)
    send = session.get(ScheduledSend, run.items[0]["scheduled_send_id"])
    assert send.status == ScheduledSendStatus.CANCELLED
    assert (
        send_due(session, OutboundSenderRegistry([FakeSender()]), LINKS, NOW + timedelta(days=2))[
            "sent"
        ]
        == 0
    )


def test_product_must_be_known(session):
    seeded = seed(session)
    with pytest.raises(ConflictError, match="AGENT_PRODUCT_REQUIRED"):
        agent(session, seeded).start("Contact 5 companies", credit_budget=0)


def test_run_stops_when_starter_has_no_membership(session):
    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    session.query(OrganizationMembership).delete()
    svc.advance(run.id)
    assert run.status == AgentRunStatus.FAILED and "no longer" in run.error


class BrokenAISearch:
    key = "AI_WEB_SEARCH"
    configured = True
    costs_credits = True

    def discover(self, criteria, offset=0):
        from marketingiq.infrastructure.ai_discovery import AIDiscoveryError

        raise AIDiscoveryError("NETWORK_ERROR")


def test_ai_search_failure_falls_back_to_the_default_source(session):
    seeded = seed(session)
    svc = agent(session, seeded, discovery=FakeDiscovery([("newco.example", "NewCo")]))
    svc.deps.extra_discovery_providers = {"AI_WEB_SEARCH": BrokenAISearch()}
    run = svc.start("Contact 1 company for CardIQ in UAE", credit_budget=0)
    svc.advance(run.id)
    assert run.status == AgentRunStatus.RUNNING
    assert [i["domain"] for i in run.items] == ["newco.example"]
    assert any("AI web search failed (NETWORK_ERROR)" in e["text"] for e in run.events)


def test_skip_reasons_say_what_is_missing():
    from types import SimpleNamespace

    from marketingiq.application.campaign_agent import qualification_reason

    gaps = [{"fact_key": "employee_count"}, {"fact_key": "industry"}, {"fact_key": None}]
    q = SimpleNamespace(status="NEEDS_MORE_RESEARCH", research_gaps=gaps)
    text = qualification_reason(q, "CardIQ")
    assert "company size, industry not verified" in text and "Not judged a bad fit" in text
    assert "Does not fit" in qualification_reason(
        SimpleNamespace(status="NOT_QUALIFIED", research_gaps=[]), "CardIQ"
    )


def test_small_budget_still_buys_the_company_lookup(session, no_research):
    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=5)
    queue_seeded(run, seeded)
    svc.advance(run.id)
    assert no_research[0]["step"] == "RESEARCH_PUBLIC"
    assert no_research[1]["allow_provider_credits"] is False
    assert "Paid people search skipped" in run.items[0]["note"]


def test_uae_drafts_in_english_and_can_be_rewritten(session, no_research):
    from marketingiq.application.campaign_agent import draft_language_for

    assert draft_language_for("AE") == "en" and draft_language_for("SA") == "en"
    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    queue_seeded(run, seeded)
    svc.advance(run.id)
    svc.advance(run.id)
    item = run.items[0]
    assert item["language"] == "en" and item["draft_source"] == "AI"
    first = item["draft_id"]
    svc.redraft(run.id, seeded["relationship"].id, "ar")
    item = run.items[0]
    assert item["draft_id"] != first and item["language"] == "ar"
    assert item["draft_source"] == "TEMPLATE"  # the fake AI writes English only
    assert "not usable" in item["draft_note"]


class DroppingSearch:
    """The default source fails the way a dropped connection does."""

    key = "HUNTER"
    configured = True
    costs_credits = False

    def __init__(self):
        self.calls = 0

    def discover(self, criteria, offset=0):
        import httpx

        self.calls += 1
        raise httpx.RemoteProtocolError("Server disconnected without sending a response.")


def test_interrupted_search_is_retried_then_stops_and_can_resume(session):
    seeded = seed(session)
    search = DroppingSearch()
    svc = agent(session, seeded, discovery=search)
    run = svc.start("Contact 1 company for CardIQ in UAE", credit_budget=0)
    for _ in range(3):
        svc.advance(run.id)
        assert run.status == AgentRunStatus.RUNNING
    assert sum(1 for e in run.events if e["kind"] == "discover-retry") == 3
    svc.advance(run.id)
    assert run.status == AgentRunStatus.FAILED and "RemoteProtocolError" in run.error

    svc.deps.discovery_provider = FakeDiscovery([("newco.example", "NewCo")])
    svc.resume(run.id)
    assert run.status == AgentRunStatus.RUNNING and run.error is None
    svc.advance(run.id)
    assert [i["domain"] for i in run.items] == ["newco.example"]
    with pytest.raises(ConflictError, match="AGENT_RUN_NOT_STOPPED"):
        svc.resume(run.id)


def test_ai_clients_retry_a_dropped_connection_once():
    import httpx

    from marketingiq.infrastructure.llm_clients import LLMError, _HttpClient

    calls = []

    def flaky(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.RemoteProtocolError("Server disconnected", request=request)
        return httpx.Response(200, json={"ok": True})

    class Settings:
        api_key = "k"
        model = "m"
        timeout_seconds = 5

    client = _HttpClient(Settings(), httpx.Client(transport=httpx.MockTransport(flaky)))
    assert client.post_json("https://ai.example/v1", {}, {}) == {"ok": True}
    assert len(calls) == 2

    def always_down(request):
        raise httpx.ConnectError("refused", request=request)

    down = _HttpClient(Settings(), httpx.Client(transport=httpx.MockTransport(always_down)))
    with pytest.raises(LLMError, match="NETWORK_ERROR"):
        down.post_json("https://ai.example/v1", {}, {})
