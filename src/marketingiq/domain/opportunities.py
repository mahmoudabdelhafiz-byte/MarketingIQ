"""Opportunity radar: tenders and buying signals that match what an organization sells.

Each product can have a profile (keywords in English and Arabic, countries, what to exclude).
A daily job collects matching items from public sources and keeps them here with a fit score
and the reason. Tenders are tracked (deadlines, bid status); signals can be turned into a
company to contact.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain.models import Base, TimestampMixin, new_id


class OpportunityKind(enum.StrEnum):
    TENDER = "TENDER"  # a formal tender, RFP or expression of interest
    SIGNAL = "SIGNAL"  # a project, expansion or hiring that suggests a coming purchase


class OpportunitySource(enum.StrEnum):
    AI_WEB = "AI_WEB"  # AI web search (news, portals, announcements)
    WORLD_BANK = "WORLD_BANK"  # World Bank procurement notices (official public API)
    TENDER_PORTALS = "TENDER_PORTALS"  # AI search limited to official e-procurement portals


class OpportunityStatus(enum.StrEnum):
    NEW = "NEW"
    WATCHING = "WATCHING"
    PURSUING = "PURSUING"
    BID_SUBMITTED = "BID_SUBMITTED"
    WON = "WON"
    LOST = "LOST"
    DISMISSED = "DISMISSED"


class OpportunityProfile(Base, TimestampMixin):
    __tablename__ = "opportunity_profiles"
    __table_args__ = (
        UniqueConstraint("organization_id", "product_id", name="uq_opportunity_profiles_product"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id"), nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    countries: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    sources: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    min_score: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    digest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Worldwide tenders from free official sources: fetched once a day, separately.
    global_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    global_last_run_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Opportunity(Base, TimestampMixin):
    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint("organization_id", "dedupe_key", name="uq_opportunities_dedupe"),
        Index("ix_opportunities_org_status", "organization_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    profile_id: Mapped[str | None] = mapped_column(String(36))
    product_id: Mapped[str | None] = mapped_column(String(36))
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # max 16 chars
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    buyer_name: Mapped[str | None] = mapped_column(String(255))
    buyer_domain: Mapped[str | None] = mapped_column(String(255))
    country: Mapped[str | None] = mapped_column(String(80))
    url: Mapped[str | None] = mapped_column(String(2000))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    value_text: Mapped[str | None] = mapped_column(String(120))
    summary: Mapped[str | None] = mapped_column(Text)
    fit_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fit_reason: Mapped[str | None] = mapped_column(String(600))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=OpportunityStatus.NEW.value
    )
    notes: Mapped[str | None] = mapped_column(Text)
    organization_company_id: Mapped[str | None] = mapped_column(String(36))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When admins were reminded that this tender closes within a week (once per tender).
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
