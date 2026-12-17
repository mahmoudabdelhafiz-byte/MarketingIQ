"""Campaign agent: one run takes an instruction ("contact 5 companies for CardIQ"), does the
research work company by company and stops at a human approval for every email.

Approved emails are queued as scheduled sends for the recipient's next working hour.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain import campaigns as _campaigns  # noqa: F401  (campaign_drafts table)
from marketingiq.domain.models import Base, TimestampMixin, new_id


class AgentRunStatus(enum.StrEnum):
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"  # work done, drafts wait for the person
    COMPLETED = "COMPLETED"  # every draft decided
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AgentItemStatus(enum.StrEnum):
    QUEUED = "QUEUED"
    RESEARCHED = "RESEARCHED"
    DRAFT_READY = "DRAFT_READY"
    APPROVED = "APPROVED"  # scheduled to send
    SENT = "SENT"
    REJECTED = "REJECTED"
    SKIPPED = "SKIPPED"


class ScheduledSendStatus(enum.StrEnum):
    SCHEDULED = "SCHEDULED"
    SENT = "SENT"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AgentRun(Base, TimestampMixin):
    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_org_created", "organization_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id"), nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    target_count: Mapped[int] = mapped_column(Integer, nullable=False)
    countries: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    credit_budget: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    credits_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discovery_rounds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[AgentRunStatus] = mapped_column(
        Enum(AgentRunStatus, native_enum=False, length=32),
        nullable=False,
        default=AgentRunStatus.RUNNING,
    )
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    events: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # Rotate the first email between the test variants (V1 control, V2-V4) to learn which works.
    test_variants: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(String(500))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScheduledSend(Base, TimestampMixin):
    __tablename__ = "scheduled_sends"
    __table_args__ = (Index("ix_scheduled_sends_due", "status", "send_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    agent_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_runs.id"))
    organization_company_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organization_companies.id"), nullable=False
    )
    draft_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("campaign_drafts.id"), nullable=False
    )
    approved_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    send_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    country: Mapped[str | None] = mapped_column(String(2))
    lawful_basis: Mapped[str | None] = mapped_column(String(32))
    lawful_basis_source: Mapped[str | None] = mapped_column(String(500))
    signature_id: Mapped[str | None] = mapped_column(String(36))
    # Product images/videos chosen at approval (None = the product's defaults, [] = none).
    media_ids: Mapped[list[str] | None] = mapped_column(JSON)
    status: Mapped[ScheduledSendStatus] = mapped_column(
        Enum(ScheduledSendStatus, native_enum=False, length=32),
        nullable=False,
        default=ScheduledSendStatus.SCHEDULED,
    )
    attempt_id: Mapped[str | None] = mapped_column(String(36))
    error: Mapped[str | None] = mapped_column(String(500))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
