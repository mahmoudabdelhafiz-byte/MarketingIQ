"""SaaS accounts: team invitations, each organization's own mailboxes and data keys."""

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


class OrganizationStatus(enum.StrEnum):
    PENDING = "PENDING"  # requested access; waits for the platform owner's approval
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    REJECTED = "REJECTED"


class OrganizationInvite(Base, TimestampMixin):
    __tablename__ = "organization_invites"
    __table_args__ = (
        Index("ix_organization_invites_org", "organization_id"),
        UniqueConstraint("token_hash", name="uq_organization_invites_token"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    access: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    invited_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MailSecurity(enum.StrEnum):
    SSL = "SSL"  # implicit TLS (465 / 993)
    STARTTLS = "STARTTLS"  # (587 / 143)


class OrganizationMailbox(Base, TimestampMixin):
    """The mailbox an organization sends from and receives replies in. Passwords are encrypted."""

    __tablename__ = "organization_mailboxes"
    __table_args__ = (Index("ix_organization_mailboxes_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    from_name: Mapped[str | None] = mapped_column(String(120))
    from_email: Mapped[str] = mapped_column(String(320), nullable=False)
    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False)
    smtp_security: Mapped[str] = mapped_column(String(16), nullable=False)
    smtp_username: Mapped[str] = mapped_column(String(320), nullable=False)
    smtp_password: Mapped[str] = mapped_column(Text, nullable=False)
    imap_host: Mapped[str | None] = mapped_column(String(255))
    imap_port: Mapped[int | None] = mapped_column(Integer)
    imap_security: Mapped[str | None] = mapped_column(String(16))
    imap_username: Mapped[str | None] = mapped_column(String(320))
    imap_password: Mapped[str | None] = mapped_column(Text)
    imap_folder: Mapped[str | None] = mapped_column(String(120))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Rotation: several mailboxes share the sending, each within its own daily limit.
    daily_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=40, server_default="40"
    )
    # New mailboxes start low and grow each day (warm-up) until they reach daily_limit.
    warmup_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    paused_reason: Mapped[str | None] = mapped_column(String(200))
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Sending-domain check (SPF, DKIM, DMARC, MX): the last result and the DKIM selector to use.
    dkim_selector: Mapped[str | None] = mapped_column(String(63))
    domain_health: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    domain_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DataProvider(enum.StrEnum):
    HUNTER = "HUNTER"  # company facts, people search, email finder and checker
    REOON = "REOON"  # email checker
    ZEROBOUNCE = "ZEROBOUNCE"  # email checker


class OrganizationDataKey(Base, TimestampMixin):
    """A subscriber's own API key for a data provider (stored encrypted)."""

    __tablename__ = "organization_data_keys"
    __table_args__ = (
        UniqueConstraint("organization_id", "provider", name="uq_organization_data_keys"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    api_key: Mapped[str] = mapped_column(Text, nullable=False)
    last_four: Mapped[str | None] = mapped_column(String(4))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(200))
