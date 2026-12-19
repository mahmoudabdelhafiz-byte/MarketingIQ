"""Per-member access: sections, sending, products and a monthly credit limit."""

import pytest
from sqlalchemy.orm import Session
from test_accounts import PASSWORD, login, platform  # noqa: F401  (fixture)

from marketingiq.application.access import check_request, normalize, section_for_path
from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import AuthorizationError, ConflictError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import MembershipRole, Product


def test_sections_map_paths_and_admins_are_never_limited():
    assert section_for_path("/api/v1/organizations/o1/agent/runs") == "agent"
    assert section_for_path("/api/v1/organizations/o1/costs/report") == "reports"
    assert section_for_path("/api/v1/organizations/o1/team") is None
    member = TenantContext("o1", "u1", MembershipRole.MARKETING_USER, {"sections": ["agent"]})
    check_request(member, "POST", "/api/v1/organizations/o1/agent/runs")
    check_request(member, "GET", "/api/v1/organizations/o1/companies")  # shared read
    with pytest.raises(AuthorizationError):
        check_request(member, "POST", "/api/v1/organizations/o1/companies")
    with pytest.raises(AuthorizationError):
        check_request(member, "GET", "/api/v1/organizations/o1/costs/report")
    admin = TenantContext("o1", "u1", MembershipRole.ORGANIZATION_ADMIN, {"sections": []})
    check_request(admin, "GET", "/api/v1/organizations/o1/costs/report")


def test_sending_switch_and_normalize():
    drafts_only = TenantContext("o1", "u1", MembershipRole.MARKETING_USER, {"can_send": False})
    require_permission(drafts_only, Permission.GENERATE_CAMPAIGN_DRAFT)
    with pytest.raises(AuthorizationError, match="SENDING_NOT_ALLOWED"):
        require_permission(drafts_only, Permission.SEND_OUTBOUND_EMAIL)
    assert normalize({"sections": None, "can_send": True}, set()) is None
    with pytest.raises(ConflictError):
        normalize({"sections": ["nope"]}, set())
    with pytest.raises(ConflictError):
        normalize({"product_ids": ["p9"]}, {"p1"})
    assert normalize({"sections": ["companies", "agent"], "can_send": False}, set()) == {
        "sections": ["agent", "companies"],
        "can_send": False,
        "can_run_agent": False,
        "product_ids": None,
        "monthly_credit_limit": None,
    }


def test_invited_member_gets_the_chosen_access(platform):  # noqa: F811
    client = platform["client"]
    with Session(platform["engine"]) as session:
        allowed = Product(organization_id=platform["home_id"], name="Gate tool", slug="gate",
                          value_proposition="Faster gates.")
        other = Product(organization_id=platform["home_id"], name="Other", slug="other",
                        value_proposition="Other.")
        session.add_all([allowed, other])
        session.commit()
        allowed_id, other_id = allowed.id, other.id
    owner = login(client, "owner@platform.test")
    org = f"/api/v1/organizations/{platform['home_id']}"
    options = client.get(org + "/team/access-options", headers=owner).json()
    assert {s["key"] for s in options["sections"]} >= {"agent", "companies", "reports"}
    invited = client.post(org + "/team/invites", headers=owner, json={
        "email": "seller@platform.test", "role": "MARKETING_USER",
        "access": {"sections": ["agent", "companies"], "can_send": False, "can_run_agent": True,
                   "product_ids": [allowed_id], "monthly_credit_limit": 20},
    })
    assert invited.status_code == 201, invited.text
    token = platform["outbox"].link("seller@platform.test", "/join")
    accepted = client.post("/api/v1/invites/accept", json={
        "token": token, "full_name": "Seller", "password": PASSWORD})
    assert accepted.status_code == 200
    seller = {"Authorization": f"Bearer {accepted.json()['access_token']}"}

    me = client.get("/api/v1/me", headers=seller).json()
    membership = next(m for m in me["memberships"] if m["organization_id"] == platform["home_id"])
    assert membership["access"]["product_ids"] == [allowed_id]

    assert [p["id"] for p in client.get(org + "/products", headers=seller).json()] == [allowed_id]
    assert client.get(org + f"/products/{other_id}", headers=seller).status_code == 404
    blocked = client.post(org + "/products", headers=seller, json={"name": "X", "slug": "x"})
    assert blocked.status_code == 403 and blocked.json()["detail"] == "SECTION_NOT_ALLOWED"
    assert client.get(org + "/costs/report?days=30", headers=seller).status_code == 403
    assert client.get(org + "/companies", headers=seller).status_code == 200

    ids = []
    for domain in ("a-terminal.test", "b-terminal.test"):
        made = client.post(org + "/companies", headers=owner,
                           json={"domain": domain, "canonical_name": domain})
        ids.append(made.json()["id"])
    wrong = client.post(org + "/agent/runs/from-companies", headers=seller,
                        json={"relationship_ids": ids, "product_id": other_id})
    assert wrong.status_code == 403 and wrong.json()["detail"] == "PRODUCT_NOT_ALLOWED"
    run = client.post(org + "/agent/runs/from-companies", headers=seller,
                      json={"relationship_ids": ids, "product_id": allowed_id})
    assert run.status_code == 201, run.text
    assert run.json()["credit_budget"] == 20  # 2 x 13 capped by the monthly limit
    again = client.post(org + "/agent/runs/from-companies", headers=seller,
                        json={"relationship_ids": ids, "product_id": allowed_id})
    assert again.status_code == 409 and again.json()["detail"] == "MEMBER_CREDIT_LIMIT_REACHED"

    team = client.get(org + "/team", headers=owner).json()
    row = next(m for m in team["members"] if m["email"] == "seller@platform.test")
    assert row["credits_this_month"] == 20 and row["access"]["can_send"] is False

    assert client.put(org + f"/team/members/{row['user_id']}/access", headers=owner,
                      json={"can_run_agent": False}).status_code == 200
    denied = client.post(org + "/agent/runs/from-companies", headers=seller,
                         json={"relationship_ids": ids, "product_id": allowed_id})
    assert denied.status_code == 403  # a team member's role alone can't run the agent
    opened = client.put(org + f"/team/members/{row['user_id']}/access", headers=owner, json={})
    assert opened.status_code == 200 and opened.json()["access"] is None
    assert client.get(org + "/costs/report?days=30", headers=seller).status_code == 200
    owner_id = next(m["user_id"] for m in team["members"] if m["email"] == "owner@platform.test")
    admin = client.put(org + f"/team/members/{owner_id}/access", headers=owner,
                       json={"can_send": False})
    assert admin.status_code == 409


def test_run_agent_grant_applies_only_to_team_members():
    from marketingiq.application.authorization import has_permission

    member = TenantContext("o1", "u1", MembershipRole.MARKETING_USER, {"can_run_agent": True})
    assert has_permission(member, Permission.SPEND_PROVIDER_CREDITS)
    assert not has_permission(member, Permission.MANAGE_AUTOMATION_POLICIES)
    reader = TenantContext("o1", "u1", MembershipRole.READ_ONLY, {"can_run_agent": True})
    assert not has_permission(reader, Permission.IMPORT_COMPANIES)
    plain = TenantContext("o1", "u1", MembershipRole.MARKETING_USER, None)
    assert not has_permission(plain, Permission.IMPORT_COMPANIES)
