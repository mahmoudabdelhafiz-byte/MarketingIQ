"""Opportunity radar: sources, scoring, de-duplication, the list, digest and the API."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_accounts import login, platform  # noqa: F401  (fixture)

from marketingiq.application.costs import measure_usage
from marketingiq.application.errors import AuthorizationError, ConflictError
from marketingiq.application.opportunities import (
    OPPORTUNITY_AI_ACTION,
    OpportunityService,
    Sources,
    run_due_profiles,
)
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import (
    AuditLog,
    MembershipRole,
    Organization,
    OrganizationMembership,
    Product,
    User,
)
from marketingiq.domain.opportunities import Opportunity
from marketingiq.infrastructure.ai_config import AIFeature, AIProviderName, AIProviderSettings
from marketingiq.infrastructure.opportunity_sources import (
    AIOpportunitySearch,
    FoundOpportunity,
    SearchOutcome,
    SellerProfile,
    WorldBankNotices,
    keyword_score,
    parse_day,
)

NOW = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


def notice(**overrides):
    base = {
        "id": "OP00012345",
        "notice_type": "Request for Expression of Interest",
        "noticedate": "01-Dec-2026",
        "submission_deadline_date": "2027-01-15T00:00:00Z",
        "project_ctry_name": "Egypt, Arab Republic of",
        "project_name": "Port Logistics Modernization",
        "bid_description": "Truck appointment system and gate automation for container terminal",
        "procurement_group": "Consultant Services",
        "contact_organization": "Ministry of Transport",
        "notice_text": "<p>Supply of a <b>truck appointment system</b></p>",
    }
    base.update(overrides)
    return base


def test_world_bank_keeps_open_notices_in_chosen_countries():
    notices = [
        notice(),
        notice(id="OP2", notice_type="Contract Award"),
        notice(id="OP3", submission_deadline_date="2026-11-01T00:00:00Z"),
        notice(id="OP4", project_ctry_name="Brazil"),
        notice(id="OP5", submission_deadline_date=""),
    ]
    seen_params = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_params.append(dict(request.url.params))
        return httpx.Response(200, json={"total": 5, "procnotices": notices})

    source = WorldBankNotices(httpx.Client(transport=httpx.MockTransport(handler)))
    outcome = source.search(["truck appointment", "نظام مواعيد"], ["EG", "SA"], NOW)
    # Arabic words are not sent to the English-language notice search.
    assert [p["qterm"] for p in seen_params] == ["truck appointment"]
    assert [i.external_id for i in outcome.items] == ["OP00012345"]
    item = outcome.items[0]
    assert item.kind == "TENDER" and item.country.startswith("Egypt")
    assert item.deadline_at == datetime(2027, 1, 15, tzinfo=UTC)
    assert item.published_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert "<b>" not in (item.summary or "") and "truck appointment system" in item.summary
    assert item.url.endswith("/OP00012345")


def test_world_bank_failure_is_a_note_not_a_crash():
    def handler(request):
        return httpx.Response(503)

    source = WorldBankNotices(httpx.Client(transport=httpx.MockTransport(handler)))
    outcome = source.search(["gate automation"], [], NOW)
    assert outcome.items == [] and "failed" in outcome.notes[0]


def test_dates_and_keyword_score():
    assert parse_day("21-Sep-2026") == datetime(2026, 9, 21, tzinfo=UTC)
    assert parse_day("2026-09-21") == datetime(2026, 9, 21, tzinfo=UTC)
    assert parse_day("soon") is None
    assert keyword_score("Gate automation and OCR", ["gate automation", "ocr"], [])[0] == 75
    assert keyword_score("Gate automation civil works", ["gate automation"], ["civil works"]) == (
        0,
        [],
    )
    assert keyword_score("Something else", ["gate automation"], [])[0] == 0


def _settings(provider=AIProviderName.OPENAI):
    return AIProviderSettings(AIFeature.DISCOVERY, provider, "test-model", "sk-test", 30)


def test_ai_search_keeps_only_items_backed_by_retrieved_pages():
    items = [
        {"kind": "TENDER", "title": "TAS for Jeddah terminal", "buyer": "Port Authority",
         "country": "Saudi Arabia", "deadline": "2027-02-01", "fit_score": 92,
         "fit_reason": "Asks for a truck appointment system.", "url": "https://www.portal.test/t/1"},
        {"kind": "SIGNAL", "title": "Made up project", "country": "Saudi Arabia",
         "fit_score": 90, "url": "https://invented.test/x"},
        {"kind": "TENDER", "title": "Closed tender", "country": "Saudi Arabia",
         "deadline": "2026-10-01", "fit_score": 80, "url": "https://portal.test/t/2"},
        {"kind": "SIGNAL", "title": "New logistics park", "country": "Brazil",
         "fit_score": 70, "url": "https://portal.test/t/3"},
    ]
    body = {
        "output": [
            {"type": "web_search_call", "action": {"type": "search", "sources": [
                {"url": "https://portal.test/t/1"}, {"url": "https://portal.test/t/2"},
                {"url": "https://portal.test/t/3"}]}},
            {"type": "message", "content": [{"type": "output_text", "text":
                "Found some.<result>" + json.dumps({"opportunities": items}) + "</result>"}]},
        ],
        "usage": {"input_tokens": 1200, "output_tokens": 300},
    }
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=body)

    search = AIOpportunitySearch(_settings(), httpx.Client(transport=httpx.MockTransport(handler)))
    profile = SellerProfile("Yard tool", "Truck appointments", ("truck appointment",), (), ("SA",))
    outcome = search.search(profile, NOW)
    assert [i.title for i in outcome.items] == ["TAS for Jeddah terminal"]
    assert outcome.items[0].fit_score == 92 and outcome.searches == 1
    assert outcome.notes[0] == (
        "AI search: 3 item(s) left out (1 already closed, 1 outside the chosen countries, "
        "1 without a page the search opened)."
    )
    assert sent[0]["tools"] == [{"type": "web_search"}]
    assert "truck appointment" in sent[0]["input"]
    assert '"countries": ["Saudi Arabia"]' in sent[0]["input"]


class FakeSource:
    def __init__(self, items, configured=True, portal_items=()):
        self.items = items
        self.portal_items = portal_items
        self.configured = configured
        self.calls = 0

    def search(self, *args, portals=False):
        self.calls += 1
        items = self.portal_items if portals else self.items
        return SearchOutcome(list(items), [], 2, 100, 50)


def seed(session: Session, role=MembershipRole.ORGANIZATION_ADMIN):
    suffix = uuid4().hex[:8]
    org = Organization(name="Radar Org", slug="radar-" + suffix)
    admin = User(email=f"admin-{suffix}@example.test", password_hash="x")
    product = Product(
        organization=org,
        name="Yard tool",
        slug="yard-" + suffix,
        description="Truck appointment system for container terminals.",
        value_proposition="Cuts truck waiting time at container terminal gates.",
    )
    session.add_all([org, admin, product])
    session.flush()
    session.add(
        OrganizationMembership(
            organization_id=org.id, user_id=admin.id, role=MembershipRole.ORGANIZATION_ADMIN
        )
    )
    session.flush()
    return org, admin, product, TenantContext(org.id, admin.id, role)


TENDER = FoundOpportunity(
    source="WORLD_BANK", kind="TENDER", title="Truck appointment system for port",
    url="https://wb.test/1", external_id="OP1", deadline_at=NOW + timedelta(days=20),
)
SIGNAL = FoundOpportunity(
    source="AI_WEB", kind="SIGNAL", title="New container terminal in Sokhna",
    url="https://news.test/a", buyer_name="Terminal Co", buyer_domain="terminal.test",
    fit_score=85, fit_reason="New terminal will need gate booking.",
)
EXCLUDED = FoundOpportunity(
    source="AI_WEB", kind="TENDER", title="Truck appointment civil works package",
    url="https://news.test/b", fit_score=95,
)
WEAK = FoundOpportunity(source="WORLD_BANK", kind="TENDER", title="School furniture",
                        url="https://wb.test/2", external_id="OP2")


def test_run_scores_dedupes_and_counts_ai_use(session):
    org, admin, product, tenant = seed(session)
    wb = FakeSource([TENDER, WEAK])
    ai = FakeSource([SIGNAL, EXCLUDED])
    svc = OpportunityService(session, tenant, sources=Sources(wb, ai), clock=lambda: NOW)
    with pytest.raises(ConflictError, match="OPPORTUNITY_KEYWORDS_REQUIRED"):
        svc.save_profile(product.id, {"keywords": []})
    profile = svc.save_profile(
        product.id,
        {"keywords": ["truck appointment", "truck appointment", "  gate booking "],
         "exclude_keywords": ["civil works"], "countries": ["eg", "sa"]},
    )
    assert profile.keywords == ["truck appointment", "gate booking"]
    assert profile.countries == ["EG", "SA"]

    summary = svc.run_profile(profile.id)
    assert summary["found"] == 4 and summary["added"] == 2 and summary["below_min_score"] == 2
    rows = {r.title: r for r in svc.list(status="OPEN")}
    assert set(rows) == {TENDER.title, SIGNAL.title}
    tender = rows[TENDER.title]
    assert tender.fit_score == 65 and "truck appointment" in tender.fit_reason
    assert rows[SIGNAL.title].fit_score == 85

    again = svc.run_profile(profile.id)
    assert again["added"] == 0
    assert session.scalar(select(AuditLog).where(AuditLog.action == OPPORTUNITY_AI_ACTION))
    usage = measure_usage(session, org.id, NOW.replace(day=1), NOW + timedelta(days=1))
    assert usage["ai_calls"] >= 2

    # AI not set up: World Bank still runs, with a note saying why AI was skipped.
    svc_no_ai = OpportunityService(
        session, tenant, sources=Sources(FakeSource([]), FakeSource([], configured=False)),
        clock=lambda: NOW,
    )
    assert "no AI provider" in svc_no_ai.run_profile(profile.id)["notes"][0]


def test_signals_become_companies_tenders_do_not(session):
    org, admin, product, tenant = seed(session)
    svc = OpportunityService(
        session, tenant, sources=Sources(FakeSource([TENDER]), FakeSource([SIGNAL])),
        clock=lambda: NOW,
    )
    profile = svc.save_profile(product.id, {"keywords": ["truck appointment"]})
    svc.run_profile(profile.id)
    tender = next(r for r in svc.list() if r.kind == "TENDER")
    signal = next(r for r in svc.list() if r.kind == "SIGNAL")
    with pytest.raises(ConflictError, match="OPPORTUNITY_TENDER_NOT_FOR_OUTREACH"):
        svc.add_to_companies(tender.id)
    added = svc.add_to_companies(signal.id)
    assert added.organization_company_id and added.status == "PURSUING"
    svc.update(tender.id, {"status": "BID_SUBMITTED", "notes": "Docs bought"})
    assert tender.status == "BID_SUBMITTED" and tender.notes == "Docs bought"
    with pytest.raises(ConflictError):
        svc.update(tender.id, {"status": "MAYBE"})
    assert [r.id for r in svc.list(status="DISMISSED")] == []

    reader = OpportunityService(
        session, TenantContext(org.id, admin.id, MembershipRole.READ_ONLY)
    )
    assert len(reader.list()) == 2
    with pytest.raises(AuthorizationError):
        reader.update(tender.id, {"status": "WON"})
    with pytest.raises(AuthorizationError):
        reader.run_profile(profile.id)


def test_daily_job_runs_due_profiles_and_emails_admins_once(session):
    org, admin, product, tenant = seed(session)
    service = OpportunityService(session, tenant)
    service.save_profile(product.id, {"keywords": ["truck appointment"]})
    session.commit()
    sent = []
    sources = Sources(FakeSource([TENDER]), FakeSource([SIGNAL]))

    def mail(to, subject, body):
        sent.append((to, subject, body))
        return True

    totals = run_due_profiles(session, sources=sources, now=NOW, send_email=mail)
    assert totals["profiles"] == 1 and totals["added"] == 2 and totals["digests"] == 1
    assert sent[0][0] == admin.email and sent[0][1] == "2 new opportunities found"
    assert "Open tenders" in sent[0][2] and "https://wb.test/1" in sent[0][2]
    assert all(r.notified_at for r in session.scalars(select(Opportunity)))

    # Within 20 hours the profile is not run again; nothing new means no email.
    assert run_due_profiles(session, sources=sources, now=NOW + timedelta(hours=2),
                            send_email=mail)["profiles"] == 0
    assert run_due_profiles(session, sources=sources, now=NOW + timedelta(hours=21),
                            send_email=mail)["digests"] == 0
    assert len(sent) == 1


def test_api_profiles_and_list(platform, monkeypatch):  # noqa: F811
    import marketingiq.application.opportunities as module

    client = platform["client"]
    with Session(platform["engine"]) as session:
        product = Product(organization_id=platform["home_id"], name="Gate tool", slug="gate")
        session.add(product)
        session.commit()
        product_id = product.id
    monkeypatch.setattr(
        module, "default_sources", lambda: Sources(FakeSource([TENDER]), FakeSource([SIGNAL]))
    )
    owner = login(client, "owner@platform.test")
    base = f"/api/v1/organizations/{platform['home_id']}/opportunities"
    saved = client.put(
        base + "/profiles",
        json={"product_id": product_id, "keywords": ["truck appointment"], "countries": ["SA"],
              "sources": ["WORLD_BANK", "AI_WEB"]},
        headers=owner,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["product_name"] == "Gate tool"
    ran = client.post(base + f"/profiles/{saved.json()['id']}/run", headers=owner)
    assert ran.status_code == 200 and ran.json()["added"] == 2
    items = client.get(base + "?kind=TENDER", headers=owner).json()
    assert [i["title"] for i in items] == [TENDER.title]
    tender_add = client.post(base + f"/{items[0]['id']}/add-to-companies", json={}, headers=owner)
    assert tender_add.status_code == 409
    dismissed = client.patch(base + f"/{items[0]['id']}", json={"status": "DISMISSED"},
                             headers=owner)
    assert dismissed.json()["status"] == "DISMISSED"
    assert client.get(base + "?kind=TENDER", headers=owner).json() == []
    assert len(client.get(base + "?status=ALL", headers=owner).json()) == 2
    signal = client.get(base + "?kind=SIGNAL", headers=owner).json()[0]
    agent_base = f"/api/v1/organizations/{platform['home_id']}/agent/runs/from-opportunities"
    no_pitch = client.post(agent_base, json={"opportunity_ids": [signal["id"]]}, headers=owner)
    # The product has no value proposition yet, so the agent can't write emails for it.
    assert no_pitch.status_code == 409
    assert no_pitch.json()["detail"] == "CAMPAIGN_DRAFT_VALUE_PROPOSITION_REQUIRED"
    with Session(platform["engine"]) as session:
        session.get(Product, product_id).value_proposition = "Faster gates."
        session.commit()
    started = client.post(agent_base, json={"opportunity_ids": [signal["id"]]}, headers=owner)
    assert started.status_code == 201, started.text
    assert started.json()["target_count"] == 1


def test_signals_start_an_agent_run_without_its_own_search(session):
    from marketingiq.application.campaign_agent import CampaignAgentService, discovery_rounds_for

    org, admin, product, tenant = seed(session)
    second = FoundOpportunity(
        source="AI_WEB", kind="SIGNAL", title="Dry port expansion in Riyadh",
        url="https://news.test/c", buyer_name="Dry Port Co", fit_score=80,
    )
    svc = OpportunityService(
        session, tenant, sources=Sources(FakeSource([TENDER]), FakeSource([SIGNAL, second])),
        clock=lambda: NOW,
    )
    profile = svc.save_profile(product.id, {"keywords": ["truck appointment"]})
    svc.run_profile(profile.id)
    rows = {r.title: r for r in svc.list()}
    tender, signal, other = rows[TENDER.title], rows[SIGNAL.title], rows[second.title]

    with pytest.raises(ConflictError, match="OPPORTUNITY_TENDER_NOT_FOR_OUTREACH"):
        svc.companies_for_agent([tender.id])
    with pytest.raises(ConflictError, match="OPPORTUNITY_DOMAIN_REQUIRED"):
        svc.companies_for_agent([signal.id, other.id])
    product_id, companies = svc.companies_for_agent(
        [signal.id, other.id, signal.id], {other.id: "dryport.test"}
    )
    assert product_id == product.id and len(companies) == 2
    assert companies[0]["source_urls"] == ["https://news.test/a"]
    assert companies[0]["found_because"].startswith("Opportunity radar: New container terminal")
    assert signal.status == "PURSUING" and other.buyer_domain == "dryport.test"

    agent = CampaignAgentService(session, tenant, deps=None, now=NOW)
    run = agent.start_with_companies(product_id, companies)
    assert run.target_count == 2 and run.credit_budget == 26
    assert run.discovery_rounds == discovery_rounds_for(2)
    assert [i["domain"] for i in run.items] == ["terminal.test", "dryport.test"]
    assert all(i["status"] == "QUEUED" for i in run.items)


def test_cited_links_match_retrieved_pages_despite_tracking_and_slashes():
    from marketingiq.infrastructure.opportunity_sources import country_matches, url_keys

    retrieved = url_keys("https://www.mawani.test/en/news/new-terminal/")
    assert url_keys("https://mawani.test/en/news/new-terminal?utm_source=openai") & retrieved
    assert not (url_keys("https://mawani.test/en/news/other") & retrieved)
    assert country_matches("Kingdom of Saudi Arabia (KSA), Jeddah", ["SA"])
    assert country_matches("Dubai", ["AE"]) and country_matches("مصر", ["EG"])
    assert country_matches("GCC", ["SA", "EG"]) and not country_matches("GCC", ["EG"])
    assert not country_matches("Brazil", ["SA"])


def test_tender_portal_search_is_limited_to_official_portals():
    from marketingiq.infrastructure.opportunity_sources import tender_domains

    assert tender_domains(["SA", "OM"])[:4] == [
        "etimad.sa", "mawani.gov.sa", "tenderboard.gov.om", "asyad.om",
    ]
    body = {
        "output": [
            {"type": "web_search_call", "action": {"type": "search", "sources": [
                {"url": "https://tenders.etimad.sa/Tender/Details/123"}]}},
            {"type": "message", "content": [{"type": "output_text", "text": "<result>" + json.dumps(
                {"opportunities": [{"kind": "TENDER", "title": "Truck appointment system",
                                    "country": "Saudi Arabia", "deadline": "2027-01-20",
                                    "fit_score": 88, "url": "https://tenders.etimad.sa/Tender/Details/123"}]}
            ) + "</result>"}]},
        ],
        "usage": {},
    }
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=body)

    search = AIOpportunitySearch(_settings(), httpx.Client(transport=httpx.MockTransport(handler)))
    profile = SellerProfile("Yard tool", "Truck appointments", ("truck appointment",), (), ("SA",))
    outcome = search.search(profile, NOW, portals=True)
    assert [i.source for i in outcome.items] == ["TENDER_PORTALS"]
    assert sent[0]["tools"][0]["filters"]["allowed_domains"][0] == "etimad.sa"
    assert "formal tenders only" in sent[0]["input"]
    # A normal search afterwards is not limited.
    search.search(profile, NOW)
    assert sent[1]["tools"] == [{"type": "web_search"}]


def test_tenders_closing_within_a_week_are_reminded_once(session):
    from marketingiq.application.opportunities import send_digest

    org, admin, product, tenant = seed(session)
    soon = FoundOpportunity(
        source="TENDER_PORTALS", kind="TENDER", title="Gate automation RFP",
        url="https://etimad.test/1", external_id="T-9", deadline_at=NOW + timedelta(days=15),
    )
    svc = OpportunityService(
        session, tenant, sources=Sources(FakeSource([]), FakeSource([], portal_items=[soon])),
        clock=lambda: NOW,
    )
    profile = svc.save_profile(
        product.id, {"keywords": ["gate automation"], "sources": ["TENDER_PORTALS"]}
    )
    svc.run_profile(profile.id)
    sent = []

    def mail(to, subject, body):
        sent.append((subject, body))
        return True

    assert send_digest(session, org.id, NOW, mail)  # announced as new
    assert not send_digest(session, org.id, NOW + timedelta(days=2), mail)  # nothing to say
    later = NOW + timedelta(days=10)  # five days before the deadline
    assert send_digest(session, org.id, later, mail)
    assert sent[-1][0] == "1 tender closing this week"
    assert "Gate automation RFP (deadline" in sent[-1][1] and "5 days left" in sent[-1][1]
    assert not send_digest(session, org.id, later + timedelta(days=1), mail)  # only once


def test_openai_out_of_credit_is_told_apart_from_rate_limits():
    from marketingiq.infrastructure.ai_discovery import AIDiscoveryError

    def respond(body):
        return lambda request: httpx.Response(429, json=body)

    quota = {"error": {"code": "insufficient_quota", "message": "You exceeded your quota"}}
    search = AIOpportunitySearch(
        _settings(), httpx.Client(transport=httpx.MockTransport(respond(quota)))
    )
    profile = SellerProfile("Yard tool", "Truck appointments", ("truck",), (), ("SA",))
    with pytest.raises(AIDiscoveryError) as caught:
        search.search(profile, NOW)
    assert caught.value.category == "INSUFFICIENT_BALANCE"
    limited = {"error": {"code": "rate_limit_exceeded", "message": "Rate limit reached"}}
    search = AIOpportunitySearch(
        _settings(), httpx.Client(transport=httpx.MockTransport(respond(limited)))
    )
    with pytest.raises(AIDiscoveryError) as caught:
        search.search(profile, NOW)
    assert caught.value.category == "RATE_LIMITED"
