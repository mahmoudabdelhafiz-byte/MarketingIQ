"""Outreach playbook: AI-phrasing checks, test variants, proof points, postal address,
prior-consent countries and the variant results table."""

from __future__ import annotations

import json

import pytest
from test_campaign_agent import agent, no_research, queue_seeded, seed  # noqa: F401

from marketingiq.application import ai_tells
from marketingiq.application.errors import ConflictError
from marketingiq.application.variant_results import variant_results, verdict
from marketingiq.domain.campaign_ai import CampaignAIRequest
from marketingiq.domain.campaigns import CampaignDraft
from marketingiq.infrastructure.campaign_ai_provider import _prompt
from marketingiq.infrastructure.outbound import html_email, unsubscribe_footer


def test_clean_fixes_dashes_and_stock_openers_but_keeps_ranges():
    body = (
        "Hi Sara,\nI hope this email finds you well.\n"
        "Your gate team — busy as ever — handles 15–20 trucks an hour."
    )
    cleaned = ai_tells.clean(body)
    assert "finds you well" not in cleaned and "\u2014" not in cleaned
    assert "Your gate team, busy as ever, handles 15-20 trucks" in cleaned
    assert cleaned.startswith("Hi Sara,")


def test_check_lists_what_still_reads_machine_written():
    found = ai_tells.check(
        "Re: quick idea",
        "It's not about speed, it's about control. We leverage AI. The result? Faster gates.",
    )
    codes = {f["code"] for f in found}
    assert {"CONTRAST_REVEAL", "JARGON", "SELF_ANSWERED", "FAKE_THREAD"} <= codes
    assert ai_tells.check("gate times", "Hi Ali,\n\nYour terminal added two lanes.") == []


def request(variant, proofs=()):
    return CampaignAIRequest(
        company_name="Acme Ports", recipient_first_name="Ali", buyer_role="Terminal Manager",
        product_name="Yard tool", value_proposition="Fewer trucks waiting at the gate.",
        call_to_action="a short call", grounding_facts=(), variant=variant, proof_points=proofs,
    )


def test_prompt_carries_only_the_chosen_variant_and_proof_points():
    payload = json.loads(_prompt(request("V3", ("Cut gate waiting time by 30% at a GCC port",))))
    variant_rules = [r for r in payload["rules"] if r[:3] in {"V1:", "V2:", "V3:", "V4:"}]
    assert payload["variant"] == "V3" and len(variant_rules) == 1
    assert variant_rules[0].startswith("V3:")
    assert payload["proof_points"] == [
        {"key": "proof:1", "text": "Cut gate waiting time by 30% at a GCC port"}
    ]
    assert json.loads(_prompt(request("V9")))["variant"] == "V1"


def test_footer_carries_the_postal_address():
    text = unsubscribe_footer("Body", "https://u.test/x", "en", "HAM Holding\nCairo, Egypt")
    assert text.rstrip().endswith("HAM Holding\nCairo, Egypt")
    page = html_email("Body", None, "https://u.test/x", "en", (), "HAM Holding\nCairo, Egypt")
    assert "HAM Holding<br>Cairo, Egypt" in page
    assert "Cairo" not in unsubscribe_footer("Body", "https://u.test/x", "en", None)


def test_verdict_rules():
    rows = [
        {"variant": "V1", "positives": 1, "meetings": 0},
        {"variant": "V3", "positives": 1, "meetings": 1},
    ]
    assert verdict(rows)["status"] == "TOO_EARLY"
    rows = [
        {"variant": "V1", "positives": 1, "meetings": 0},
        {"variant": "V3", "positives": 4, "meetings": 2},
    ]
    assert verdict(rows) == {
        "status": "WINNER",
        "variant": "V3",
        "text": "V3 is ahead with 4 positive replies and 2 meetings. Keep it, and keep testing "
        "one other variant against it.",
    }
    rows = [
        {"variant": "V1", "positives": 3, "meetings": 0},
        {"variant": "V2", "positives": 4, "meetings": 0},
    ]
    assert verdict(rows)["status"] == "NO_WINNER"


def test_agent_records_the_variant_and_rotates(session, no_research):  # noqa: F811
    seeded = seed(session)
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    assert run.test_variants is True
    queue_seeded(run, seeded)
    svc.advance(run.id)
    svc.advance(run.id)
    item = run.items[0]
    assert item["variant"] == "V1" and item["ai_tells"] == []
    draft = session.get(CampaignDraft, item["draft_id"])
    assert draft.variant == "V1"
    # Next drafts in the same run rotate (no signals or proof points: V1 then V4).
    assert svc._next_variant(run, seeded["product"], []) == "V4"
    seeded["product"].proof_points = ["Cut gate waiting time by 30%"]
    assert svc._next_variant(run, seeded["product"], [{"x": 1}]) == "V2"
    run.test_variants = False
    assert svc._next_variant(run, seeded["product"], [{"x": 1}]) == "V1"
    assert variant_results(session, seeded["organization"].id) == []  # nothing sent yet


def test_prior_consent_countries_need_consent_specifically(session, no_research, monkeypatch):  # noqa: F811
    monkeypatch.setenv("STRICT_CONSENT_COUNTRIES", "AE")
    seeded = seed(session, country="AE")
    svc = agent(session, seeded)
    run = svc.start("Contact 1 company for CardIQ", credit_budget=0)
    queue_seeded(run, seeded)
    svc.advance(run.id)
    svc.advance(run.id)
    item = run.items[0]
    assert item["needs_lawful_basis"] and item["prior_consent_required"]
    with pytest.raises(ConflictError, match="AGENT_PRIOR_CONSENT_REQUIRED"):
        svc.approve(
            run.id, seeded["relationship"].id,
            lawful_basis="EXISTING_RELATIONSHIP", lawful_basis_source="Met at a fair",
        )
    svc.approve(
        run.id, seeded["relationship"].id,
        lawful_basis="CONSENT", lawful_basis_source="Asked us to email them, 1 Dec",
    )
    assert run.items[0]["status"] == "APPROVED"
