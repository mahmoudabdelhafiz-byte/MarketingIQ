"""Plans and monthly allowances.

AI and company/people data (Hunter, email checks) run on the platform's own keys. Each plan
includes a monthly allowance of both; when an organization reaches it, paid lookups stop and AI
writing falls back to templates until the next month or a plan change. The platform owner sets
plans by hand (billing is manual) and can override any limit for one organization.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.errors import ConflictError
from marketingiq.domain.models import Organization, OrganizationMembership
from marketingiq.domain.providers import ProviderError


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    credits: int | None  # company/people data credits per month (None = unlimited)
    ai: int | None  # AI actions per month: drafts, answers, searches
    seats: int | None  # people in the organization


PLANS: dict[str, Plan] = {
    plan.key: plan
    for plan in (
        Plan("TRIAL", "Trial", 25, 150, 2),
        Plan("STARTER", "Starter", 200, 1500, 3),
        Plan("GROWTH", "Growth", 800, 6000, 10),
        Plan("SCALE", "Scale", 2500, 20000, 25),
        Plan("UNLIMITED", "Unlimited", None, None, None),
    )
}

CREDITS = "credits"
AI = "ai"


class PlanLimitReached(ConflictError):
    def __init__(self, meter: str) -> None:
        super().__init__("PLAN_LIMIT_CREDITS" if meter == CREDITS else "PLAN_LIMIT_AI")
        self.meter = meter


class PlanLimitProviderError(ProviderError):
    """Raised before a paid lookup when the monthly data allowance is used up."""

    category = "PLAN_LIMIT"


def month_start(now: datetime) -> datetime:
    moment = now.astimezone(UTC)
    return datetime(moment.year, moment.month, 1, tzinfo=UTC)


def plan_for(organization: Organization | None) -> Plan:
    return PLANS.get((organization.plan if organization else "") or "", PLANS["TRIAL"])


def limits_for(organization: Organization) -> dict[str, int | None]:
    plan = plan_for(organization)

    def pick(override: int | None, default: int | None) -> int | None:
        return override if override is not None else default

    return {
        CREDITS: pick(organization.credit_limit, plan.credits),
        AI: pick(organization.ai_limit, plan.ai),
        "seats": pick(organization.seat_limit, plan.seats),
    }


def usage_this_month(session: Session, organization_id: str, now: datetime) -> dict[str, int]:
    from marketingiq.application.costs import measure_usage

    usage = measure_usage(session, organization_id, month_start(now), now)
    return {
        CREDITS: usage["provider_credits"] + usage["email_checks"],
        AI: usage["ai_calls"],
    }


def within_allowance(
    session: Session, organization_id: str, meter: str, now: datetime | None = None
) -> bool:
    organization = session.get(Organization, organization_id)
    if organization is None:
        return False
    if meter == CREDITS and not organization.uses_platform_data:
        return True  # lookups run on the organization's own keys; the provider bills them
    limit = limits_for(organization)[meter]
    if limit is None:
        return True
    used = usage_this_month(session, organization_id, now or datetime.now(UTC))[meter]
    return used < limit


def ensure_allowance(
    session: Session, organization_id: str, meter: str, now: datetime | None = None
) -> None:
    """Raise PlanLimitReached when this month's allowance is used up."""
    if not within_allowance(session, organization_id, meter, now):
        raise PlanLimitReached(meter)


def seats_used(session: Session, organization_id: str) -> int:
    return int(
        session.scalar(
            select(func.count(OrganizationMembership.id)).where(
                OrganizationMembership.organization_id == organization_id
            )
        )
        or 0
    )


def plan_summary(session: Session, organization: Organization, now: datetime) -> dict[str, Any]:
    plan = plan_for(organization)
    limits = limits_for(organization)
    used = usage_this_month(session, organization.id, now)
    return {
        "plan": plan.key,
        "plan_name": plan.name,
        "period_start": month_start(now),
        "credits": {"used": used[CREDITS], "limit": limits[CREDITS]},
        "ai": {"used": used[AI], "limit": limits[AI]},
        "seats": {"used": seats_used(session, organization.id), "limit": limits["seats"]},
    }


def plans_output() -> list[dict[str, Any]]:
    return [
        {"key": p.key, "name": p.name, "credits": p.credits, "ai": p.ai, "seats": p.seats}
        for p in PLANS.values()
    ]
