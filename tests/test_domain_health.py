"""Sending-domain health: MX, SPF, DKIM and DMARC checks, with fixes."""

from __future__ import annotations

import httpx

from marketingiq.infrastructure.domain_health import check_domain, doh_lookup


def fake(records):
    def lookup(name, rtype):
        return records.get((name, rtype), [])

    return lookup


def statuses(result):
    return {c["key"]: c["status"] for c in result["checks"]}


def test_healthy_google_domain_scores_full():
    lookup = fake({
        ("acme.test", "MX"): ["1 smtp.google.com."],
        ("acme.test", "TXT"): ["v=spf1 include:_spf.google.com ~all", "google-site-verification=x"],
        ("google._domainkey.acme.test", "TXT"): ["v=DKIM1; k=rsa; p=MIIBIjANBg"],
        ("_dmarc.acme.test", "TXT"): ["v=DMARC1; p=quarantine; rua=mailto:d@acme.test"],
    })
    result = check_domain("sales@acme.test", "smtp.gmail.com", None, lookup)
    assert result["provider"] == "Google Workspace"
    assert statuses(result) == {"mx": "pass", "spf": "pass", "dkim": "pass", "dmarc": "pass"}
    assert result["score"] == 100


def test_missing_records_come_with_fixes():
    lookup = fake({("acme.test", "MX"): ["10 mail.acme.test."]})
    result = check_domain("sales@acme.test", "smtp.office365.com", None, lookup)
    checks = {c["key"]: c for c in result["checks"]}
    assert checks["spf"]["status"] == "fail"
    assert "include:spf.protection.outlook.com" in checks["spf"]["fix"]
    assert checks["dmarc"]["status"] == "fail" and "_dmarc.acme.test" in checks["dmarc"]["fix"]
    # No key under known selectors and none given: unknown, not counted in the score.
    assert checks["dkim"]["status"] == "unknown"
    assert result["score"] == 14  # only MX (10 of 70)


def test_weak_records_are_warnings_and_custom_selector_is_used():
    lookup = fake({
        ("acme.test", "MX"): ["10 mx.acme.test."],
        ("acme.test", "TXT"): ["v=spf1 a mx ?all"],
        ("custom1._domainkey.acme.test", "TXT"): ["v=DKIM1; p=ABC"],
        ("_dmarc.acme.test", "TXT"): ["v=DMARC1; p=none"],
    })
    result = check_domain("a@acme.test", "mail.acme.test", "custom1", lookup)
    assert statuses(result) == {"mx": "pass", "spf": "warn", "dkim": "pass", "dmarc": "warn"}
    assert result["score"] == 70

    plus_all = fake({("acme.test", "TXT"): ["v=spf1 +all"], ("acme.test", "MX"): ["1 x."]})
    assert statuses(check_domain("a@acme.test", None, None, plus_all))["spf"] == "fail"
    two = fake({("acme.test", "TXT"): ["v=spf1 mx ~all", "v=spf1 a ~all"]})
    assert statuses(check_domain("a@acme.test", None, None, two))["spf"] == "fail"
    missing_selector = check_domain("a@acme.test", None, "nope", fake({}))
    assert statuses(missing_selector)["dkim"] == "fail"


def test_personal_addresses_get_one_note():
    result = check_domain("someone@gmail.com", "smtp.gmail.com", None, fake({}))
    assert result["score"] is None and result["checks"][0]["key"] == "domain"


def test_dns_over_https_joins_txt_parts_and_skips_cnames():
    def handler(request):
        assert request.url.params["type"] == "TXT"
        return httpx.Response(200, json={"Status": 0, "Answer": [
            {"type": 5, "data": "x.domainkey.provider.test."},
            {"type": 16, "data": '"v=DKIM1; p=AAA" "BBB"'},
        ]})

    lookup = doh_lookup(httpx.Client(transport=httpx.MockTransport(handler)))
    assert lookup("s1._domainkey.acme.test", "TXT") == ["v=DKIM1; p=AAABBB"]

    nx = doh_lookup(httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"Status": 3}))))
    assert nx("missing.acme.test", "TXT") == []

    down = doh_lookup(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    result = check_domain("a@acme.test", None, None, down)
    assert set(statuses(result).values()) == {"unknown"} and result["score"] is None
