"""Meetings with prospects: each user's calendar connection, booking page settings and meetings.

A user connects their own Google or Microsoft 365 calendar. Free times come from that calendar,
and booked meetings are created there with a Google Meet or Microsoft Teams link, so invitations
and reminders come from the calendar the user already uses.
"""

from __future__ import annotations

import enum
from datetime import datetime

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


class CalendarProvider(enum.StrEnum):
    GOOGLE = "GOOGLE"
    MICROSOFT = "MICROSOFT"


class CalendarConnectionStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    NEEDS_RECONNECT = "NEEDS_RECONNECT"  # access was withdrawn or expired


class ConferenceMode(enum.StrEnum):
    PROVIDER = "PROVIDER"  # Google Meet or Microsoft Teams, from the connected calendar
    CUSTOM = "CUSTOM"  # the user's own link (for example a personal Zoom room)
    NONE = "NONE"  # phone or in person; details in the description


class MeetingStatus(enum.StrEnum):
    SCHEDULED = "SCHEDULED"
    COMPLETED = "COMPLETED"
    NO_SHOW = "NO_SHOW"
    CANCELLED = "CANCELLED"


class MeetingSource(enum.StrEnum):
    BOOKING_PAGE = "BOOKING_PAGE"  # the prospect picked a time
    SCHEDULED_BY_USER = "SCHEDULED_BY_USER"  # the user set the time (for example from a reply)


class MeetingOutcome(enum.StrEnum):
    INTERESTED = "INTERESTED"
    PROPOSAL = "PROPOSAL"  # send a proposal: moves the pipeline to Proposal
    NOT_NOW = "NOT_NOW"
    LOST = "LOST"  # moves the pipeline to Lost


class CalendarConnection(Base, TimestampMixin):
    __tablename__ = "calendar_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_calendar_connections_owner"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    account_email: Mapped[str | None] = mapped_column(String(320))
    # Tokens are stored encrypted (see application.calendar_tokens).
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=CalendarConnectionStatus.ACTIVE.value
    )
    last_error: Mapped[str | None] = mapped_column(String(200))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BookingSettings(Base, TimestampMixin):
    __tablename__ = "booking_settings"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_booking_settings_owner"),
        UniqueConstraint("slug", name="uq_booking_settings_slug"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    host_name: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    buffer_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    min_notice_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    max_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Riyadh")
    # Python weekday numbers (Monday = 0 ... Sunday = 6).
    weekdays: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    day_start: Mapped[str] = mapped_column(String(5), nullable=False, default="10:00")
    day_end: Mapped[str] = mapped_column(String(5), nullable=False, default="16:00")
    conference: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ConferenceMode.PROVIDER.value
    )
    location_url: Mapped[str | None] = mapped_column(String(500))


class Meeting(Base, TimestampMixin):
    __tablename__ = "meetings"
    __table_args__ = (
        Index("ix_meetings_org_start", "organization_id", "start_at"),
        Index("ix_meetings_host_start", "host_user_id", "start_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    host_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    organization_company_id: Mapped[str | None] = mapped_column(String(36))
    send_attempt_id: Mapped[str | None] = mapped_column(String(36))
    inbound_reply_id: Mapped[str | None] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    guest_name: Mapped[str] = mapped_column(String(160), nullable=False)
    guest_email: Mapped[str] = mapped_column(String(320), nullable=False)
    guest_company: Mapped[str | None] = mapped_column(String(160))
    guest_note: Mapped[str | None] = mapped_column(Text)
    guest_timezone: Mapped[str | None] = mapped_column(String(64))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MeetingStatus.SCHEDULED.value
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(16))
    provider_event_id: Mapped[str | None] = mapped_column(String(255))
    join_url: Mapped[str | None] = mapped_column(String(1000))
    outcome: Mapped[str | None] = mapped_column(String(16))
    outcome_note: Mapped[str | None] = mapped_column(String(2000))
    details: Mapped[dict | None] = mapped_column(JSON)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
