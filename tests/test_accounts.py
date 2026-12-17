"""SaaS accounts: request access, approval, verification, invitations, reset, mailbox, plans."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from marketingiq.api.app import create_app
from marketingiq.application.auth import hash_password
from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.mailboxes import MailboxService, make_resolver
from marketingiq.application.plans import AI, PlanLimitReached, ensure_allowance, within_allowance
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.accounts import OrganizationMailbox
from marketingiq.domain.models import (
    Base,
    MembershipRole,
    Organization,
    OrganizationMembership,
    User,
)

SECRET = "a-secure-test-secret-that-is-long-enough"
PASSWORD = "correct horse battery"


class Outbox:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []

    def __call__(self, to, subject, body):
        self.sent.append((to, subject, body))
        return True

    def to(self, email):
        return [item for item in self.sent if item[0] == email]

    def link(self, email, path):
        for _to, _subject, body in reversed(self.to(email)):
            match = re.search(re.escape(path) + r"\?t=([A-Za-z0-9._\-]+)", body)
            if match:
                return match.group(1)
        raise AssertionError(f"no {path} link sent to {email}")


@pytest.fixture()
def platform(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'accounts.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        owner = User(
            email="owner@platform.test", password_hash=hash_password(PASSWORD), is_super_admin=True
        )
        home = Organization(name="Home", slug="home")
        session.add_all([owner, home])
        session.flush()
        session.add(
            OrganizationMembership(
                organization_id=home.id, user_id=owner.id, role=MembershipRole.ORGANIZATION_ADMIN
            )
        )
        session.commit()
        home_id = home.id
    app = create_app(url, SECRET, public_base_url="https://app.example.test")
    outbox = Outbox()
    app.state.account_mailer = outbox
    return {"client": TestClient(app), "outbox": outbox, "engine": engine, "home_id": home_id}


def login(client, email, password=PASSWORD):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def sign_up(client, email="sara@acme.test"):
    return client.post(
        "/api/v1/auth/signup",
        json={
            "company_name": "Acme Trading",
            "full_name": "Sara Ali",
            "email": email,
            "password": PASSWORD,
            "website": "acme.test",
            "country_code": "sa",
            "note": "We sell HR software",
        },
    )


def test_request_access_approval_and_team_invitation(platform):
    client, outbox = platform["client"], platform["outbox"]
    assert sign_up(client).status_code == 201
    assert sign_up(client).status_code == 409  # same email again
    assert any("New access request: Acme Trading" in s for _t, s, _b in outbox.to(
        "owner@platform.test"
    ))

    sara = login(client, "sara@acme.test")
    me = client.get("/api/v1/me", headers=sara).json()
    membership = me["memberships"][0]
    assert membership["organization_status"] == "PENDING" and membership["plan"] == "TRIAL"
    assert me["email_verified"] is False
    org_id = membership["organization_id"]
    blocked = client.get(f"/api/v1/organizations/{org_id}/team", headers=sara)
    assert blocked.status_code == 403 and blocked.json()["detail"] == "ORGANIZATION_PENDING"

    token = outbox.link("sara@acme.test", "/verify-email")
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200
    assert client.get("/api/v1/me", headers=sara).json()["email_verified"] is True

    # Only the platform owner sees and approves organizations.
    assert client.get("/api/v1/admin/organizations", headers=sara).status_code == 403
    owner = login(client, "owner@platform.test")
    orgs = client.get("/api/v1/admin/organizations", headers=owner).json()
    acme = next(o for o in orgs if o["id"] == org_id)
    assert acme["owner_verified"] and acme["website"] == "https://acme.test"
    assert acme["uses_platform_mailbox"] is False and acme["country_code"] == "SA"
    approved = client.post(
        f"/api/v1/admin/organizations/{org_id}/status", headers=owner, json={"status": "ACTIVE"}
    )
    assert approved.status_code == 200
    assert any("account is ready" in s for _t, s, _b in outbox.to("sara@acme.test"))

    team = client.get(f"/api/v1/organizations/{org_id}/team", headers=sara).json()
    assert team["plan"]["plan"] == "TRIAL" and team["plan"]["seats"] == {"used": 1, "limit": 2}

    invited = client.post(
        f"/api/v1/organizations/{org_id}/team/invites",
        headers=sara,
        json={"email": "omar@acme.test", "role": "MARKETING_USER"},
    )
    assert invited.status_code == 201
    invite = outbox.link("omar@acme.test", "/join")
    details = client.get(f"/api/v1/invites/{invite}").json()
    assert details == {
        "organization_name": "Acme Trading",
        "email": "omar@acme.test",
        "role": "MARKETING_USER",
        "has_account": False,
    }
    accepted = client.post(
        "/api/v1/invites/accept",
        json={"token": invite, "full_name": "Omar N", "password": PASSWORD},
    )
    assert accepted.status_code == 200
    omar = {"Authorization": f"Bearer {accepted.json()['access_token']}"}
    omar_me = client.get("/api/v1/me", headers=omar).json()
    assert omar_me["memberships"][0]["role"] == "MARKETING_USER" and omar_me["email_verified"]
    assert client.post("/api/v1/invites/accept", json={"token": invite}).status_code == 409

    # The trial has two seats: both are used now.
    full = client.post(
        f"/api/v1/organizations/{org_id}/team/invites",
        headers=sara,
        json={"email": "third@acme.test", "role": "READ_ONLY"},
    )
    assert full.status_code == 409 and full.json()["detail"] == "PLAN_LIMIT_SEATS"
    # Non-admins cannot manage the team; the last admin cannot be demoted.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/team/invites",
            headers=omar,
            json={"email": "x@acme.test"},
        ).status_code
        == 403
    )
    sara_id = me["id"]
    demote = client.put(
        f"/api/v1/organizations/{org_id}/team/members/{sara_id}",
        headers=sara,
        json={"role": "READ_ONLY"},
    )
    assert demote.json()["detail"] == "TEAM_LAST_ADMIN"

    # Suspending blocks the organization again; the owner's own organization is protected.
    client.post(
        f"/api/v1/admin/organizations/{org_id}/status", headers=owner, json={"status": "SUSPENDED"}
    )
    assert client.get(f"/api/v1/organizations/{org_id}/team", headers=sara).status_code == 403
    own = client.post(
        f"/api/v1/admin/organizations/{platform['home_id']}/status",
        headers=owner,
        json={"status": "SUSPENDED"},
    )
    assert own.json()["detail"] == "ORGANIZATION_IS_YOURS"


def test_password_reset_link_works_once(platform):
    client, outbox = platform["client"], platform["outbox"]
    sign_up(client, "lina@shop.test")
    assert (
        client.post("/api/v1/auth/forgot-password", json={"email": "nobody@x.test"}).status_code
        == 202
    )
    assert outbox.to("nobody@x.test") == []
    client.post("/api/v1/auth/forgot-password", json={"email": "LINA@shop.test"})
    token = outbox.link("lina@shop.test", "/reset-password")
    short = client.post("/api/v1/auth/reset-password", json={"token": token, "password": "short"})
    assert short.json()["detail"] == "ACCOUNT_PASSWORD_TOO_SHORT"
    new_password = "a much longer new password"
    changed = client.post(
        "/api/v1/auth/reset-password", json={"token": token, "password": new_password}
    )
    assert changed.status_code == 200
    login(client, "lina@shop.test", new_password)
    again = client.post(
        "/api/v1/auth/reset-password", json={"token": token, "password": "another long password"}
    )
    assert again.json()["detail"] == "ACCOUNT_LINK_EXPIRED"


def test_signup_is_rate_limited(platform):
    client = platform["client"]
    codes = [sign_up(client, "spam@x.test").status_code for _ in range(4)]
    assert codes[-1] == 429


def test_account_pages_are_served(platform):
    client = platform["client"]
    for path in ("/signup", "/verify-email", "/forgot-password", "/reset-password", "/join"):
        page = client.get(path)
        assert page.status_code == 200 and "/static/account.js" in page.text
        assert "{{" not in page.text
    assert "innerHTML" not in client.get("/static/account.js").text


# Mailbox routing ---------------------------------------------------------------------------------


class PlatformSender:
    key = "SMTP"
    configured = True


def test_only_allowed_organizations_use_the_platform_mailbox(platform):
    cipher = TokenCipher(SECRET)
    resolve = make_resolver(cipher)
    platform_sender = PlatformSender()
    with Session(platform["engine"]) as session:
        home = session.get(Organization, platform["home_id"])
        customer = Organization(
            name="Customer", slug="customer", status="ACTIVE", uses_platform_mailbox=False
        )
        admin = User(email="admin@customer.test", password_hash=hash_password(PASSWORD))
        session.add_all([customer, admin])
        session.flush()
        session.add(
            OrganizationMembership(
                organization_id=customer.id,
                user_id=admin.id,
                role=MembershipRole.ORGANIZATION_ADMIN,
            )
        )
        session.flush()
        assert resolve(session, home.id, platform_sender) is platform_sender
        nothing = resolve(session, customer.id, platform_sender)
        assert nothing is not platform_sender and not nothing.configured

        tenant = TenantContext(customer.id, admin.id, MembershipRole.ORGANIZATION_ADMIN)
        MailboxService(session, tenant, cipher).save(
            {
                "from_name": "Customer Sales",
                "from_email": "sales@customer.test",
                "smtp_host": "smtp.customer.test",
                "smtp_port": 465,
                "smtp_security": "SSL",
                "smtp_password": "mail-secret",
                "imap_host": "imap.customer.test",
            }
        )
        stored = session.scalar(select(OrganizationMailbox))
        assert "mail-secret" not in stored.smtp_password
        assert stored.imap_password == stored.smtp_password  # same login by default
        own = resolve(session, customer.id, platform_sender)
        assert own.configured and own.host == "smtp.customer.test" and own.use_ssl
        assert own.from_email == "sales@customer.test"
        reader = TenantContext(customer.id, admin.id, MembershipRole.READ_ONLY)
        from marketingiq.application.errors import AuthorizationError

        with pytest.raises(AuthorizationError):
            MailboxService(session, reader, cipher).save({"from_email": "x@y.test"})


# Plans -------------------------------------------------------------------------------------------


def test_plan_allowances(platform):
    with Session(platform["engine"]) as session:
        home = session.get(Organization, platform["home_id"])
        assert home.plan == "UNLIMITED" and within_allowance(session, home.id, AI)
        home.plan = "TRIAL"
        home.ai_limit = 0
        session.flush()
        assert not within_allowance(session, home.id, AI)
        with pytest.raises(PlanLimitReached, match="PLAN_LIMIT_AI"):
            ensure_allowance(session, home.id, AI)


def test_public_domain_check(platform, monkeypatch):
    from marketingiq.infrastructure import domain_health

    records = {
        ("acme.test", "MX"): ["1 smtp.google.com."],
        ("acme.test", "TXT"): ["v=spf1 include:_spf.google.com ~all"],
    }
    monkeypatch.setattr(
        domain_health, "doh_lookup", lambda: lambda name, rtype: records.get((name, rtype), [])
    )
    client = platform["client"]
    page = client.get("/email-check")
    assert page.status_code == 200 and "/static/email-check.js" in page.text
    assert "{{" not in page.text
    assert "innerHTML" not in client.get("/static/email-check.js").text
    assert "/email-check" in client.get("/").text

    url = "/api/v1/public/domain-check"
    result = client.post(url, json={"domain": "https://www.Acme.test/contact"}).json()
    assert result["domain"] == "acme.test"
    assert result["provider"] == "Google Workspace"  # guessed from MX, no SMTP host given
    checks = {c["key"]: c["status"] for c in result["checks"]}
    assert checks["spf"] == "pass" and checks["dmarc"] == "fail"
    assert client.post(url, json={"domain": "sales@acme.test"}).json()["domain"] == "acme.test"

    for bad in ("localhost", "10.0.0.1", "not a domain", "a..b.test"):
        assert client.post(url, json={"domain": bad}).status_code == 400

    codes = [client.post(url, json={"domain": "acme.test"}).status_code for _ in range(10)]
    assert 429 in codes  # 10 checks per domain an hour
