"""Sending-domain health: the DNS records inbox providers check before trusting an email.

Looks up MX, SPF, DKIM and DMARC for the domain of a sending address and returns each check
with a plain status (pass, warn, fail, unknown), what was found, and the record to add when
something is missing. Gmail and Yahoo require SPF or DKIM plus DMARC from bulk senders, and
missing records are the most common reason outreach lands in spam.

Lookups use DNS over HTTPS (Cloudflare, then Google), so no DNS library is needed on the host.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import httpx

DOH_SERVERS = ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve")
TYPE_CODES = {"MX": 15, "TXT": 16}
FREE_MAIL = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
    "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "zoho.com",
}
COMMON_SELECTORS = (
    "google", "selector1", "selector2", "default", "zmail", "zoho", "k1", "s1", "s2",
    "dkim", "mail", "smtp", "mxvault", "everlytickey1", "titan1",
)
SPF_LOOKUP_TERMS = re.compile(r"(?:^|\s)[+~?-]?(include:|a\b|a:|mx\b|mx:|ptr|exists:|redirect=)")
WEIGHTS = {"mx": 10, "spf": 30, "dkim": 30, "dmarc": 30}


class DNSLookupError(Exception):
    pass


Lookup = Callable[[str, str], list[str]]


def doh_lookup(client: httpx.Client | None = None) -> Lookup:
    """A ``lookup(name, type)`` that returns record strings (TXT parts joined)."""

    def lookup(name: str, rtype: str) -> list[str]:
        last_error: Exception | None = None
        for server in DOH_SERVERS:
            try:
                params = {"name": name, "type": rtype}
                headers = {"accept": "application/dns-json"}
                if client is not None:
                    response = client.get(server, params=params, headers=headers, timeout=10)
                else:
                    response = httpx.get(server, params=params, headers=headers, timeout=10)
                response.raise_for_status()
                data = response.json()
            except (httpx.HTTPError, ValueError) as error:
                last_error = error
                continue
            status = data.get("Status")
            if status == 3:  # NXDOMAIN: the name does not exist
                return []
            if status not in (0, None):
                last_error = DNSLookupError(f"DNS status {status}")
                continue
            code = TYPE_CODES.get(rtype)
            out = []
            for answer in data.get("Answer") or []:
                if code is not None and answer.get("type") != code:
                    continue  # skip CNAME hops
                value = str(answer.get("data") or "")
                if rtype == "TXT":
                    value = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', value)) or value
                out.append(value.strip())
            return out
        raise DNSLookupError(str(last_error) if last_error else "DNS lookup failed")

    return lookup


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    status: str  # pass | warn | fail | unknown
    detail: str
    fix: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "status": self.status,
            "detail": self.detail,
            "fix": self.fix,
        }


def provider_for(smtp_host: str | None) -> tuple[str | None, str | None, tuple[str, ...]]:
    """(provider name, SPF include, DKIM selectors) guessed from the SMTP host."""
    host = (smtp_host or "").lower()
    if "google" in host or "gmail" in host:
        return "Google Workspace", "_spf.google.com", ("google",)
    if "office365" in host or "outlook" in host or "microsoft" in host:
        return "Microsoft 365", "spf.protection.outlook.com", ("selector1", "selector2")
    if "zoho" in host:
        return "Zoho Mail", "zoho.com", ("zmail", "zoho")
    if "titan" in host:
        return "Titan", "spf.titan.email", ("titan1",)
    return None, None, ()


def mx_provider_hint(mx_hosts: str) -> str:
    """Map MX hosts to the SMTP host names ``provider_for`` understands."""
    hosts = mx_hosts.lower()
    if "google.com" in hosts or "googlemail.com" in hosts:
        return "smtp.gmail.com"
    if "outlook.com" in hosts or "microsoft" in hosts:
        return "smtp.office365.com"
    if "zoho" in hosts:
        return "smtp.zoho.com"
    if "titan.email" in hosts:
        return "smtp.titan.email"
    return ""


def normalize_domain(value: str) -> str | None:
    """A bare domain from what a visitor typed (an address, a URL or a domain)."""
    text = (value or "").strip().lower()
    if "@" in text:
        text = text.rsplit("@", 1)[-1]
    text = re.sub(r"^[a-z]+://", "", text).split("/", 1)[0].split(":", 1)[0]
    text = text.removeprefix("www.").strip(".")
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(text) > 253 or not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", text):
        return None
    return text


def check_domain(
    from_email: str,
    smtp_host: str | None = None,
    dkim_selector: str | None = None,
    lookup: Lookup | None = None,
) -> dict[str, Any]:
    resolve = lookup or doh_lookup()
    domain = from_email.rsplit("@", 1)[-1].strip().lower()
    if domain in FREE_MAIL:
        check = Check(
            "domain",
            "Sending domain",
            "warn",
            f"{domain} is a personal email service. Its records can't be set by you, and "
            "providers limit cold outreach from personal addresses.",
            "Send from an address on your company's own domain.",
        )
        return {"domain": domain, "score": None, "checks": [check.as_dict()]}
    provider, spf_include, selectors = provider_for(smtp_host)
    if provider is None:
        # No SMTP host known (the public checker): guess the provider from the MX records.
        try:
            hosts = " ".join(resolve(domain, "MX"))
        except DNSLookupError:
            hosts = ""
        provider, spf_include, selectors = provider_for(mx_provider_hint(hosts))
    checks: list[Check] = []
    for fn in (_mx, _spf, _dkim, _dmarc):
        try:
            checks.append(fn(domain, resolve, provider, spf_include, selectors, dkim_selector))
        except DNSLookupError:
            name = fn.__name__.strip("_")
            checks.append(
                Check(name, name.upper(), "unknown", "The DNS lookup didn't answer; try again.")
            )
    return {
        "domain": domain,
        "provider": provider,
        "score": score(checks),
        "checks": [c.as_dict() for c in checks],
    }


def score(checks: Iterable[Check]) -> int | None:
    got = total = 0.0
    for check in checks:
        weight = WEIGHTS.get(check.key)
        if not weight or check.status == "unknown":
            continue
        total += weight
        got += weight if check.status == "pass" else weight / 2 if check.status == "warn" else 0
    return round(100 * got / total) if total else None


def _mx(domain, resolve, provider, spf_include, selectors, chosen) -> Check:
    records = resolve(domain, "MX")
    if not records:
        return Check(
            "mx", "Mail servers (MX)", "fail",
            "No MX record: replies to this domain can't be delivered, and many spam filters "
            "reject mail from domains that can't receive mail.",
            "Add the MX records your email provider gives you.",
        )
    hosts = sorted({r.split()[-1].rstrip(".") for r in records})
    return Check("mx", "Mail servers (MX)", "pass", "Receives mail at " + ", ".join(hosts[:3]))


def _spf(domain, resolve, provider, spf_include, selectors, chosen) -> Check:
    records = [r for r in resolve(domain, "TXT") if r.lower().startswith("v=spf1")]
    suggestion = f"v=spf1 include:{spf_include} ~all" if spf_include else "v=spf1 a mx ~all"
    label = "SPF (who may send)"
    if not records:
        return Check(
            "spf", label, "fail", "No SPF record, so receivers can't tell your mail is allowed.",
            f'Add a TXT record on {domain}: "{suggestion}"',
        )
    if len(records) > 1:
        return Check(
            "spf", label, "fail", "More than one SPF record; receivers treat that as an error.",
            "Merge them into one TXT record that starts with v=spf1.",
        )
    record = records[0]
    lowered = record.lower()
    if "+all" in lowered or lowered.rstrip().endswith(" all"):
        return Check(
            "spf", label, "fail", "The record ends in +all, which lets anyone send as you.",
            "End the record with ~all or -all.",
        )
    lookups = len(SPF_LOOKUP_TERMS.findall(lowered))
    if lookups > 10:
        return Check(
            "spf", label, "fail",
            f"The record needs about {lookups} DNS lookups; the limit is 10, after which SPF "
            "fails.",
            "Remove services you no longer send from.",
        )
    if spf_include and f"include:{spf_include}" not in lowered:
        return Check(
            "spf", label, "warn",
            f"The record doesn't include {provider}, which sends this mailbox's email.",
            f"Add include:{spf_include} before the ~all.",
        )
    if "?all" in lowered or "all" not in lowered:
        return Check(
            "spf", label, "warn", "The record is neutral about other senders.",
            "End it with ~all (or -all once you are sure every sender is listed).",
        )
    return Check("spf", label, "pass", record[:200])


def _dkim(domain, resolve, provider, spf_include, selectors, chosen) -> Check:
    label = "DKIM (signature)"
    order = [s for s in ((chosen or "").strip().lower(), *selectors, *COMMON_SELECTORS) if s]
    tried: list[str] = []
    for selector in dict.fromkeys(order):
        tried.append(selector)
        records = resolve(f"{selector}._domainkey.{domain}", "TXT")
        if any("p=" in r.replace(" ", "") for r in records):
            key = next(r for r in records if "p=" in r.replace(" ", ""))
            if re.search(r"p=\s*(;|$)", key):
                return Check(
                    "dkim", label, "fail", f"The key for selector '{selector}' is empty (revoked).",
                    "Turn DKIM signing on again with your email provider and publish the new key.",
                )
            return Check("dkim", label, "pass", f"Signed with selector '{selector}'.")
    if chosen:
        return Check(
            "dkim", label, "fail", f"No DKIM key found for selector '{chosen}'.",
            "Turn on DKIM in your email provider's admin console and publish the TXT record "
            "it gives you.",
        )
    return Check(
        "dkim", label, "unknown",
        "No key found under the usual selector names. It may use a custom one.",
        "Turn on DKIM with your email provider, then enter its selector name here to check it.",
    )


def _dmarc(domain, resolve, provider, spf_include, selectors, chosen) -> Check:
    label = "DMARC (policy)"
    records = [r for r in resolve(f"_dmarc.{domain}", "TXT") if r.upper().startswith("V=DMARC1")]
    suggestion = f"v=DMARC1; p=none; rua=mailto:dmarc@{domain}"
    if not records:
        return Check(
            "dmarc", label, "fail",
            "No DMARC record. Gmail and Yahoo require one from senders of bulk mail.",
            f'Add a TXT record on _dmarc.{domain}: "{suggestion}"',
        )
    record = records[0]
    policy = re.search(r"\bp\s*=\s*(\w+)", record, re.IGNORECASE)
    value = policy.group(1).lower() if policy else ""
    if value == "none":
        return Check(
            "dmarc", label, "warn",
            "Policy is p=none: fine to start with, but it doesn't protect your domain from "
            "spoofing.",
            "After a few weeks of clean reports, change it to p=quarantine.",
        )
    if value in {"quarantine", "reject"}:
        return Check("dmarc", label, "pass", record[:200])
    return Check(
        "dmarc", label, "fail", "The DMARC record has no valid policy.",
        f'Replace it with "{suggestion}"',
    )
