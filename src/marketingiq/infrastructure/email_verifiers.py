"""Mailbox checkers that cost less than Hunter: Reoon and ZeroBounce.

Both answer in the same vocabulary as Hunter's verifier (``valid``, ``invalid``, ``accept_all``,
``risky``, ``unknown``) so the rest of MarketingIQ treats every checker the same way. API keys
are read from the environment and never appear in errors.

``mail_host`` looks up a domain's MX records over DNS-over-HTTPS to tell whether the company's
mail runs on Google Workspace or Microsoft 365: those servers hide whether a mailbox exists from
simple checks, so ZeroBounce (which handles them better) is tried first for them.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import httpx

from marketingiq.domain.providers import (
    ContactProviderResult,
    ProviderAuthenticationError,
    ProviderCapability,
    ProviderContact,
    ProviderError,
    ProviderMalformedResponse,
    ProviderNotConfigured,
    ProviderRateLimited,
)

# Reoon "power" statuses -> common vocabulary.
REOON_STATUS = {
    "safe": "valid",
    "valid": "valid",  # quick mode
    "invalid": "invalid",
    "disabled": "invalid",
    "spamtrap": "invalid",  # never send to a trap
    "catch_all": "accept_all",
    "inbox_full": "risky",
    "role_account": "risky",
    "disposable": "risky",
    "unknown": "unknown",
}

# ZeroBounce v2 statuses -> common vocabulary.
ZEROBOUNCE_STATUS = {
    "valid": "valid",
    "invalid": "invalid",
    "spamtrap": "invalid",
    "abuse": "invalid",
    "do_not_mail": "invalid",
    "catch-all": "accept_all",
    "unknown": "unknown",
}


def _get(client: httpx.Client | None, name: str, url: str, params: dict, timeout: float):
    try:
        response = (client or httpx.Client(timeout=timeout)).get(
            url, params=params, timeout=timeout
        )
    except httpx.TimeoutException as error:
        raise ProviderError(f"{name} did not answer within {int(timeout)} seconds") from error
    except httpx.HTTPError as error:
        raise ProviderError(f"{name} request failed ({type(error).__name__})") from error
    if response.status_code == 429:
        raise ProviderRateLimited(f"{name} rate limit reached")
    if response.status_code in {401, 403}:
        raise ProviderAuthenticationError(f"{name} rejected the API key")
    if response.status_code >= 400:
        raise ProviderError(f"{name} request failed with HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as error:
        raise ProviderMalformedResponse(f"{name} returned an invalid response") from error
    if not isinstance(payload, dict):
        raise ProviderMalformedResponse(f"{name} returned a malformed response")
    return payload, response


def _score(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and 0 <= value <= 100:
        return int(value)
    return None


class ReoonVerifier:
    """Reoon Email Verifier, single-address "power" mode (checks the mailbox itself)."""

    key = "REOON"
    label = "Reoon"
    capabilities = frozenset({ProviderCapability.VERIFY_EMAIL})
    costs_credits = True
    url = "https://emailverifier.reoon.com/api/v1/verify"

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("REOON_API_KEY")
        self.client = client

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def verify_email(self, email: str) -> ContactProviderResult:
        if not self.configured:
            raise ProviderNotConfigured("Reoon is not configured")
        # Power mode can take from a few seconds to about a minute on slow mail servers.
        payload, _response = _get(
            self.client,
            "Reoon",
            self.url,
            {"email": email, "key": self._api_key, "mode": "power"},
            timeout=65,
        )
        raw = str(payload.get("status") or "").strip().lower()
        if raw == "error":
            reason = str(payload.get("reason") or "unknown error")[:200]
            raise ProviderError(f"Reoon could not check the address: {reason}")
        status = REOON_STATUS.get(raw, "unknown")
        if status == "valid" and payload.get("is_catch_all") is True:
            status = "accept_all"
        contact = ProviderContact(
            email=email, confidence=_score(payload.get("overall_score")), reference=status
        )
        return ContactProviderResult(self.key, (contact,), None, 1 if raw != "unknown" else 0)


class ZeroBounceVerifier:
    """ZeroBounce v2 validation. Unknown results are not charged by ZeroBounce."""

    key = "ZEROBOUNCE"
    label = "ZeroBounce"
    capabilities = frozenset({ProviderCapability.VERIFY_EMAIL})
    costs_credits = True
    url = "https://api.zerobounce.net/v2/validate"

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("ZEROBOUNCE_API_KEY")
        self.client = client

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def verify_email(self, email: str) -> ContactProviderResult:
        if not self.configured:
            raise ProviderNotConfigured("ZeroBounce is not configured")
        payload, _response = _get(
            self.client,
            "ZeroBounce",
            self.url,
            {"api_key": self._api_key, "email": email, "ip_address": "", "timeout": 30},
            timeout=40,
        )
        if payload.get("error") and not payload.get("status"):
            raise ProviderError(f"ZeroBounce could not check the address: {payload['error']}"[:220])
        raw = str(payload.get("status") or "").strip().lower()
        status = ZEROBOUNCE_STATUS.get(raw, "unknown")
        sub_status = str(payload.get("sub_status") or "").strip().lower()
        if status == "valid" and sub_status in {"role_based", "disposable", "toxic"}:
            status = "risky"
        # ZeroBounce has no per-address score; a confirmed mailbox is as good as it gets.
        contact = ProviderContact(
            email=email, confidence=100 if status == "valid" else None, reference=status
        )
        return ContactProviderResult(self.key, (contact,), None, 0 if status == "unknown" else 1)


# --------------------------------------------------------------------------- mail host
GOOGLE = "GOOGLE"
MICROSOFT = "MICROSOFT"
OTHER = "OTHER"

_GOOGLE_HOSTS = ("google.com", "googlemail.com")
_MICROSOFT_HOSTS = ("outlook.com", "protection.outlook.com", "office365.us")


def classify_mx(hosts: list[str]) -> str | None:
    hosts = [h.lower().rstrip(".") for h in hosts if isinstance(h, str) and h.strip()]
    if not hosts:
        return None
    if any(h == g or h.endswith("." + g) for h in hosts for g in _GOOGLE_HOSTS):
        return GOOGLE
    if any(h == m or h.endswith("." + m) for h in hosts for m in _MICROSOFT_HOSTS):
        return MICROSOFT
    return OTHER


def dns_over_https_mx(domain: str, client: httpx.Client | None = None) -> list[str]:
    """MX host names for a domain via Google's public DNS-over-HTTPS API ([] on any failure)."""
    try:
        response = (client or httpx.Client(timeout=5)).get(
            "https://dns.google/resolve", params={"name": domain, "type": "MX"}, timeout=5
        )
        answers = response.json().get("Answer") or []
    except (httpx.HTTPError, ValueError, AttributeError):
        return []
    hosts = []
    for answer in answers:
        data = str(answer.get("data") or "") if isinstance(answer, dict) else ""
        parts = data.split()
        if len(parts) == 2:  # "10 aspmx.l.google.com."
            hosts.append(parts[1])
    return hosts


class MailHostLookup:
    """Caches which mail service a domain uses (per process)."""

    def __init__(self, resolver: Callable[[str], list[str]] | None = None) -> None:
        self.resolver = resolver or dns_over_https_mx
        self._cache: dict[str, str | None] = {}

    def __call__(self, domain: str) -> str | None:
        domain = (domain or "").strip().lower()
        if not domain:
            return None
        if domain not in self._cache:
            self._cache[domain] = classify_mx(self.resolver(domain))
        return self._cache[domain]
