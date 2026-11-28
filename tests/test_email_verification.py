"""Cheaper mailbox checkers (Reoon, ZeroBounce), email-pattern prediction and the checker order.

Every external service is a local fake or an httpx MockTransport.
"""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from test_contacts import NOW, seed_case
from test_decision_makers import (
    FakeHunter,
    FakePublic,
    by_name,
    hunter_contact,
    setup_personas,
)

from marketingiq.application.decision_makers import DecisionMakerService
from marketingiq.application.email_patterns import Sample, infer_pattern, render
from marketingiq.application.email_policy import is_sendable
from marketingiq.application.research import ProviderRegistry
from marketingiq.domain.decision_makers import EmailOrigin
from marketingiq.domain.models import ContactEmail, EmailVerificationStatus, ProviderUsage
from marketingiq.domain.providers import (
    ContactProviderResult,
    ProviderCapability,
    ProviderContact,
    ProviderError,
)
from marketingiq.infrastructure.email_verifiers import (
    MailHostLookup,
    ReoonVerifier,
    ZeroBounceVerifier,
    classify_mx,
)
from marketingiq.infrastructure.leadership_pages import LeadershipPageScanner


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


# 1. Reoon -----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("payload", "status", "score"),
    [
        ({"status": "safe", "overall_score": 97}, "valid", 97),
        ({"status": "catch_all", "overall_score": 85, "is_catch_all": True}, "accept_all", 85),
        ({"status": "safe", "overall_score": 90, "is_catch_all": True}, "accept_all", 90),
        ({"status": "invalid", "overall_score": 0}, "invalid", 0),
        ({"status": "spamtrap"}, "invalid", None),
        ({"status": "role_account", "overall_score": 70}, "risky", 70),
        ({"status": "unknown"}, "unknown", None),
        ({"status": "something_new"}, "unknown", None),
    ],
)
def test_reoon_answers_map_to_common_statuses(payload, status, score):
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"email": "a@x.test", **payload}, request=request)

    result = ReoonVerifier(api_key="reoon-secret", client=client(handler)).verify_email("a@x.test")
    contact = result.contacts[0]
    assert (contact.reference, contact.confidence) == (status, score)
    assert seen["mode"] == "power" and seen["email"] == "a@x.test"
    assert result.provider_key == "REOON"


def test_reoon_errors_are_readable_and_never_show_the_key():
    error = {"status": "error", "reason": "No credits"}
    bad = ReoonVerifier(
        api_key="reoon-secret",
        client=client(lambda r: httpx.Response(200, json=error, request=r)),
    )
    with pytest.raises(ProviderError, match="No credits") as caught:
        bad.verify_email("a@x.test")
    assert "reoon-secret" not in str(caught.value)

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError, match="did not answer"):
        ReoonVerifier(api_key="k", client=client(slow)).verify_email("a@x.test")
    assert ReoonVerifier(api_key="").configured is False


# 2. ZeroBounce ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("payload", "status", "score", "charged"),
    [
        ({"status": "valid", "sub_status": ""}, "valid", 100, 1),
        ({"status": "catch-all", "sub_status": ""}, "accept_all", None, 1),
        ({"status": "valid", "sub_status": "role_based"}, "risky", None, 1),
        ({"status": "do_not_mail", "sub_status": "toxic"}, "invalid", None, 1),
        ({"status": "unknown", "sub_status": "greylisted"}, "unknown", None, 0),
    ],
)
def test_zerobounce_answers_map_to_common_statuses(payload, status, score, charged):
    result = ZeroBounceVerifier(
        api_key="zb", client=client(lambda r: httpx.Response(200, json=payload, request=r))
    ).verify_email("a@x.test")
    contact = result.contacts[0]
    assert (contact.reference, contact.confidence, result.credits_used) == (status, score, charged)


def test_zerobounce_bad_key_is_an_authentication_error():
    from marketingiq.domain.providers import ProviderAuthenticationError

    with pytest.raises(ProviderAuthenticationError):
        ZeroBounceVerifier(
            api_key="zb", client=client(lambda r: httpx.Response(401, request=r))
        ).verify_email("a@x.test")


# 3. Mail host -------------------------------------------------------------------------------
def test_mail_host_classification_and_cache():
    assert classify_mx(["aspmx.l.google.com.", "alt1.aspmx.l.google.com."]) == "GOOGLE"
    assert classify_mx(["maharah-com.mail.protection.outlook.com."]) == "MICROSOFT"
    assert classify_mx(["mx.barmageyat.net."]) == "OTHER"
    assert classify_mx([]) is None
    calls = []

    def resolver(domain):
        calls.append(domain)
        return ["aspmx.l.google.com."]

    lookup = MailHostLookup(resolver)
    assert lookup("Example.test") == "GOOGLE" and lookup("example.test") == "GOOGLE"
    assert calls == ["example.test"]


# 4. Email patterns --------------------------------------------------------------------------
def test_pattern_learned_from_known_addresses():
    samples = [
        Sample("Khaled", "Alsakran", "k.alsakran@maharah.com", "ACCEPT_ALL"),
        Sample("Mohamed", "Green", "m.green@maharah.com", "ACCEPT_ALL"),
        Sample("Wathiq", "Yassin", "w.yassin@maharah.com", "UNKNOWN"),
        Sample("Hashim", "Alhamed", "info@maharah.com", "UNKNOWN"),  # role box: no vote
    ]
    guess = infer_pattern(samples, "maharah.com")
    assert guess.pattern == "{f}.{last}" and guess.people == 3
    assert guess.predict("Majed", "Al Ghamdi") == "m.alghamdi@maharah.com"
    assert guess.predict("عبد العزيز", "الكثيري") is None  # no Latin name, no guess


def test_pattern_needs_clear_evidence_and_ignores_invalid_or_other_domains():
    one = [Sample("Omar", "Khalid", "omar@x.test", "VALID")]
    assert infer_pattern(one, "x.test") is None  # a single person is not a pattern
    mixed = [
        Sample("Yosra", "Labidi", "yosra@mueen.com.sa"),
        Sample("Ali", "Saleh", "alis@mueen.com.sa"),
        Sample("Arlene", "Andino", "arleneandino@mueen.com.sa"),
        Sample("Turki", "Anazi", "turki@mueen.com.sa"),
        Sample("Ahmad", "Sinjab", "ahmad@mueen.com.sa", "INVALID"),
        Sample("Ahmed", "Othaim", "ahmedo@mueen.com.sa", "INVALID"),
        Sample("Sara", "Ali", "s.ali@other.test", "VALID"),
    ]
    assert infer_pattern(mixed, "mueen.com.sa") is None  # no pattern explains most of them
    verified = [
        Sample("Riyadh", "Alromizan", "riyadh@mawarid.com.sa", "VALID"),
        Sample("Fahad", "Alobisi", "fahad@mawarid.com.sa", "VALID"),
    ]
    assert infer_pattern(verified, "mawarid.com.sa").pattern == "{first}"
    assert render("{f}{l}", "Sara", "Ali") == "sa"


def test_predicted_addresses_need_a_confirmed_mailbox():
    predicted = EmailOrigin.PATTERN_PREDICTED.value
    assert is_sendable(EmailVerificationStatus.VALID, 100, predicted)
    assert not is_sendable(EmailVerificationStatus.ACCEPT_ALL, 95, predicted)
    assert is_sendable(EmailVerificationStatus.ACCEPT_ALL, 95, "PROVIDER_FOUND")


# 5. Discovery with the checker chain --------------------------------------------------------
class FakeChecker:
    capabilities = frozenset({ProviderCapability.VERIFY_EMAIL})
    costs_credits = True
    configured = True

    def __init__(self, key, answer, score=None):
        self.key = key
        self.answer = answer
        self.score = score
        self.checked = []

    def verify_email(self, email):
        self.checked.append(email)
        status = self.answer(email) if callable(self.answer) else self.answer
        score = self.score(email) if callable(self.score) else self.score
        return ContactProviderResult(
            self.key, (ProviderContact(reference=status, email=email, confidence=score),), None, 1
        )


def service_with(session, case, *providers, mail_host=None):
    public = FakePublic()
    return DecisionMakerService(
        session,
        case["tenant"],
        ProviderRegistry([public, *providers]),
        ai_client=None,
        page_scanner=LeadershipPageScanner(public, max_pages=4),
        mail_host=mail_host,
        now=NOW,
    )


def domain_of(service, case):
    return service.contacts._domain(case["relationship"].company_id)


def test_discovery_predicts_from_the_pattern_and_checks_with_the_cheap_checker(session):
    case = seed_case(session)
    setup_personas(session, case)
    probe = service_with(session, case)
    domain = domain_of(probe, case)
    known = [
        hunter_contact("Mona", "Saleh", "Accountant", f"m.saleh@{domain}"),
        hunter_contact("Tarek", "Nabil", "Engineer", f"t.nabil@{domain}"),
        hunter_contact("Huda", "Fares", "Analyst", f"h.fares@{domain}"),
    ]
    hunter = FakeHunter(contacts=known, found=None, verification="valid")
    reoon = FakeChecker(
        "REOON", lambda email: "invalid" if email.startswith("s.") else "valid", score=98
    )
    service = service_with(session, case, hunter, reoon)

    summary = service.discover(case["relationship"].id, allow_provider_credits=True)

    omar = by_name(summary, "Omar Khalid")
    assert omar["email"] == f"o.khalid@{domain}"
    assert omar["email_state"] == "VERIFIED" and omar["contact_status"] == "READY_FOR_DRAFT"
    lina = by_name(summary, "Lina Haddad")
    assert lina["email"] == f"l.haddad@{domain}" and lina["email_state"] == "VERIFIED"
    sara = by_name(summary, "Sara Ahmed")
    assert sara["email_state"] == "INVALID"  # the guess bounced; Hunter had nothing either
    assert hunter.calls["find"] == 1  # only Sara, after her predicted address failed
    assert hunter.calls["verify"] == 0  # Reoon answered every check
    assert sorted(reoon.checked) == sorted(
        [f"o.khalid@{domain}", f"l.haddad@{domain}", f"s.ahmed@{domain}"]
    )
    channel = session.scalar(select(ContactEmail).where(ContactEmail.email == f"o.khalid@{domain}"))
    assert channel.origin == EmailOrigin.PATTERN_PREDICTED
    assert channel.verification_source == "REOON_VERIFIER"
    operations = summary["run"]["operations"]["verification"]
    assert operations["predicted_emails"] == 3 and operations["by_verifier"] == {"REOON": 3}


def test_hunter_is_asked_only_when_the_cheap_checker_cannot_decide(session):
    case = seed_case(session)
    setup_personas(session, case)
    domain = domain_of(service_with(session, case), case)

    def found(person):
        if person["first_name"] == "Omar":
            return ProviderContact(first_name="Omar", last_name="Khalid", email=f"ok@{domain}")
        return None

    hunter = FakeHunter(found=found, verification="accept_all", score=88)
    reoon = FakeChecker("REOON", "unknown")
    summary = service_with(session, case, hunter, reoon).discover(
        case["relationship"].id, allow_provider_credits=True
    )

    omar = by_name(summary, "Omar Khalid")
    assert omar["email_state"] == "ACCEPT_ALL"  # Hunter's score made the found address usable
    assert reoon.checked == [f"ok@{domain}"] and hunter.calls["verify"] == 1
    notes = summary["run"]["operations"]["notes"]
    assert any(note.startswith("EMAIL_VERIFY_FALLBACK: Reoon") for note in notes)
    rows = session.scalars(select(ProviderUsage).where(ProviderUsage.operation == "EMAIL_VERIFY"))
    assert sorted(row.provider_key for row in rows) == ["HUNTER", "REOON"]


def test_a_predicted_address_on_an_accept_all_domain_is_never_sendable(session):
    case = seed_case(session)
    setup_personas(session, case)
    domain = domain_of(service_with(session, case), case)
    known = [
        hunter_contact("Mona", "Saleh", "Accountant", f"m.saleh@{domain}"),
        hunter_contact("Tarek", "Nabil", "Engineer", f"t.nabil@{domain}"),
        hunter_contact("Huda", "Fares", "Analyst", f"h.fares@{domain}"),
    ]
    hunter = FakeHunter(contacts=known, found=None, verification="valid")
    reoon = FakeChecker("REOON", "accept_all", score=95)
    summary = service_with(session, case, hunter, reoon).discover(
        case["relationship"].id, allow_provider_credits=True
    )
    omar = by_name(summary, "Omar Khalid")
    assert omar["email"] == f"o.khalid@{domain}"
    assert omar["contact_status"] == "EMAIL_UNVERIFIED"
    assert hunter.calls["verify"] == 0  # no fallback spent on a guess


def test_zerobounce_goes_first_for_google_and_microsoft_mail(session):
    case = seed_case(session)
    reoon, zero = FakeChecker("REOON", "valid"), FakeChecker("ZEROBOUNCE", "valid")
    hunter = FakeHunter()
    google = service_with(session, case, hunter, reoon, zero, mail_host=lambda d: "GOOGLE")
    assert [p.key for p in google._verifiers("x.test")] == ["ZEROBOUNCE", "REOON", "HUNTER"]
    other = service_with(session, case, hunter, reoon, zero, mail_host=lambda d: "OTHER")
    assert [p.key for p in other._verifiers("x.test")] == ["REOON", "ZEROBOUNCE", "HUNTER"]
    listed = other._provider_status()["email_verifiers"]
    assert [v["key"] for v in listed] == ["REOON", "ZEROBOUNCE", "HUNTER"]


def test_email_checks_are_counted_and_priced_separately_from_hunter_credits(session):
    from test_costs import REPLY_NOW, costs
    from test_follow_ups import ThreadSender, sent_email

    seeded, _draft, _attempt = sent_email(session, ThreadSender())
    when = REPLY_NOW - timedelta(days=1)
    for key, credits in (("REOON", 1), ("REOON", 1), ("ZEROBOUNCE", 0), ("HUNTER", 2)):
        session.add(
            ProviderUsage(
                provider_key=key,
                organization_id=seeded["organization"].id,
                company_id=seeded["company"].id,
                operation="EMAIL_VERIFY",
                requested_at=when,
                success=True,
                credits_used=credits,
            )
        )
    session.flush()
    svc = costs(session, seeded)
    svc.update_settings(currency="USD", email_check_cost=0.01, provider_credit_cost=0.1)
    report = svc.report(30)
    assert report["usage"]["email_checks"] == 2  # "unknown" answers are free
    assert report["usage"]["provider_credits"] == 2
    lines = {line["label"]: line["cost"] for line in report["cost_lines"]}
    assert lines["Email checks (Reoon / ZeroBounce)"] == 0.02
    assert lines["Provider credits (Hunter)"] == 0.2
