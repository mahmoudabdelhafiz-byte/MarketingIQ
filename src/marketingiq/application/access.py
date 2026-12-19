"""Per-member access: which sections a team member can use, whether they may send,
which products they work on and how many paid credits their agent runs may use a month.

A membership's ``access`` is ``None`` (role defaults: everything the role allows) or a dict:

    {"sections": ["agent", "companies", ...] | None,   # None: all sections
     "can_send": bool,                                  # approve and send email / WhatsApp
     "can_run_agent": bool,                             # team members: run the agent
     "product_ids": ["..."] | None,                     # None: all products
     "monthly_credit_limit": int | None}                # None: no cap

Organization admins are never restricted.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.errors import AuthorizationError, ConflictError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import MembershipRole

# key: (label, API path segments right after /organizations/{org_id}/)
SECTIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "agent": ("Campaign agent", ("agent",)),
    "replies": ("Replies", ("replies",)),
    "whatsapp": ("WhatsApp", ("whatsapp",)),
    "meetings": ("Meetings and calendar", ("meetings", "calendar", "booking-settings")),
    "follow-ups": ("Follow-ups", ("follow-ups",)),
    "opportunities": ("Opportunities and tenders", ("opportunities",)),
    "companies": (
        "Companies and imports",
        ("companies", "company-imports", "contact-imports", "company-discovery"),
    ),
    "automation": ("Automation", ("automation-policies",)),
    "products": ("Products & ICPs (editing)", ("products", "icps", "playbooks")),
    "signatures": ("Email signatures (editing)", ("signatures",)),
    "suppressions": ("Do-not-contact list", ()),
    "reports": ("Reports, insights and costs", ("dashboard", "learning", "costs")),
    "mailboxes": (
        "Mailboxes and data keys",
        ("mailboxes", "mailbox", "data-keys", "data-sources"),
    ),
}
# Other pages read these even when the section itself is hidden (lists and pickers), so
# reading stays allowed; changing them is not.
SHARED_READ = {"companies", "products", "signatures"}
SEGMENT_SECTION = {segment: key for key, (_, segments) in SECTIONS.items() for segment in segments}
ACTIVE_RUN_STATUSES = {"RUNNING", "WAITING_APPROVAL"}
# What "can run the campaign agent" adds to a team member's role: adding companies, and
# paid lookups for company facts and decision makers (within their credit limit).
AGENT_GRANTS = frozenset({"IMPORT_COMPANIES", "RUN_EXTERNAL_RESEARCH", "SPEND_PROVIDER_CREDITS"})


def restricted(tenant: TenantContext) -> dict | None:
    """The member's restrictions, or None when they have the role's full access."""
    if tenant.role == MembershipRole.ORGANIZATION_ADMIN:
        return None
    return tenant.access or None


def normalize(access: dict[str, Any] | None, product_ids: set[str]) -> dict | None:
    """Validate what an admin submitted; None means role defaults (no extra limits)."""
    if not access:
        return None
    sections = access.get("sections")
    if sections is not None:
        unknown = [s for s in sections if s not in SECTIONS]
        if unknown:
            raise ConflictError("ACCESS_UNKNOWN_SECTION")
        sections = [key for key in SECTIONS if key in set(sections)]
    products = access.get("product_ids")
    if products is not None:
        if any(p not in product_ids for p in products):
            raise ConflictError("ACCESS_UNKNOWN_PRODUCT")
        products = sorted(set(products))
    limit = access.get("monthly_credit_limit")
    if limit is not None:
        limit = int(limit)
        if not 0 <= limit <= 100000:
            raise ConflictError("ACCESS_CREDIT_LIMIT_OUT_OF_RANGE")
    result = {
        "sections": sections,
        "can_send": bool(access.get("can_send", True)),
        "can_run_agent": bool(access.get("can_run_agent", False)),
        "product_ids": products,
        "monthly_credit_limit": limit,
    }
    if (
        sections is None
        and result["can_send"]
        and not result["can_run_agent"]
        and products is None
        and limit is None
    ):
        return None
    return result


def section_for_path(path: str) -> str | None:
    """The section an organization API path belongs to (None: not section-controlled)."""
    parts = path.split("/organizations/", 1)
    if len(parts) != 2:
        return None
    rest = parts[1].split("/")
    return SEGMENT_SECTION.get(rest[1]) if len(rest) > 1 else None


def check_request(tenant: TenantContext, method: str, path: str) -> None:
    access = restricted(tenant)
    if not access or access.get("sections") is None:
        return
    section = section_for_path(path)
    if section is None or section in access["sections"]:
        return
    if method in {"GET", "HEAD", "OPTIONS"} and section in SHARED_READ:
        return
    raise AuthorizationError("SECTION_NOT_ALLOWED")


def granted(tenant: TenantContext) -> frozenset[str]:
    """Permissions User access adds on top of a team member's role."""
    if tenant.role == MembershipRole.MARKETING_USER and (tenant.access or {}).get("can_run_agent"):
        return AGENT_GRANTS
    return frozenset()


def can_send(tenant: TenantContext) -> bool:
    access = restricted(tenant)
    return not access or access.get("can_send", True) is not False


def allowed_product_ids(tenant: TenantContext) -> set[str] | None:
    access = restricted(tenant)
    if not access or access.get("product_ids") is None:
        return None
    return set(access["product_ids"])


def ensure_product_allowed(tenant: TenantContext, product_id: str) -> None:
    allowed = allowed_product_ids(tenant)
    if allowed is not None and product_id not in allowed:
        raise AuthorizationError("PRODUCT_NOT_ALLOWED")


def credits_this_month(session: Session, organization_id: str, user_id: str, now=None) -> int:
    """Paid credits a member's agent runs have used or reserved this calendar month.

    Running runs count their whole budget (they may still spend it); finished runs count
    what they actually used.
    """
    from marketingiq.domain.agent import AgentRun

    now = now or datetime.now(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = session.execute(
        select(AgentRun.status, func.sum(AgentRun.credit_budget), func.sum(AgentRun.credits_used))
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.created_by_user_id == user_id,
            AgentRun.created_at >= start,
        )
        .group_by(AgentRun.status)
    ).all()
    total = 0
    for status, budget, used in rows:
        active = getattr(status, "value", status) in ACTIVE_RUN_STATUSES
        total += int((budget if active else used) or 0)
    return total


def cap_credit_budget(session: Session, tenant: TenantContext, budget: int, now=None) -> int:
    """Shrink a new run's budget to what is left of the member's monthly limit."""
    access = restricted(tenant)
    limit = access.get("monthly_credit_limit") if access else None
    if limit is None or budget == 0:
        return budget
    left = limit - credits_this_month(session, tenant.organization_id, tenant.actor_user_id, now)
    if left <= 0:
        raise ConflictError("MEMBER_CREDIT_LIMIT_REACHED")
    return min(budget, left)
