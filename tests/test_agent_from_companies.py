"""Starting the campaign agent on companies chosen from the Companies list."""

from sqlalchemy.orm import Session
from test_accounts import login, platform  # noqa: F401  (fixture)

from marketingiq.api.agent_routes import company_context
from marketingiq.application.playbooks import playbook_for_product
from marketingiq.domain.models import Product

NOTES = "\n".join([
    "Priority 1 (Gulf)",
    "2 terminals on this website:",
    "- Alpha Container Terminal | Container terminal | Jebel Ali, United Arab Emirates"
    " | operator: Alpha | port volume 2024: 15.5m TEU (whole port of Jebel Ali, not this"
    " terminal) | TOS: Navis N4 (Navis / Kaleris announcement) | SMDG AEJEA/AL",
    "- Beta Terminal | Multipurpose terminal | Sohar, Oman | SMDG OMSOH/BT",
    "Sources: SMDG Terminal Code List.",
])


def test_company_context_keeps_profile_and_tos_but_not_port_volume():
    text = company_context(NOTES)
    assert text.startswith("Operates 2 terminals, including Alpha Container Terminal")
    assert "Navis N4" in text and "TEU" not in text and "Priority" not in text
    single = company_context("- Gamma | Container terminal | Durban, South Africa | SMDG X")
    assert single == "Terminal: Gamma (container terminal, Durban, South Africa)."
    assert company_context("Met them at a trade show.") == ""
    assert company_context(None) == ""


def test_manpoweriq_playbook_targets_terminals():
    playbook = playbook_for_product("ManpowerIQ", "manpoweriq")
    assert playbook.version == 2 and playbook.status == "active"
    segment = playbook.segment_for(["Container terminal", "Port of Sohar"])
    assert segment["id"] == "container_terminals"
    assert playbook.committee_role("Workforce Planning Manager") == "champion"


def test_api_starts_a_run_on_chosen_companies(platform):  # noqa: F811
    client = platform["client"]
    with Session(platform["engine"]) as session:
        product = Product(
            organization_id=platform["home_id"], name="Gate tool", slug="gate",
            value_proposition="Faster gates.",
        )
        session.add(product)
        session.commit()
        product_id = product.id
    owner = login(client, "owner@platform.test")
    org = f"/api/v1/organizations/{platform['home_id']}"
    first = client.post(org + "/companies", json={
        "domain": "alpha-terminal.test", "canonical_name": "Alpha Terminal",
        "lifecycle_status": "discovered", "private_notes": NOTES,
    }, headers=owner)
    assert first.status_code == 201, first.text
    second = client.post(org + "/companies", json={
        "domain": "beta-port.test", "canonical_name": "Beta Port",
    }, headers=owner)
    ids = [second.json()["id"], first.json()["id"]]

    started = client.post(org + "/agent/runs/from-companies", json={
        "relationship_ids": ids, "product_id": product_id,
    }, headers=owner)
    assert started.status_code == 201, started.text
    run = started.json()
    assert run["target_count"] == 2 and run["credit_budget"] == 26
    items = run["items"]
    assert [i["domain"] for i in items] == ["beta-port.test", "alpha-terminal.test"]
    assert items[1]["context"].startswith("Operates 2 terminals")
    assert items[0]["context"] is None

    missing = client.post(org + "/agent/runs/from-companies", json={
        "relationship_ids": ["nope"], "product_id": product_id,
    }, headers=owner)
    assert missing.status_code == 409 and missing.json()["detail"] == "AGENT_COMPANIES_NOT_FOUND"


def test_industry_criterion_matches_a_phrase_or_any_alternative():
    from marketingiq.application.fit import FitAssessmentService

    compare = FitAssessmentService._compare
    assert compare("industry", "terminal", "Container terminal")[0] == "MATCH"
    assert compare("industry", "terminal|port", "Port authority")[0] == "MATCH"
    assert compare("industry", "terminal|port", "Retail")[0] == "NO_MATCH"
    assert compare("country", "SA|AE", "AE")[0] == "MATCH"
    assert compare("country", "SA|AE", "EG")[0] == "NO_MATCH"
