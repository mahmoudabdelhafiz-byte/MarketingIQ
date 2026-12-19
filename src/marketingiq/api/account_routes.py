"""Accounts: request access, verify email, reset password, invitations, team, plan, mailbox,
and the platform owner's organization admin."""


import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.accounts import (
    AccountService,
    PlatformAdminService,
    SignupRequest,
    TeamService,
)
from marketingiq.application.auth import create_access_token, decode_access_token
from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.data_keys import DataKeyService
from marketingiq.application.errors import AuthorizationError
from marketingiq.application.login_throttle import (
    LoginThrottled,
    LoginThrottlePolicy,
    LoginThrottleService,
    _digest,
)
from marketingiq.application.mailboxes import MailboxService, mailbox_output
from marketingiq.application.plans import plan_summary, plans_output
from marketingiq.application.system_email import send_account_email
from marketingiq.application.tenant import TenantContext
from marketingiq.branding import load_brand
from marketingiq.domain.models import Organization, Product, User


class ActionThrottle(LoginThrottleService):
    """Limits for sign-up and password-reset requests (separate from sign-in failures)."""

    def __init__(self, session: Session, action: str, per_email: int, per_address: int):
        super().__init__(
            session,
            LoginThrottlePolicy(
                window_seconds=3600,
                max_failures_per_email=per_email,
                max_failures_per_address=per_address,
            ),
        )
        self.action = action

    def _limits(self, email: str, address: str | None) -> list[tuple[str, int]]:
        limits = [(_digest(f"{self.action}-e", email), self.policy.max_failures_per_email)]
        if address:
            limits.append(
                (_digest(f"{self.action}-a", address), self.policy.max_failures_per_address)
            )
        return limits


class SignupBody(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    full_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)
    website: str | None = Field(default=None, max_length=300)
    country_code: str | None = Field(default=None, max_length=2)
    note: str | None = Field(default=None, max_length=1000)


class DomainCheckBody(BaseModel):
    domain: str = Field(min_length=3, max_length=320)
    dkim_selector: str | None = Field(default=None, max_length=63)


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=2000)


class EmailBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class ResetBody(BaseModel):
    token: str = Field(min_length=10, max_length=2000)
    password: str = Field(min_length=1, max_length=200)


class AcceptInviteBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    full_name: str | None = Field(default=None, max_length=160)
    password: str | None = Field(default=None, max_length=200)


class AccessBody(BaseModel):
    """Limits within a member's role; None in a field means no limit for it."""

    sections: list[str] | None = Field(default=None, max_length=30)
    can_send: bool = True
    can_run_agent: bool = False
    product_ids: list[str] | None = Field(default=None, max_length=200)
    monthly_credit_limit: int | None = Field(default=None, ge=0, le=100000)


class InviteBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str = Field(default="MARKETING_USER", max_length=32)
    access: AccessBody | None = None


class RoleBody(BaseModel):
    role: str = Field(max_length=32)


class SendingSettingsBody(BaseModel):
    # Printed under the opt-out line of every outreach email (anti-spam laws require it).
    postal_address: str | None = Field(default=None, max_length=300)


class MailboxBody(BaseModel):
    from_name: str | None = Field(default=None, max_length=120)
    from_email: str = Field(min_length=3, max_length=320)
    smtp_host: str = Field(min_length=1, max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: str = Field(default="STARTTLS", max_length=16)
    smtp_username: str | None = Field(default=None, max_length=320)
    smtp_password: str | None = Field(default=None, max_length=500)
    imap_host: str | None = Field(default=None, max_length=255)
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    imap_security: str | None = Field(default=None, max_length=16)
    imap_username: str | None = Field(default=None, max_length=320)
    imap_password: str | None = Field(default=None, max_length=500)
    imap_folder: str | None = Field(default=None, max_length=120)
    daily_limit: int | None = Field(default=None, ge=1, le=200)
    # True for an address that already sends regularly: no warm-up.
    established: bool = False
    # DKIM selector for the domain check, when the provider uses a custom one.
    dkim_selector: str | None = Field(default=None, max_length=63)


class DataKeyBody(BaseModel):
    api_key: str = Field(min_length=8, max_length=500)


class StatusBody(BaseModel):
    status: str = Field(max_length=16)


class PlanBody(BaseModel):
    plan: str = Field(max_length=24)
    credit_limit: int | None = Field(default=None, ge=0)
    ai_limit: int | None = Field(default=None, ge=0)
    seat_limit: int | None = Field(default=None, ge=0)
    uses_platform_mailbox: bool | None = None
    uses_platform_data: bool | None = None


def _notify_emails() -> tuple[str, ...]:
    raw = os.environ.get("PLATFORM_NOTIFY_EMAIL", "")
    return tuple(part.strip().lower() for part in raw.split(",") if "@" in part)


def register_account_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
    user_dependency: Callable[..., User],
    secret: str,
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    CurrentUser = Annotated[User, Depends(user_dependency)]
    optional_bearer = HTTPBearer(auto_error=False)
    brand = load_brand().name

    def mailer(to: str, subject: str, body: str) -> bool:
        override = getattr(app.state, "account_mailer", None)
        return (override or send_account_email)(to, subject, body)

    def base_url() -> str | None:
        return getattr(app.state, "public_base_url", None)

    def accounts(db: Session) -> AccountService:
        return AccountService(
            db, secret, base_url(), mailer, brand_name=brand, notify_emails=_notify_emails()
        )

    def throttled(db: Session, action: str, email: str, request: Request, per_email: int):
        address = request.client.host if request.client else None
        throttle = ActionThrottle(db, action, per_email, 20)
        try:
            throttle.check(email, address)
        except LoginThrottled as error:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many requests. Try again later.",
                headers={"Retry-After": str(error.retry_after_seconds)},
            ) from None
        throttle.record_failure(email, address)  # counts every request in the window

    # Public ------------------------------------------------------------------------------------

    @app.post("/api/v1/auth/signup", status_code=201)
    def signup(body: SignupBody, request: Request, db: DB):
        throttled(db, "signup", body.email, request, 3)
        db.commit()  # keep the count even if the request is rejected below
        accounts(db).signup(SignupRequest(**body.model_dump()))
        return {"status": "PENDING"}

    @app.post("/api/v1/public/domain-check")
    def public_domain_check(body: DomainCheckBody, request: Request, db: DB):
        """The free "Is your email going to spam?" check on the public site (no sign-in)."""
        from marketingiq.infrastructure.domain_health import check_domain, normalize_domain

        domain = normalize_domain(body.domain)
        if domain is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "DOMAIN_INVALID")
        throttled(db, "domain-check", domain, request, 10)
        db.commit()  # keep the count even if the lookup fails below
        selector = (body.dkim_selector or "").strip().lower()
        if selector and not re.fullmatch(r"[a-z0-9._-]{1,63}", selector):
            selector = ""
        return check_domain(f"postmaster@{domain}", None, selector or None)

    @app.post("/api/v1/auth/verify-email")
    def verify_email(body: TokenBody, db: DB):
        user = accounts(db).verify_email(body.token)
        return {"email": user.email, "verified": True}

    @app.post("/api/v1/auth/forgot-password", status_code=202)
    def forgot_password(body: EmailBody, request: Request, db: DB):
        throttled(db, "reset", body.email, request, 3)
        accounts(db).forgot_password(body.email)
        return {"status": "SENT_IF_ACCOUNT_EXISTS"}

    @app.post("/api/v1/auth/reset-password")
    def reset_password(body: ResetBody, db: DB):
        accounts(db).reset_password(body.token, body.password)
        return {"status": "PASSWORD_CHANGED"}

    @app.get("/api/v1/invites/{token}")
    def invite_details(token: str, db: DB):
        return accounts(db).invite_details(token)

    @app.post("/api/v1/invites/accept")
    def accept_invite(
        body: AcceptInviteBody,
        db: DB,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(optional_bearer)
        ] = None,
    ):
        user = None
        if credentials is not None:
            try:
                user = db.get(User, decode_access_token(credentials.credentials, secret))
            except jwt.PyJWTError:
                user = None
        member = accounts(db).accept_invite(
            body.token, user=user, full_name=body.full_name, password=body.password
        )
        return {"access_token": create_access_token(member, secret), "token_type": "bearer"}

    # Signed in ---------------------------------------------------------------------------------

    @app.post("/api/v1/auth/resend-verification", status_code=202)
    def resend_verification(user: CurrentUser, db: DB):
        accounts(db).send_verification(user)
        return {"status": "SENT"}

    @app.get(prefix + "/plan")
    def plan(context: Tenant, db: DB):
        organization = db.get(Organization, context.organization_id)
        return plan_summary(db, organization, datetime.now(UTC))

    def team(context: TenantContext, db: Session) -> TeamService:
        return TeamService(db, context, base_url(), mailer, brand_name=brand)

    @app.get(prefix + "/team")
    def team_overview(context: Tenant, db: DB):
        svc = team(context, db)
        organization = db.get(Organization, context.organization_id)
        is_admin = context.role.value == "ORGANIZATION_ADMIN"
        return {
            "members": svc.members(),
            "invites": svc.invites() if is_admin else [],
            "plan": plan_summary(db, organization, svc.now),
            "can_manage": is_admin,
            "postal_address": organization.postal_address,
        }

    @app.put(prefix + "/sending-settings")
    def save_sending_settings(body: SendingSettingsBody, context: Tenant, db: DB):
        if context.role.value != "ORGANIZATION_ADMIN":
            raise AuthorizationError("Only organization admins can change sending settings")
        organization = db.get(Organization, context.organization_id)
        text = "\n".join(
            " ".join(line.split()) for line in (body.postal_address or "").splitlines()
        ).strip()
        organization.postal_address = text[:300] or None
        db.flush()
        return {"postal_address": organization.postal_address}

    @app.post(prefix + "/team/invites", status_code=201)
    def invite(body: InviteBody, context: Tenant, db: DB):
        access = body.access.model_dump() if body.access else None
        item = team(context, db).invite(body.email, body.role, access)
        return {"id": item.id, "email": item.email, "role": item.role, "access": item.access}

    @app.get(prefix + "/team/access-options")
    def access_options(context: Tenant, db: DB):
        """What an admin can limit: sections (with labels) and the organization's products."""
        from sqlalchemy import select

        from marketingiq.application.access import SECTIONS

        if context.role.value != "ORGANIZATION_ADMIN":
            raise AuthorizationError("Only organization admins can manage the team")
        products = db.execute(
            select(Product.id, Product.name, Product.status)
            .where(Product.organization_id == context.organization_id)
            .order_by(Product.name)
        ).all()
        return {
            "sections": [{"key": k, "label": label} for k, (label, _) in SECTIONS.items()],
            "products": [
                {"id": p.id, "name": p.name, "status": getattr(p.status, "value", p.status)}
                for p in products
            ],
        }

    @app.put(prefix + "/team/members/{user_id}/access")
    def set_member_access(user_id: str, body: AccessBody, context: Tenant, db: DB):
        access = team(context, db).set_access(user_id, body.model_dump())
        return {"user_id": user_id, "access": access}

    @app.delete(prefix + "/team/invites/{invite_id}", status_code=204, response_class=Response)
    def revoke_invite(invite_id: str, context: Tenant, db: DB):
        team(context, db).revoke(invite_id)
        return Response(status_code=204)

    @app.put(prefix + "/team/members/{user_id}")
    def change_role(user_id: str, body: RoleBody, context: Tenant, db: DB):
        team(context, db).change_role(user_id, body.role)
        return {"user_id": user_id, "role": body.role}

    @app.delete(prefix + "/team/members/{user_id}", status_code=204, response_class=Response)
    def remove_member(user_id: str, context: Tenant, db: DB):
        team(context, db).remove(user_id)
        return Response(status_code=204)

    # Mailbox -----------------------------------------------------------------------------------

    def mailbox(context: TenantContext, db: Session) -> MailboxService:
        return MailboxService(db, context, TokenCipher(secret))

    @app.get(prefix + "/mailbox")
    def get_mailbox(context: Tenant, db: DB):
        return mailbox(context, db).describe()

    @app.post(prefix + "/mailboxes", status_code=201)
    def add_mailbox(body: MailboxBody, context: Tenant, db: DB):
        svc = mailbox(context, db)
        return mailbox_output(svc.save(body.model_dump()), db, svc.now)

    @app.put(prefix + "/mailboxes/{mailbox_id}")
    def save_mailbox(mailbox_id: str, body: MailboxBody, context: Tenant, db: DB):
        svc = mailbox(context, db)
        return mailbox_output(svc.save(body.model_dump(), mailbox_id), db, svc.now)

    @app.post(prefix + "/mailboxes/{mailbox_id}/domain-check")
    def check_mailbox_domain(mailbox_id: str, context: Tenant, db: DB):
        return mailbox(context, db).check_domain(mailbox_id)

    @app.post(prefix + "/mailboxes/{mailbox_id}/test")
    def test_mailbox(mailbox_id: str, context: Tenant, db: DB):
        return mailbox(context, db).test(mailbox_id)

    @app.post(prefix + "/mailboxes/{mailbox_id}/pause")
    def pause_mailbox(mailbox_id: str, context: Tenant, db: DB):
        svc = mailbox(context, db)
        return mailbox_output(svc.set_active(mailbox_id, False), db, svc.now)

    @app.post(prefix + "/mailboxes/{mailbox_id}/resume")
    def resume_mailbox(mailbox_id: str, context: Tenant, db: DB):
        svc = mailbox(context, db)
        return mailbox_output(svc.set_active(mailbox_id, True), db, svc.now)

    @app.delete(prefix + "/mailboxes/{mailbox_id}", status_code=204, response_class=Response)
    def delete_mailbox(mailbox_id: str, context: Tenant, db: DB):
        mailbox(context, db).delete(mailbox_id)
        return Response(status_code=204)

    # Data keys (subscribers' own Hunter / Reoon / ZeroBounce) -------------------------------------

    def data_keys(context: TenantContext, db: Session) -> DataKeyService:
        return DataKeyService(db, context, TokenCipher(secret))

    @app.get(prefix + "/data-keys")
    def get_data_keys(context: Tenant, db: DB):
        return data_keys(context, db).describe()

    @app.put(prefix + "/data-keys/{provider}")
    def save_data_key(provider: str, body: DataKeyBody, context: Tenant, db: DB):
        svc = data_keys(context, db)
        check = getattr(app.state, "hunter_key_check", None)
        svc.save(provider, body.api_key, **({"check": check} if check else {}))
        return svc.describe()

    @app.delete(prefix + "/data-keys/{provider}", status_code=204, response_class=Response)
    def delete_data_key(provider: str, context: Tenant, db: DB):
        data_keys(context, db).delete(provider)
        return Response(status_code=204)

    # Platform owner ----------------------------------------------------------------------------

    def admin(user: User, db: Session) -> PlatformAdminService:
        return PlatformAdminService(db, user, base_url(), mailer, brand_name=brand)

    @app.get("/api/v1/admin/plans")
    def admin_plans(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
        admin(user, db)
        return plans_output()

    @app.get("/api/v1/admin/organizations")
    def admin_organizations(user: CurrentUser, db: DB):
        return admin(user, db).organizations()

    @app.post("/api/v1/admin/organizations/{organization_id}/status")
    def admin_status(organization_id: str, body: StatusBody, user: CurrentUser, db: DB):
        item = admin(user, db).set_status(organization_id, body.status)
        return {"id": item.id, "status": item.status}

    @app.put("/api/v1/admin/organizations/{organization_id}/plan")
    def admin_plan(organization_id: str, body: PlanBody, user: CurrentUser, db: DB):
        values = body.model_dump(exclude_none=False)
        for flag in ("uses_platform_mailbox", "uses_platform_data"):
            if values.get(flag) is None:
                values.pop(flag, None)
        item = admin(user, db).set_plan(organization_id, values)
        return {"id": item.id, "plan": item.plan}
