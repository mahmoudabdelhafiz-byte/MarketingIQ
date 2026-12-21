"""Lessons the marketing employee learned from the person's reviews, as style rules for drafts.

Kept apart from ``marketing_employee`` so drafting can read them without importing the agent.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.domain.employee import MarketingEmployee

MAX_RULES = 12


def reviewer_rules(session: Session, organization_id: str) -> tuple[str, ...]:
    employee = session.scalar(
        select(MarketingEmployee).where(MarketingEmployee.organization_id == organization_id)
    )
    if employee is None or not employee.enabled:
        return ()
    texts = [str(lesson.get("text") or "").strip() for lesson in employee.lessons or []]
    return tuple(t for t in texts if t)[-MAX_RULES:]
