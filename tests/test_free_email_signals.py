"""Free email signals: addresses published on the company's site, Gravatar, no-credit runs."""

from __future__ import annotations

import hashlib

import httpx
from sqlalchemy import select
from test_contacts import NOW, seed_case
from test_decision_makers import HOME, FakeHunter, FakePublic, by_name, setup_personas

from marketingiq.application.decision_makers import DecisionMakerService
from marketingiq.application.research import ProviderRegistry
from marketingiq.domain.decision_makers import ContactEvidence, EmailOrigin
from marketingiq.domain.models import ContactEmail
from marketingiq.infrastructure.free_signals import GravatarLookup, default_email_signals
from marketingiq.infrastructure.leadership_pages import LeadershipPageScanner, harvest_emails

TEAM_WITH_EMAILS = """<html><body><h1>Our leadership</h1>
<div class="member"><h3>Sara Ahmed</h3><p>Chief Information Officer</p>
<a href="mailto:Sara.Ahmed@{domain}">Email Sara</a></div>
<div class="member"><h3>Omar Khalid</h3><p>Chief Executive Officer</p></div>
<div class="member"><h3>Lina Haddad</h3><p>HR Director</p></div>
</body></html>"""
CONTACT = """<html><body><p>Write to info [at] {domain} or o.khalid@{domain}.
Partners: someone@other.test</p></body></html>"""


def test_harvest_reads_mailto_text_and_simple_obfuscation_for_the_company_domain_only():
    html = (
        '<a href="mailto:K.Alsakran@Maharah.com?subject=Hi">Khaled</a> '
        "info [at] maharah [dot] com, sales@www.maharah.com, ceo@other.com"
    )
    assert harvest_emails(html, "maharah.com") == {
        "k.alsakran@maharah.com",
        "info@maharah.com",
        "sales@maharah.com",
    }


class FakeGravatar:
    def __init__(self, known=()):
        self.known = set(known)
        self.asked = []

    def gravatar_exists(self, email):
        self.asked.append(email)
        return email in self.known


def make(session, case, public, *providers, signals=None):
    return DecisionMakerService(
        session,
        case["tenant"],
        ProviderRegistry([public, *providers]),
        ai_client=None,
        page_scanner=LeadershipPageScanner(public, max_pages=6),
        email_signals=signals,
        now=NOW,
    )


def site(domain):
    return FakePublic(
        pages={
            "/": HOME,
            "/about-us/leadership": TEAM_WITH_EMAILS.format(domain=domain),
            "/contact": CONTACT.format(domain=domain),
        }
    )


def test_published_addresses_are_matched_to_people_without_spending_credits(session):
    case = seed_case(session)
    setup_personas(session, case)
    domain = make(session, case, FakePublic()).contacts._domain(case["relationship"].company_id)
    public = site(domain)
    summary = make(session, case, public).discover(case["relationship"].id)

    assert f"https://{domain}/contact" in public.fetched  # the contact page is read too
    sara = by_name(summary, "Sara Ahmed")
    omar = by_name(summary, "Omar Khalid")
    assert sara["email"] == f"sara.ahmed@{domain}" and sara["email_state"] == "PUBLISHED"
    assert omar["email"] == f"o.khalid@{domain}"  # from the contact page
    assert by_name(summary, "Lina Haddad")["email"] is None  # nothing published, no pattern yet
    free = summary["run"]["operations"]["free_email_signals"]
    assert free["published_on_website"] == 3 and free["published_matched_to_people"] == 2
    channel = session.scalar(select(ContactEmail).where(ContactEmail.email == f"o.khalid@{domain}"))
    assert channel.origin == EmailOrigin.PUBLISHED
    evidence = session.scalar(
        select(ContactEvidence).where(ContactEvidence.snippet.like("o.khalid@%published%"))
    )
    assert evidence.source_url == f"https://{domain}/contact"


def test_gravatar_hit_becomes_a_candidate_that_still_needs_verification(session):
    case = seed_case(session)
    setup_personas(session, case)
    domain = make(session, case, FakePublic()).contacts._domain(case["relationship"].company_id)
    gravatar = FakeGravatar(known={f"lina@{domain}"})
    summary = make(session, case, FakePublic(), signals=gravatar).discover(
        case["relationship"].id
    )

    lina = by_name(summary, "Lina Haddad")
    assert lina["email"] == f"lina@{domain}"
    assert lina["email_state"] == "PATTERN_PREDICTED"
    assert lina["contact_status"] == "EMAIL_UNVERIFIED"  # never sendable on Gravatar alone
    asked_for_lina = [a for a in gravatar.asked if a.startswith(("lina", "l.haddad"))]
    assert asked_for_lina == [
        f"lina.haddad@{domain}",
        f"l.haddad@{domain}",
        f"lina@{domain}",
    ]
    free = summary["run"]["operations"]["free_email_signals"]
    assert free["gravatar_hits"] == 1 and free["gravatar_lookups"] <= 30


def test_free_finds_are_then_checked_when_credits_are_allowed(session):
    case = seed_case(session)
    setup_personas(session, case)
    domain = make(session, case, FakePublic()).contacts._domain(case["relationship"].company_id)
    hunter = FakeHunter(found=None, verification="valid")
    summary = make(session, case, site(domain), hunter).discover(
        case["relationship"].id, allow_provider_credits=True
    )
    sara = by_name(summary, "Sara Ahmed")
    assert sara["email_state"] == "VERIFIED" and sara["contact_status"] == "READY_FOR_DRAFT"
    # Sara and Omar had published addresses: no finder credit was spent on them.
    assert hunter.calls["find"] == 1  # Lina only


def test_gravatar_lookup_is_hashed_and_handles_failures():
    seen = []
    digest = hashlib.sha256(b"sara@x.test").hexdigest()

    def answer(request):
        seen.append(request.url)
        return httpx.Response(200 if digest in str(request.url) else 404, request=request)

    lookup = GravatarLookup(client=httpx.Client(transport=httpx.MockTransport(answer)))
    assert lookup.gravatar_exists(" Sara@X.test ") is True
    assert lookup.gravatar_exists("nobody@x.test") is False
    assert "sara" not in str(seen[0]) and seen[0].params["d"] == "404"

    def broken(request):
        raise httpx.ConnectError("down", request=request)

    down = GravatarLookup(client=httpx.Client(transport=httpx.MockTransport(broken)))
    assert down.gravatar_exists("a@x.test") is None


def test_gravatar_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("GRAVATAR_LOOKUP", "false")
    assert default_email_signals() is None
    monkeypatch.setenv("GRAVATAR_LOOKUP", "true")
    assert isinstance(default_email_signals(), GravatarLookup)
