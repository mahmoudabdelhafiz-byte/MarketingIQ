"""Playbooks: versioned prompts, ICP scoring with evidence, buying signals, sequences, consent."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta

import pytest
from test_campaigns import seed_campaign

from marketingiq.application.buying_signals import BuyingSignalService, PageText, detect
from marketingiq.application.errors import ConflictError
from marketingiq.application.lead_scoring import LeadScoringService
from marketingiq.application.local_calendar import (
    calendar_note,
    describe,
    next_outreach_day,
    skipped_reasons,
)
from marketingiq.application.playbooks import (
    ROOT as PLAYBOOK_ROOT,
)
from marketingiq.application.playbooks import (
    all_playbooks,
    playbook_for_product,
    signal_library,
    validate,
)
from marketingiq.application.prompt_runner import PromptRunner
from marketingiq.application.sales_assist import SalesAssistService
from marketingiq.application.sequences import SequenceService, arrange
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import (
    AuditLog,
    BuyerRoleMatch,
    CompanyFact,
    CompanyIdentifier,
    ContactCandidate,
    ContactEmail,
    DataClassification,
    EmailVerificationStatus,
    LeadQualification,
    MembershipRole,
    ProductStatus,
    RedistributionStatus,
)
from marketingiq.domain.outbound import SuppressionEntry, SuppressionSource
from marketingiq.domain.outreach_plans import SequenceStepStatus
from marketingiq.infrastructure.llm_clients import LLMResponse
from marketingiq.prompts import ROOT as PROMPT_ROOT
from marketingiq.prompts import available, load_prompt

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)  # a Monday


# ---------------------------------------------------------------------------------- prompts
def test_every_prompt_file_is_locked_and_loads():
    lock = json.loads((PROMPT_ROOT / "versions.lock.json").read_text(encoding="utf-8"))
    on_disk = {
        f"{path.parent.name}/{path.name}": hashlib.sha256(path.read_bytes()).hexdigest()
        for path in PROMPT_ROOT.glob("*/v*.md")
    }
    assert on_disk == lock, (
        "A published prompt changed or a new one is not locked. Never edit a published "
        "version: add v<N+1>.md and record its sha256 in prompts/versions.lock.json."
    )
    for prompt_id, versions in available().items():
        for version in versions:
            prompt = load_prompt(prompt_id, version)
            assert prompt.ref.startswith(f"{prompt_id}@v{version}#")
            assert prompt.system and prompt.rules
            origin = prompt.header.get("derived_from", "")
            # Adapted prompts must name their MIT source; prompts written here say "original".
            assert "MIT" in origin or origin.startswith("original") or prompt_id == "llms-txt"


def test_prompt_notice_keeps_mit_licence():
    notice = (PROMPT_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Permission is hereby granted, free of charge" in notice
    assert "AgentLand Contributors" in notice


# ---------------------------------------------------------------------------------- playbooks
def test_all_product_playbooks_validate_and_match_products():
    books = all_playbooks()
    assert {"cardiq", "techselectai", "unifyri", "attendanceiq", "manpoweriq", "cctviq"} <= set(
        books
    )
    assert {"yardsyncs", "portsyncs", "terminal-intelligence"} <= set(books)
    for key, book in books.items():
        validate(book.data, key, book.version)
        assert 4 <= len(book.sequence) <= 6
        assert book.data.get("licence_note")
    assert playbook_for_product("CardIQ").key == "cardiq"
    assert playbook_for_product("CardIQ Identity").key == "cardiq"
    assert playbook_for_product("Unknown thing") is None


def test_validate_rejects_bad_playbooks():
    data = json.loads((PLAYBOOK_ROOT / "cardiq.v1.json").read_text(encoding="utf-8"))
    broken = dict(data, sequence=data["sequence"][:2])
    with pytest.raises(ValueError, match="4 to 6 steps"):
        validate(broken, "cardiq", 1)
    bad_signal = dict(data, signals=[{"id": "made_up", "tier": 1}])
    with pytest.raises(ValueError, match="unknown signal"):
        validate(bad_signal, "cardiq", 1)


def test_signal_patterns_compile():
    import re

    for signal in signal_library().values():
        for pattern in signal.get("en", []):
            re.compile(pattern, re.I)
        assert signal.get("label")


# ---------------------------------------------------------------------------------- calendar
def test_calendar_skips_weekends_by_country():
    friday = date(2026, 12, 4)
    assert describe(friday, "SA").weekend and describe(friday, "EG").weekend
    assert not describe(friday, "AE").weekend
    assert describe(date(2026, 12, 5), "AE").weekend  # Saturday
    assert next_outreach_day(friday, "SA").day == date(2026, 12, 6)  # Sunday is a working day


def test_calendar_avoids_eid_and_last_ten_nights_and_flags_ramadan():
    first_day = describe(date(2027, 2, 15), "SA")
    assert first_day.ramadan and not first_day.last_ten_nights
    assert calendar_note(first_day).startswith("Ramadan")
    chosen = next_outreach_day(date(2027, 3, 2), "SA")  # last ten days, then Eid al-Fitr
    assert chosen.day > date(2027, 3, 13)
    assert any(
        "Ramadan" in r or "Eid" in r for r in skipped_reasons(date(2027, 3, 2), chosen.day, "SA")
    )
    assert describe(date(2026, 9, 23), "SA").holiday == "Saudi National Day"
    assert describe(date(2026, 12, 2), "AE").holiday == "UAE National Day"


# ---------------------------------------------------------------------------------- signals
def page(text, url="https://acme.example.com.sa/news"):
    return PageText(url, text, NOW)


def defs(*ids):
    library = signal_library()
    return [{**library[i], "id": i, "tier": 1} for i in ids]


def test_detects_english_and_arabic_signals_with_quote_and_url():
    pages = [
        page("Home. We opened a new branch in Jeddah in 2026. Contact us."),
        page(
            "تحذير: انتحال صفة الشركة عبر حسابات وهمية على وسائل التواصل.",
            "https://acme.example.com.sa/ar",
        ),
    ]
    hits = {
        h.signal_id: h
        for h in detect(pages, defs("new_branch_expansion", "impersonation_warning"), NOW)
    }
    assert hits["new_branch_expansion"].quote == "We opened a new branch in Jeddah in 2026."
    assert hits["new_branch_expansion"].url == "https://acme.example.com.sa/news"
    assert not hits["new_branch_expansion"].stale
    assert "انتحال" in hits["impersonation_warning"].quote
    assert hits["impersonation_warning"].url.endswith("/ar")


def test_old_signals_are_stale_and_no_match_means_no_signal():
    hits = detect(
        [page("In 2021 we opened a new office in Cairo.")], defs("new_branch_expansion"), NOW
    )
    assert hits and hits[0].stale and hits[0].years == (2021,)
    assert (
        detect([page("We make good coffee.")], defs("new_branch_expansion", "tender_rfp"), NOW)
        == []
    )


# ---------------------------------------------------------------------------------- seed
def seed_cardiq(session, *, country=None, domain="acme-logistics.com.sa", title="CEO"):
    seeded = seed_campaign(session)
    product = seeded["product"]
    product.name, product.slug = "CardIQ", "cardiq-" + product.slug
    product.value_proposition = "CardIQ issues verifiable digital ID cards for staff."
    product.status = ProductStatus.ACTIVE
    company = seeded["company"]
    company.industry = "Logistics"
    company.employee_min, company.employee_max = 500, 1000
    company.country_code = country
    session.add(
        CompanyIdentifier(
            company_id=company.id,
            kind="DOMAIN",
            value=domain,
            normalized_value=domain,
            is_primary=True,
        )
    )
    contact = seeded["contact"]
    contact.job_title = title
    session.flush()
    tenant = TenantContext(
        seeded["organization"].id, seeded["user"].id, MembershipRole.MARKETING_USER
    )
    return seeded, tenant


def add_contact(session, seeded, name, title, email=None):
    qualification = (
        session.query(LeadQualification)
        .filter_by(organization_company_id=seeded["relationship"].id)
        .one()
    )
    contact = ContactCandidate(
        organization_id=seeded["organization"].id,
        organization_company_id=seeded["relationship"].id,
        company_id=seeded["company"].id,
        qualification_id=qualification.id,
        provider_key="MANUAL",
        first_name=name.split()[0],
        last_name=name.split()[-1],
        full_name=name,
        job_title=title,
        normalized_buyer_role=title.lower(),
        buyer_role_match=BuyerRoleMatch.UNKNOWN,
        buyer_role_match_reason="Added in test",
        confidence=90,
        discovered_at=NOW,
        classification=DataClassification.CUSTOMER_PROVIDED,
        redistribution_status=RedistributionStatus.RESTRICTED,
    )
    session.add(contact)
    session.flush()
    if email:
        session.add(
            ContactEmail(
                contact_id=contact.id,
                email=email,
                source_provider="MANUAL",
                verification_status=EmailVerificationStatus.VALID,
                verification_score=95,
                found_at=NOW,
                verified_at=NOW,
                classification=DataClassification.CUSTOMER_PROVIDED,
                redistribution_status=RedistributionStatus.RESTRICTED,
            )
        )
        session.flush()
    return contact


class FakePublic:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def _fetch(self, url, allowed_hosts=None):
        from marketingiq.domain.providers import ProviderError

        self.calls.append(url)
        host = url.split("/")[2]
        assert host in allowed_hosts
        if url not in self.pages:
            raise ProviderError("Public page returned HTTP 404")
        return url, self.pages[url], NOW


# ---------------------------------------------------------------------------------- scoring
def test_score_shows_every_point_with_evidence_and_gaps(session):
    seeded, tenant = seed_cardiq(session)
    score = LeadScoringService(session, tenant, NOW).score(
        seeded["relationship"].id, seeded["product"].id
    )
    parts = {p["part"]: p for p in score["parts"]}
    assert parts["Firmographic fit"]["points"] == 35  # logistics segment, .sa domain, 500-1000
    country = next(c for c in parts["Firmographic fit"]["criteria"] if c["name"] == "Country")
    assert country["evidence"][0]["url"] == "https://acme-logistics.com.sa/"
    assert parts["Buying signals"]["points"] == 0
    assert parts["Stakeholders"]["points"] == 8 + 6  # CEO + sendable email, no champion
    assert score["score"] == 49 and score["tier"] == "C"
    assert any("Single-threaded" in g for g in score["gaps"])
    assert any("buying signal" in g for g in score["gaps"])
    assert score["contacts"][0]["committee_role"] == "economic_buyer"
    assert sum(p["max"] for p in score["parts"]) == 100


def test_unknown_data_scores_zero_not_a_guess(session):
    seeded, tenant = seed_cardiq(session, domain="acme-logistics.com")
    company = seeded["company"]
    company.industry, company.employee_min, company.employee_max = None, None, None
    session.query(CompanyFact).filter_by(company_id=company.id).delete()
    session.flush()
    score = LeadScoringService(session, tenant, NOW).score(
        seeded["relationship"].id, seeded["product"].id
    )
    firmographic = score["parts"][0]
    assert {c["result"] for c in firmographic["criteria"]} == {"UNKNOWN"}
    assert firmographic["points"] == 0


def test_existing_customer_is_disqualified(session):
    seeded, tenant = seed_cardiq(session)
    seeded["relationship"].lifecycle_status = "customer"
    session.flush()
    score = LeadScoringService(session, tenant, NOW).score(
        seeded["relationship"].id, seeded["product"].id
    )
    assert score["score"] == 0 and score["tier"] == "D" and score["disqualified"]


def test_signal_refresh_stores_sourced_facts_and_raises_score(session):
    seeded, tenant = seed_cardiq(session)
    public = FakePublic(
        {
            "https://acme-logistics.com.sa/": (
                '<html><body><a href="/news">News</a><a href="https://other.com/x">x</a>'
                "<p>Welcome.</p></body></html>"
            ),
            "https://acme-logistics.com.sa/news": (
                "<html><body><p>Beware of fake recruiters using our name.</p>"
                "<p>In 2019 we opened a new office in Dammam.</p></body></html>"
            ),
        }
    )
    result = BuyingSignalService(session, tenant, public, NOW).refresh(
        seeded["relationship"].id, seeded["product"].id
    )
    assert "https://other.com/x" not in public.calls
    by_id = {s["signal"]: s for s in result["signals"]}
    assert by_id["impersonation_warning"]["source_url"] == "https://acme-logistics.com.sa/news"
    assert by_id["impersonation_warning"]["quote"] == "Beware of fake recruiters using our name."
    assert by_id["new_branch_expansion"]["stale"] is True
    score = LeadScoringService(session, tenant, NOW).score(
        seeded["relationship"].id, seeded["product"].id
    )
    assert score["parts"][1]["points"] == 15  # tier 1 counts, the stale one does not
    # a second check supersedes the earlier facts instead of piling them up
    BuyingSignalService(session, tenant, public, NOW + timedelta(minutes=1)).refresh(
        seeded["relationship"].id, seeded["product"].id
    )
    current = BuyingSignalService(session, tenant, None, NOW + timedelta(minutes=2)).current(
        seeded["company"].id
    )
    assert len([s for s in current if s["signal"] == "impersonation_warning"]) == 1


def test_signal_refresh_needs_a_domain(session):
    seeded, tenant = seed_cardiq(session)
    session.query(CompanyIdentifier).delete()
    session.flush()
    with pytest.raises(ConflictError, match="COMPANY_DOMAIN_REQUIRED"):
        BuyingSignalService(session, tenant, FakePublic({}), NOW).refresh(
            seeded["relationship"].id, seeded["product"].id
        )


# ---------------------------------------------------------------------------------- sequences
def test_arrange_consent_mode_opens_on_linkedin():
    book = playbook_for_product("CardIQ")
    steps = arrange(book.sequence, consent_mode=True)
    assert [s["channel"] for s in steps[:2]] == ["LINKEDIN_CONNECT", "LINKEDIN_MESSAGE"]
    assert steps[1]["purpose"].lower().startswith("ask permission")
    assert 4 <= len(steps) <= 6 and [s["step"] for s in steps] == list(range(1, len(steps) + 1))
    assert arrange(book.sequence, consent_mode=False)[0]["channel"] == "EMAIL"


def test_saudi_sequence_blocks_email_until_consent_then_unblocks(session):
    seeded, tenant = seed_cardiq(session)
    svc = SequenceService(session, tenant, now=NOW)
    steps = svc.plan(seeded["relationship"].id, seeded["product"].id, seeded["contact"].id)
    assert steps[0]["channel"] == "LINKEDIN_CONNECT"
    emails = [s for s in steps if s["channel"].startswith("EMAIL")]
    assert emails and all(s["status"] == SequenceStepStatus.BLOCKED for s in emails)
    assert all("Saudi PDPL" in s["blocked_reason"] for s in emails)
    for s in steps:
        assert date.fromisoformat(str(s["planned_for"])[:10]).weekday() not in {4, 5}
    with pytest.raises(ConflictError, match="STEP_BLOCKED"):
        svc.decide(seeded["relationship"].id, emails[0]["id"], "approve")

    svc.record_consent(
        seeded["relationship"].id,
        seeded["contact"].id,
        "EMAIL",
        "CONSENT",
        "Replied yes on LinkedIn on 2026-11-30",
    )
    after = {s["id"]: s for s in svc.list(seeded["relationship"].id, seeded["product"].id)}
    assert all(after[s["id"]]["status"] == SequenceStepStatus.DRAFT for s in emails)
    calls = [s for s in after.values() if s["channel"] == "CALL"]
    assert all(s["status"] == SequenceStepStatus.BLOCKED for s in calls)  # calls need ANY


def test_uae_sequence_starts_with_email_and_templates_carry_opt_out(session):
    seeded, tenant = seed_cardiq(session, country="AE", domain="acme-logistics.ae")
    steps = SequenceService(session, tenant, now=NOW).plan(
        seeded["relationship"].id, seeded["product"].id, seeded["contact"].id, "en"
    )
    assert steps[0]["channel"] == "EMAIL" and steps[0]["draft_source"] == "CAMPAIGNS_TAB"
    assert "campaign-email@v4#" in steps[0]["body"]
    follow_ups = [s for s in steps if s["channel"] in {"EMAIL_FOLLOW_UP", "EMAIL_BREAKUP"}]
    assert follow_ups and all("unsubscribe" in s["body"].lower() for s in follow_ups)
    assert all(s["status"] == SequenceStepStatus.DRAFT for s in follow_ups)
    connect = next(s for s in steps if s["channel"] == "LINKEDIN_CONNECT")
    assert len(connect["body"]) <= 300 and connect["draft_source"] == "TEMPLATE"


def test_suppressed_contact_gets_no_drafts(session):
    seeded, tenant = seed_cardiq(session, country="AE")
    session.add(
        SuppressionEntry(
            organization_id=seeded["organization"].id,
            email_normalized="ava.one@example.test",
            source=SuppressionSource.OPT_OUT,
            reason="Replied unsubscribe",
        )
    )
    session.flush()
    steps = SequenceService(session, tenant, now=NOW).plan(
        seeded["relationship"].id, seeded["product"].id, seeded["contact"].id
    )
    assert {s["status"] for s in steps} == {SequenceStepStatus.SKIPPED}


def test_gate_whatsapp_needs_opt_in_everywhere(session):
    seeded, tenant = seed_cardiq(session, country="AE")
    svc = SequenceService(session, tenant, now=NOW)
    status, reason = svc._gate("WHATSAPP", False, [], False, "AE")
    assert status == SequenceStepStatus.BLOCKED and "opt-in" in reason
    status, _ = svc._gate("EMAIL_FOLLOW_UP", False, [], False, "AE")
    assert status == SequenceStepStatus.DRAFT  # UAE is not a consent country by default


def test_arabic_templates_carry_arabic_opt_out(session):
    seeded, tenant = seed_cardiq(session)  # .sa domain -> Arabic when "auto", consent mode
    steps = SequenceService(session, tenant, now=NOW).plan(
        seeded["relationship"].id, seeded["product"].id, seeded["contact"].id, "auto"
    )
    assert all(s["language"] == "ar" for s in steps)
    breakup = next(s for s in steps if s["channel"] == "EMAIL_BREAKUP")
    assert "إلغاء" in breakup["body"]


class FakeLLM:
    model = "fake-model"

    def __init__(self, text):
        self.text = text
        self.calls = []

    def complete(self, body, max_output_tokens=1200, system=None):
        self.calls.append((json.loads(body), system))
        return LLMResponse(text=self.text, input_tokens=100, output_tokens=40)


def test_ai_draft_uses_versioned_prompt_and_logs_tokens(session):
    seeded, tenant = seed_cardiq(session, country="AE", domain="acme.ae")
    llm = FakeLLM(
        json.dumps({"subject": None, "body": "Hello Ava, glad to connect.", "used_fact_keys": []})
    )
    steps = SequenceService(session, tenant, PromptRunner(llm, "fake-model"), now=NOW).plan(
        seeded["relationship"].id, seeded["product"].id, seeded["contact"].id
    )
    connect = next(s for s in steps if s["channel"] == "LINKEDIN_CONNECT")
    assert connect["draft_source"] == "AI"
    assert connect["prompt_ref"] == load_prompt("sequence-step").ref
    payload, system = llm.calls[0]
    assert system == load_prompt("sequence-step").system
    assert payload["rules"] == list(load_prompt("sequence-step").rules)
    logs = session.query(AuditLog).filter_by(action="playbook.ai_assist").all()
    assert logs and logs[0].metadata_json["input_tokens"] == 100


# ---------------------------------------------------------------------------------- assists
def test_discovery_brief_template_uses_sources_and_playbook_questions(session):
    seeded, tenant = seed_cardiq(session)
    add_contact(session, seeded, "Mona Saleh", "HR Director")
    brief = SalesAssistService(session, tenant, now=NOW).discovery_brief(
        seeded["relationship"].id, seeded["product"].id
    )
    assert brief["draft_source"] == "TEMPLATE"
    assert brief["brief"]["questions"] == playbook_for_product("CardIQ").data["discovery_questions"]
    assert any("acme-logistics.com.sa" in item["source"] for item in brief["researched_context"])
    assert "evaluator" in brief["stakeholder_roles_not_found"]


def test_proposal_and_linkedin_post_need_ai(session):
    seeded, tenant = seed_cardiq(session)
    svc = SalesAssistService(session, tenant, now=NOW)
    with pytest.raises(ConflictError, match="AI_NOT_CONFIGURED"):
        svc.proposal_outline(seeded["relationship"].id, seeded["product"].id, "x" * 60, None)
    with pytest.raises(ConflictError, match="DISCOVERY_NOTES_REQUIRED"):
        svc.proposal_outline(seeded["relationship"].id, seeded["product"].id, "short", None)
    with pytest.raises(ConflictError, match="AI_NOT_CONFIGURED"):
        svc.linkedin_post(seeded["product"].id, None, "en")


def test_llms_txt_lists_only_product_descriptions(session):
    seeded, tenant = seed_cardiq(session)
    text = SalesAssistService(session, tenant, now=NOW).llms_txt("https://barmageyat.example")
    assert text.startswith("# Campaign Tenant")
    assert "- CardIQ: CardIQ issues verifiable digital ID cards for staff." in text
    assert "> Website: https://barmageyat.example" in text


def test_product_spec_doc_matches_playbooks():
    import subprocess
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parent.parent / "scripts" / "playbook_spec.py"
    result = subprocess.run([sys.executable, str(script), "--check"], check=False)
    assert result.returncode == 0, "Run: python scripts/playbook_spec.py"


def test_menu_labels_are_not_signals():
    pages = [page("Products\nWarehouse Automation\nContact")]
    assert detect(pages, defs("digital_transformation"), NOW) == []


def test_sequence_starts_on_the_recipients_local_date():
    from marketingiq.application.local_calendar import local_date

    late_utc = datetime(2026, 11, 29, 23, 0, tzinfo=UTC)
    assert local_date(late_utc, "SA") == date(2026, 11, 30)
    assert local_date(late_utc, None) == date(2026, 11, 29)
