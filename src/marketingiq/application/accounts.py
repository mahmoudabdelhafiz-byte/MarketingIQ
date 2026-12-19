"""SaaS accounts: request access, email verification, password reset, team invitations, and the
platform owner's approval of new organizations.

New organizations start PENDING with the Trial plan and cannot use the application until the
platform owner (a super admin) approves them. They never send through the platform's mailbox:
an organization admin connects their own mailbox first (application.mailboxes).
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.access import credits_this_month
from marketingiq.application.access import normalize as normalize_access
from marketingiq.application.auth import hash_password
from marketingiq.application.errors import AuthorizationError, ConflictError, NotFoundError
from marketingiq.application.plans import PLANS, limits_for, plan_summary, seats_used
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.accounts import OrganizationInvite, OrganizationStatus
from marketingiq.domain.models import (
    AuditLog,
    MembershipRole,
    Organization,
    OrganizationMembership,
    Product,
    User,
)

MIN_PASSWORD = 12
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,24}$")
VERIFY_DAYS = 3
RESET_MINUTES = 60
INVITE_DAYS = 7

# (to, subject, body) -> sent?
Mailer = Callable[[str, str, str], bool]


def _clean_email(value: str) -> str:
    email = (value or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 320:
        raise ConflictError("ACCOUNT_EMAIL_INVALID")
    return email


def _check_password(value: str) -> str:
    if len(value or "") < MIN_PASSWORD:
        raise ConflictError("ACCOUNT_PASSWORD_TOO_SHORT")
    if len(value) > 200:
        raise ConflictError("ACCOUNT_PASSWORD_TOO_LONG")
    return value


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _slug(name: str, taken: Callable[[str], bool]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "organization"
    slug = base
    while taken(slug):
        slug = f"{base}-{secrets.randbelow(90000) + 10000}"
    return slug


@dataclass(frozen=True)
class SignupRequest:
    company_name: str
    full_name: str
    email: str
    password: str
    website: str | None = None
    country_code: str | None = None
    note: str | None = None


class AccountService:
    """Flows that do not need a signed-in organization member."""

    def __init__(
        self,
        session: Session,
        secret: str,
        public_base_url: str | None,
        mailer: Mailer,
        *,
        brand_name: str = "ReachFits",
        notify_emails: tuple[str, ...] = (),
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.secret = secret
        self.base_url = (public_base_url or "").rstrip("/")
        self.mailer = mailer
        self.brand = brand_name
        self.notify_emails = notify_emails
        self.now = now or datetime.now(UTC)

    # Tokens ------------------------------------------------------------------------------------

    def _token(self, purpose: str, user: User, minutes: int, **extra: Any) -> str:
        payload = {
            "p": purpose,
            "u": user.id,
            "exp": int((self.now + timedelta(minutes=minutes)).timestamp()),
            **extra,
        }
        return jwt.encode(payload, self.secret, algorithm="HS256")

    def _read(self, token: str, purpose: str) -> tuple[User, dict[str, Any]]:
        try:
            data = jwt.decode(token or "", self.secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            raise ConflictError("ACCOUNT_LINK_EXPIRED") from None
        if data.get("p") != purpose:
            raise ConflictError("ACCOUNT_LINK_EXPIRED")
        user = self.session.get(User, str(data.get("u")))
        if user is None or not user.is_active:
            raise ConflictError("ACCOUNT_LINK_EXPIRED")
        return user, data

    def _link(self, path: str, token: str) -> str:
        return f"{self.base_url}{path}?t={token}"

    # Request access ----------------------------------------------------------------------------

    def signup(self, request: SignupRequest) -> User:
        email = _clean_email(request.email)
        password = _check_password(request.password)
        company = " ".join((request.company_name or "").split())[:200]
        name = " ".join((request.full_name or "").split())[:160]
        if not company or not name:
            raise ConflictError("ACCOUNT_DETAILS_REQUIRED")
        if self.session.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise ConflictError("ACCOUNT_EXISTS")
        website = (request.website or "").strip()[:300] or None
        if website and not re.match(r"^https?://", website, re.I):
            website = f"https://{website}"
        country = (request.country_code or "").strip().upper()[:2] or None

        def taken(slug: str) -> bool:
            return (
                self.session.scalar(select(Organization.id).where(Organization.slug == slug))
                is not None
            )

        organization = Organization(
            name=company,
            slug=_slug(company, taken),
            is_active=True,
            status=OrganizationStatus.PENDING.value,
            plan="TRIAL",
            uses_platform_mailbox=False,
            uses_platform_data=False,
            website=website,
            country_code=country,
            signup_note=(request.note or "").strip()[:1000] or None,
        )
        user = User(email=email, password_hash=hash_password(password), full_name=name)
        self.session.add_all([organization, user])
        self.session.flush()
        self.session.add(
            OrganizationMembership(
                organization_id=organization.id,
                user_id=user.id,
                role=MembershipRole.ORGANIZATION_ADMIN,
            )
        )
        self.session.add(
            AuditLog(
                organization_id=organization.id,
                actor_user_id=user.id,
                action="account.signup",
                entity_type="organization",
                entity_id=organization.id,
                metadata_json={"country": country},
            )
        )
        self.session.flush()
        self.send_verification(user)
        for admin in self._platform_admin_emails():
            self.mailer(
                admin,
                f"New access request: {company}",
                f"{name} ({email}) asked for access to {self.brand} for {company}."
                + (f"\nWebsite: {website}" if website else "")
                + (f"\nNote: {organization.signup_note}" if organization.signup_note else "")
                + f"\n\nReview it here: {self.base_url}/app#/admin",
            )
        return user

    def _platform_admin_emails(self) -> list[str]:
        admins = list(self.session.scalars(select(User.email).where(User.is_super_admin.is_(True))))
        return sorted({*admins, *self.notify_emails})

    # Email verification ------------------------------------------------------------------------

    def send_verification(self, user: User) -> bool:
        if user.email_verified_at is not None:
            return False
        token = self._token("verify", user, VERIFY_DAYS * 24 * 60, e=user.email)
        return self.mailer(
            user.email,
            f"Confirm your email for {self.brand}",
            f"Hi {user.full_name or ''},\n\nConfirm your email address by opening this link:\n"
            f"{self._link('/verify-email', token)}\n\n"
            f"The link works for {VERIFY_DAYS} days. If you didn't ask for an account, ignore "
            "this email.",
        )

    def verify_email(self, token: str) -> User:
        user, data = self._read(token, "verify")
        if data.get("e") != user.email:
            raise ConflictError("ACCOUNT_LINK_EXPIRED")
        if user.email_verified_at is None:
            user.email_verified_at = self.now
            self.session.flush()
        return user

    # Password reset ----------------------------------------------------------------------------

    def forgot_password(self, email: str) -> None:
        """Always succeeds, so the response never reveals whether an account exists."""
        try:
            clean = _clean_email(email)
        except ConflictError:
            return
        user = self.session.scalar(select(User).where(func.lower(User.email) == clean))
        if user is None or not user.is_active:
            return
        token = self._token("reset", user, RESET_MINUTES, h=_digest(user.password_hash)[:16])
        self.mailer(
            user.email,
            f"Reset your {self.brand} password",
            "Someone asked to reset the password for this email address. To choose a new "
            f"password, open this link within {RESET_MINUTES} minutes:\n"
            f"{self._link('/reset-password', token)}\n\n"
            "If it wasn't you, ignore this email; your password stays the same.",
        )

    def reset_password(self, token: str, password: str) -> User:
        user, data = self._read(token, "reset")
        # The link stops working once the password has changed (single use).
        if data.get("h") != _digest(user.password_hash)[:16]:
            raise ConflictError("ACCOUNT_LINK_EXPIRED")
        user.password_hash = hash_password(_check_password(password))
        user.email_verified_at = user.email_verified_at or self.now  # they own the inbox
        self.session.flush()
        return user

    # Invitations -------------------------------------------------------------------------------

    def invite_details(self, token: str) -> dict[str, Any]:
        invite = self._invite(token)
        organization = self.session.get(Organization, invite.organization_id)
        existing = self.session.scalar(
            select(User.id).where(func.lower(User.email) == invite.email)
        )
        return {
            "organization_name": organization.name if organization else None,
            "email": invite.email,
            "role": invite.role,
            "has_account": existing is not None,
        }

    def _invite(self, token: str) -> OrganizationInvite:
        invite = self.session.scalar(
            select(OrganizationInvite).where(OrganizationInvite.token_hash == _digest(token or ""))
        )
        expires = invite.expires_at if invite else None
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if (
            invite is None
            or invite.accepted_at is not None
            or invite.revoked_at is not None
            or expires is None
            or expires < self.now
        ):
            raise ConflictError("INVITE_NOT_VALID")
        return invite

    def accept_invite(
        self,
        token: str,
        *,
        user: User | None = None,
        full_name: str | None = None,
        password: str | None = None,
    ) -> User:
        """New people set a name and password; people with an account accept while signed in."""
        invite = self._invite(token)
        existing = self.session.scalar(select(User).where(func.lower(User.email) == invite.email))
        if existing is not None:
            if user is None or user.id != existing.id:
                raise ConflictError("INVITE_SIGN_IN_FIRST")
            member = existing
        else:
            name = " ".join((full_name or "").split())[:160]
            if not name:
                raise ConflictError("ACCOUNT_DETAILS_REQUIRED")
            member = User(
                email=invite.email,
                password_hash=hash_password(_check_password(password or "")),
                full_name=name,
                email_verified_at=self.now,  # the invitation reached this inbox
            )
            self.session.add(member)
            self.session.flush()
        already = self.session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == invite.organization_id,
                OrganizationMembership.user_id == member.id,
            )
        )
        if already is None:
            self.session.add(
                OrganizationMembership(
                    organization_id=invite.organization_id,
                    user_id=member.id,
                    role=MembershipRole(invite.role),
                    access=invite.access,
                )
            )
        invite.accepted_at = self.now
        self.session.flush()
        return member


# ---------------------------------------------------------------------------------------------
# Signed-in organization admins: team
# ---------------------------------------------------------------------------------------------


def _require_admin(tenant: TenantContext) -> None:
    if tenant.role != MembershipRole.ORGANIZATION_ADMIN:
        raise AuthorizationError("Only organization admins can manage the team")


class TeamService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        public_base_url: str | None,
        mailer: Mailer,
        *,
        brand_name: str = "ReachFits",
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.base_url = (public_base_url or "").rstrip("/")
        self.mailer = mailer
        self.brand = brand_name
        self.now = now or datetime.now(UTC)

    def members(self) -> list[dict[str, Any]]:
        rows = self.session.execute(
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == self.tenant.organization_id)
            .order_by(User.email)
        ).all()
        return [
            {
                "user_id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "role": membership.role,
                "joined_at": membership.created_at,
                "is_you": user.id == self.tenant.actor_user_id,
                "access": membership.access,
                **(
                    {
                        "credits_this_month": credits_this_month(
                            self.session, self.tenant.organization_id, user.id, self.now
                        )
                    }
                    if self.tenant.role == MembershipRole.ORGANIZATION_ADMIN
                    else {}
                ),
            }
            for membership, user in rows
        ]

    def invites(self) -> list[dict[str, Any]]:
        _require_admin(self.tenant)
        items = self.session.scalars(
            select(OrganizationInvite)
            .where(
                OrganizationInvite.organization_id == self.tenant.organization_id,
                OrganizationInvite.accepted_at.is_(None),
                OrganizationInvite.revoked_at.is_(None),
            )
            .order_by(OrganizationInvite.created_at.desc())
        )
        return [
            {
                "id": i.id,
                "email": i.email,
                "role": i.role,
                "expires_at": i.expires_at,
                "access": i.access,
            }
            for i in items
        ]

    def _product_ids(self) -> set[str]:
        return set(
            self.session.scalars(
                select(Product.id).where(Product.organization_id == self.tenant.organization_id)
            )
        )

    def invite(self, email: str, role: str, access: dict | None = None) -> OrganizationInvite:
        _require_admin(self.tenant)
        clean = _clean_email(email)
        try:
            chosen = MembershipRole(role)
        except ValueError:
            raise ConflictError("INVITE_ROLE_INVALID") from None
        limits = (
            None
            if chosen == MembershipRole.ORGANIZATION_ADMIN
            else normalize_access(access, self._product_ids())
        )
        organization = self.session.get(Organization, self.tenant.organization_id)
        seats = limits_for(organization)["seats"]
        pending = self.session.scalar(
            select(func.count(OrganizationInvite.id)).where(
                OrganizationInvite.organization_id == organization.id,
                OrganizationInvite.accepted_at.is_(None),
                OrganizationInvite.revoked_at.is_(None),
                OrganizationInvite.expires_at > self.now,
            )
        )
        if seats is not None and seats_used(self.session, organization.id) + (pending or 0) >= (
            seats
        ):
            raise ConflictError("PLAN_LIMIT_SEATS")
        member = self.session.scalar(
            select(OrganizationMembership.id)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization.id,
                func.lower(User.email) == clean,
            )
        )
        if member is not None:
            raise ConflictError("INVITE_ALREADY_MEMBER")
        for old in self.session.scalars(
            select(OrganizationInvite).where(
                OrganizationInvite.organization_id == organization.id,
                OrganizationInvite.email == clean,
                OrganizationInvite.accepted_at.is_(None),
                OrganizationInvite.revoked_at.is_(None),
            )
        ):
            old.revoked_at = self.now
        token = secrets.token_urlsafe(32)
        invite = OrganizationInvite(
            organization_id=organization.id,
            email=clean,
            role=chosen.value,
            access=limits,
            token_hash=_digest(token),
            invited_by_user_id=self.tenant.actor_user_id,
            expires_at=self.now + timedelta(days=INVITE_DAYS),
        )
        self.session.add(invite)
        self.session.flush()
        inviter = self.session.get(User, self.tenant.actor_user_id)
        who = (inviter.full_name or inviter.email) if inviter else "A colleague"
        self.mailer(
            clean,
            f"{who} invited you to {organization.name} on {self.brand}",
            f"{who} invited you to join {organization.name} on {self.brand}.\n\n"
            f"Accept the invitation here (valid for {INVITE_DAYS} days):\n"
            f"{self.base_url}/join?t={token}",
        )
        return invite

    def revoke(self, invite_id: str) -> None:
        _require_admin(self.tenant)
        invite = self.session.scalar(
            select(OrganizationInvite).where(
                OrganizationInvite.id == invite_id,
                OrganizationInvite.organization_id == self.tenant.organization_id,
            )
        )
        if invite is None:
            raise NotFoundError("Invitation not found")
        invite.revoked_at = self.now
        self.session.flush()

    def _membership(self, user_id: str) -> OrganizationMembership:
        item = self.session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == self.tenant.organization_id,
                OrganizationMembership.user_id == user_id,
            )
        )
        if item is None:
            raise NotFoundError("Member not found")
        return item

    def _admins(self) -> int:
        return int(
            self.session.scalar(
                select(func.count(OrganizationMembership.id)).where(
                    OrganizationMembership.organization_id == self.tenant.organization_id,
                    OrganizationMembership.role == MembershipRole.ORGANIZATION_ADMIN,
                )
            )
            or 0
        )

    def change_role(self, user_id: str, role: str) -> None:
        _require_admin(self.tenant)
        item = self._membership(user_id)
        try:
            chosen = MembershipRole(role)
        except ValueError:
            raise ConflictError("INVITE_ROLE_INVALID") from None
        if (
            item.role == MembershipRole.ORGANIZATION_ADMIN
            and chosen != MembershipRole.ORGANIZATION_ADMIN
            and self._admins() <= 1
        ):
            raise ConflictError("TEAM_LAST_ADMIN")
        item.role = chosen
        self.session.flush()

    def set_access(self, user_id: str, access: dict | None) -> dict | None:
        """Set a member's limits within their role (admins always have full access)."""
        _require_admin(self.tenant)
        item = self._membership(user_id)
        if item.role == MembershipRole.ORGANIZATION_ADMIN:
            raise ConflictError("ACCESS_ADMIN_UNRESTRICTED")
        item.access = normalize_access(access, self._product_ids())
        self.session.flush()
        return item.access

    def remove(self, user_id: str) -> None:
        _require_admin(self.tenant)
        item = self._membership(user_id)
        if user_id == self.tenant.actor_user_id:
            raise ConflictError("TEAM_CANNOT_REMOVE_SELF")
        if item.role == MembershipRole.ORGANIZATION_ADMIN and self._admins() <= 1:
            raise ConflictError("TEAM_LAST_ADMIN")
        self.session.delete(item)
        self.session.flush()


# ---------------------------------------------------------------------------------------------
# Platform owner (super admin): approve organizations, set plans
# ---------------------------------------------------------------------------------------------


class PlatformAdminService:
    def __init__(
        self,
        session: Session,
        user: User,
        public_base_url: str | None,
        mailer: Mailer,
        *,
        brand_name: str = "ReachFits",
        now: datetime | None = None,
    ) -> None:
        if not user.is_super_admin:
            raise AuthorizationError("Only the platform owner can do this")
        self.session = session
        self.user = user
        self.base_url = (public_base_url or "").rstrip("/")
        self.mailer = mailer
        self.brand = brand_name
        self.now = now or datetime.now(UTC)

    def organizations(self) -> list[dict[str, Any]]:
        rows = []
        for organization in self.session.scalars(
            select(Organization).order_by(Organization.created_at.desc())
        ):
            owner = self.session.execute(
                select(User)
                .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
                .where(
                    OrganizationMembership.organization_id == organization.id,
                    OrganizationMembership.role == MembershipRole.ORGANIZATION_ADMIN,
                )
                .order_by(OrganizationMembership.created_at)
            ).scalars().first()
            rows.append(
                {
                    "id": organization.id,
                    "name": organization.name,
                    "status": organization.status,
                    "website": organization.website,
                    "country_code": organization.country_code,
                    "signup_note": organization.signup_note,
                    "created_at": organization.created_at,
                    "approved_at": organization.approved_at,
                    "uses_platform_mailbox": organization.uses_platform_mailbox,
                    "uses_platform_data": organization.uses_platform_data,
                    "credit_limit": organization.credit_limit,
                    "ai_limit": organization.ai_limit,
                    "seat_limit": organization.seat_limit,
                    "owner_email": owner.email if owner else None,
                    "owner_name": owner.full_name if owner else None,
                    "owner_verified": bool(owner and owner.email_verified_at),
                    "usage": plan_summary(self.session, organization, self.now),
                }
            )
        return rows

    def _get(self, organization_id: str) -> Organization:
        organization = self.session.get(Organization, organization_id)
        if organization is None:
            raise NotFoundError("Organization not found")
        return organization

    def _owner_emails(self, organization_id: str) -> list[str]:
        return list(
            self.session.scalars(
                select(User.email)
                .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
                .where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.role == MembershipRole.ORGANIZATION_ADMIN,
                )
            )
        )

    def set_status(self, organization_id: str, status: str) -> Organization:
        organization = self._get(organization_id)
        try:
            chosen = OrganizationStatus(status)
        except ValueError:
            raise ConflictError("ORGANIZATION_STATUS_INVALID") from None
        if organization.uses_platform_mailbox and chosen != OrganizationStatus.ACTIVE:
            # Protect the operator's own organization from being locked out by mistake.
            members = self._owner_emails(organization.id)
            if self.user.email in members:
                raise ConflictError("ORGANIZATION_IS_YOURS")
        was = organization.status
        organization.status = chosen.value
        if chosen == OrganizationStatus.ACTIVE and organization.approved_at is None:
            organization.approved_at = self.now
        self._audit("organization.status", organization, {"from": was, "to": chosen.value})
        self.session.flush()
        if was == OrganizationStatus.PENDING.value and chosen == OrganizationStatus.ACTIVE:
            for email in self._owner_emails(organization.id):
                self.mailer(
                    email,
                    f"Your {self.brand} account is ready",
                    f"Good news: {organization.name} now has access to {self.brand}.\n\n"
                    f"Sign in here: {self.base_url}/app\n\n"
                    "First steps: add your sending mailbox and your Hunter key (Account → "
                    "Mailboxes and data), add your product, and start the campaign agent.",
                )
        return organization

    def set_plan(self, organization_id: str, values: dict[str, Any]) -> Organization:
        organization = self._get(organization_id)
        plan = str(values.get("plan") or organization.plan).upper()
        if plan not in PLANS:
            raise ConflictError("PLAN_INVALID")
        organization.plan = plan

        def limit(name: str) -> int | None:
            value = values.get(name)
            if value in (None, ""):
                return None
            number = int(value)
            if number < 0:
                raise ConflictError("PLAN_LIMIT_INVALID")
            return number

        organization.credit_limit = limit("credit_limit")
        organization.ai_limit = limit("ai_limit")
        organization.seat_limit = limit("seat_limit")
        if "uses_platform_mailbox" in values:
            organization.uses_platform_mailbox = bool(values["uses_platform_mailbox"])
        if "uses_platform_data" in values:
            # Only after the data providers have agreed in writing to resold access.
            organization.uses_platform_data = bool(values["uses_platform_data"])
        self._audit("organization.plan", organization, {"plan": plan})
        self.session.flush()
        return organization

    def _audit(self, action: str, organization: Organization, extra: dict[str, Any]) -> None:
        self.session.add(
            AuditLog(
                organization_id=organization.id,
                actor_user_id=self.user.id,
                action=action,
                entity_type="organization",
                entity_id=organization.id,
                metadata_json=extra,
            )
        )
