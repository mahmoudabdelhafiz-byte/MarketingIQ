"""Marketing employee: a named AI colleague who works a daily shift on top of the campaign agent.

Each working day it starts one campaign-agent run (drafts only; a person approves every email),
writes a short report, and keeps the person's review notes as lessons that new drafts follow.
It can also chat (answers only from the organization's data) and shows its status in Unifyri
Office through a separate office key.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain.models import Base, TimestampMixin, new_id


class MarketingEmployee(Base, TimestampMixin):
    __tablename__ = "marketing_employees"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_marketing_employee_org"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    # The admin who hired the employee; its runs use this person's permissions and limits.
    acting_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="Marketing employee")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Riyadh")
    # ISO weekdays (1 = Monday ... 7 = Sunday).
    work_days: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    shift_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    daily_target: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    daily_credit_budget: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    product_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    countries: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    next_product_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_shift_date: Mapped[str | None] = mapped_column(String(10))
    current_run_id: Mapped[str | None] = mapped_column(String(36))
    # [{"text", "source": "review"|"chat"|"manual", "at"}], newest last.
    lessons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # Review notes already turned into lessons (draft ids), so none is learned twice.
    learned_from: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    office_key_hash: Mapped[str | None] = mapped_column(String(64), index=True)


class EmployeeReport(Base, TimestampMixin):
    __tablename__ = "employee_reports"
    __table_args__ = (Index("ix_employee_reports_org_date", "organization_id", "date"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("marketing_employees.id"), nullable=False
    )
    date: Mapped[str] = mapped_column(String(10), nullable=False)  # local date of the shift
    summary_lines: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    plan: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    needs_you: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    agent_run_id: Mapped[str | None] = mapped_column(String(36))


class EmployeeMessage(Base, TimestampMixin):
    __tablename__ = "employee_messages"
    __table_args__ = (Index("ix_employee_messages_org_created", "organization_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("marketing_employees.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # "user" or "employee"
    asker: Mapped[str | None] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text, nullable=False)
