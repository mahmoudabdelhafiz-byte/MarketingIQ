"""Planned outreach sequence steps (drafted for human approval) and contact consent records."""

from __future__ import annotations

import enum
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain.models import Base, new_id, utcnow


class SequenceStepStatus(enum.StrEnum):
    DRAFT = "DRAFT"  # drafted; a person reviews it
    BLOCKED = "BLOCKED"  # cannot be used yet (e.g. consent needed); see blocked_reason
    APPROVED = "APPROVED"  # a person approved the text; they send it themselves
    DONE = "DONE"  # a person marked it as sent / done
    SKIPPED = "SKIPPED"


class ConsentBasis(enum.StrEnum):
    CONSENT = "CONSENT"  # the person agreed to receive messages on this channel
    EXISTING_RELATIONSHIP = "EXISTING_RELATIONSHIP"  # e.g. existing customer contact
    LEGAL_REVIEWED = "LEGAL_REVIEWED"  # another basis confirmed by the organisation's counsel


class OutreachSequenceStep(Base):
    __tablename__ = "outreach_sequence_steps"
    __table_args__ = (
        Index("ix_sequence_steps_scope", "organization_company_id", "product_id", "contact_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    organization_company_id: Mapped[str] = mapped_column(ForeignKey("organization_companies.id"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    contact_id: Mapped[str] = mapped_column(ForeignKey("contact_candidates.id"))
    playbook: Mapped[str] = mapped_column(String(80))  # e.g. cardiq@v1
    step: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(30))
    purpose: Mapped[str] = mapped_column(String(500))
    planned_for: Mapped[date] = mapped_column(Date)
    calendar_note: Mapped[str | None] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(10))
    subject: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[SequenceStepStatus] = mapped_column(
        Enum(
            SequenceStepStatus,
            name="outreach_sequence_step_status",
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
        ),
        default=SequenceStepStatus.DRAFT,
    )
    blocked_reason: Mapped[str | None] = mapped_column(String(255))
    draft_source: Mapped[str] = mapped_column(String(30))  # AI | TEMPLATE | CAMPAIGNS_TAB
    prompt_ref: Mapped[str | None] = mapped_column(String(100))
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContactConsent(Base):
    """Why we may send marketing messages to this person on a channel (PDPL record)."""

    __tablename__ = "contact_consents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    contact_id: Mapped[str] = mapped_column(ForeignKey("contact_candidates.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20))  # EMAIL | WHATSAPP | ANY
    basis: Mapped[ConsentBasis] = mapped_column(
        Enum(
            ConsentBasis,
            name="contact_consent_basis",
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
        )
    )
    source: Mapped[str] = mapped_column(String(500))  # how and where it was given
    obtained_on: Mapped[date | None] = mapped_column(Date)
    recorded_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_reason: Mapped[str | None] = mapped_column(String(255))
