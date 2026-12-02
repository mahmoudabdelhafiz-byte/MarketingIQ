"""Company and email data access per organization.

Organizations allowed to use the platform's data access (``uses_platform_data``: the operator's
own, or subscribers the owner has enabled after agreeing terms with the providers) use the
server's Hunter/Reoon/ZeroBounce keys within their plan's monthly credits. Every other
organization adds its own keys, stored encrypted, and pays the provider directly; then no plan
credit limit applies to those lookups.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.application.errors import AuthorizationError, ConflictError, NotFoundError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.accounts import DataProvider, OrganizationDataKey
from marketingiq.domain.models import MembershipRole, Organization

LABELS = {
    DataProvider.HUNTER.value: "Hunter",
    DataProvider.REOON.value: "Reoon",
    DataProvider.ZEROBOUNCE.value: "ZeroBounce",
}


def _cipher() -> TokenCipher | None:
    try:
        return TokenCipher(os.environ.get("AUTH_SECRET", ""))
    except TokenCipherError:
        return None


def organization_keys(
    session: Session, organization_id: str, cipher: TokenCipher | None = None
) -> dict[str, str] | None:
    """None: the organization uses the platform's keys. Otherwise its own keys by provider."""
    organization = session.get(Organization, organization_id)
    if organization is None or organization.uses_platform_data:
        return None
    key = cipher or _cipher()
    result: dict[str, str] = {}
    if key is None:
        return result
    for row in session.scalars(
        select(OrganizationDataKey).where(OrganizationDataKey.organization_id == organization_id)
    ):
        try:
            result[row.provider] = key.decrypt(row.api_key)
        except TokenCipherError:
            continue
    return result


def _build(provider_key: str, api_key: str):
    if provider_key == DataProvider.HUNTER.value:
        from marketingiq.infrastructure.providers import HunterProvider

        return HunterProvider(api_key=api_key)
    if provider_key == DataProvider.REOON.value:
        from marketingiq.infrastructure.email_verifiers import ReoonVerifier

        return ReoonVerifier(api_key=api_key)
    from marketingiq.infrastructure.email_verifiers import ZeroBounceVerifier

    return ZeroBounceVerifier(api_key=api_key)


def make_data_resolver(cipher: TokenCipher | None = None):
    """Resolver for ProviderRegistry: swap the data providers for the organization's own."""

    def resolve(session: Session, organization_id: str, providers: dict[str, Any]):
        keys = organization_keys(session, organization_id, cipher)
        if keys is None:
            return providers
        swapped = dict(providers)
        for provider_key in LABELS:
            if provider_key in swapped:
                # An empty key leaves the provider "not configured": nothing is looked up.
                swapped[provider_key] = _build(provider_key, keys.get(provider_key, ""))
        return swapped

    return resolve


def hunter_discovery_for(session: Session, organization_id: str, platform_provider):
    """The Hunter company search for an organization (its own key when it has to use one)."""
    keys = organization_keys(session, organization_id)
    if keys is None:
        return platform_provider
    from marketingiq.infrastructure.discovery import HunterDiscoveryProvider

    return HunterDiscoveryProvider(api_key=keys.get(DataProvider.HUNTER.value, ""))


def check_hunter_key(api_key: str, client: httpx.Client | None = None) -> str:
    """OK, INVALID or UNREACHABLE (Hunter's account endpoint is free to call)."""
    try:
        http = client or httpx.Client(timeout=15)
        with http:
            response = http.get("https://api.hunter.io/v2/account", params={"api_key": api_key})
    except httpx.HTTPError:
        return "UNREACHABLE"
    if response.status_code in (401, 403):
        return "INVALID"
    return "OK" if response.status_code < 400 else "UNREACHABLE"


class DataKeyService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        cipher: TokenCipher,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.cipher = cipher
        self.now = now or datetime.now(UTC)

    def _admin(self) -> None:
        require_permission(self.tenant, Permission.READ)
        if self.tenant.role != MembershipRole.ORGANIZATION_ADMIN:
            raise AuthorizationError("Only organization admins can change data keys")

    def describe(self) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        organization = self.session.get(Organization, self.tenant.organization_id)
        rows = {
            row.provider: row
            for row in self.session.scalars(
                select(OrganizationDataKey).where(
                    OrganizationDataKey.organization_id == self.tenant.organization_id
                )
            )
        }
        return {
            "uses_platform_data": bool(organization and organization.uses_platform_data),
            "keys": [
                {
                    "provider": provider,
                    "label": label,
                    "configured": provider in rows,
                    "last_four": rows[provider].last_four if provider in rows else None,
                    "checked_at": rows[provider].checked_at if provider in rows else None,
                    "last_error": rows[provider].last_error if provider in rows else None,
                }
                for provider, label in LABELS.items()
            ],
        }

    def save(self, provider: str, api_key: str, *, check=check_hunter_key) -> OrganizationDataKey:
        self._admin()
        chosen = provider.upper()
        if chosen not in LABELS:
            raise ConflictError("DATA_PROVIDER_INVALID")
        value = (api_key or "").strip()
        if len(value) < 8 or len(value) > 500 or " " in value:
            raise ConflictError("DATA_KEY_INVALID")
        status = check(value) if chosen == DataProvider.HUNTER.value else "OK"
        if status == "INVALID":
            raise ConflictError("DATA_KEY_REJECTED")
        row = self.session.scalar(
            select(OrganizationDataKey).where(
                OrganizationDataKey.organization_id == self.tenant.organization_id,
                OrganizationDataKey.provider == chosen,
            )
        )
        if row is None:
            row = OrganizationDataKey(organization_id=self.tenant.organization_id, provider=chosen)
            self.session.add(row)
        row.api_key = self.cipher.encrypt(value)
        row.last_four = value[-4:]
        row.checked_at = self.now if status == "OK" else None
        row.last_error = None if status == "OK" else "Could not reach the provider to check it"
        self.session.flush()
        return row

    def delete(self, provider: str) -> None:
        self._admin()
        row = self.session.scalar(
            select(OrganizationDataKey).where(
                OrganizationDataKey.organization_id == self.tenant.organization_id,
                OrganizationDataKey.provider == provider.upper(),
            )
        )
        if row is None:
            raise NotFoundError("Key not found")
        self.session.delete(row)
        self.session.flush()
