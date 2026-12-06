"""Meetings with prospects: calendar connection, free times, booking page, scheduling, outcomes.

- Each user connects their own Google or Microsoft 365 calendar (one at a time).
- Free times are the user's booking hours minus busy times in that calendar and meetings already
  booked here, on working days, after a minimum notice.
- A meeting is created in the user's calendar with a Meet or Teams link (or the user's own
  link); the calendar sends the invitation and reminders to the prospect.
- A meeting with someone we emailed moves that company to Meeting in the pipeline and stops
  follow-ups; the outcome recorded after the meeting moves it on (Proposal or Lost).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.application.errors import ApplicationError, ConflictError, NotFoundError
from marketingiq.application.follow_ups import SendWindow
from marketingiq.application.local_calendar import TIMEZONES, describe
from marketingiq.application.signatures import default_signature
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.engagement import EngagementEventType, OutreachEngagementEvent
from marketingiq.domain.meetings import (
    BookingSettings,
    CalendarConnection,
    CalendarConnectionStatus,
    CalendarProvider,
    ConferenceMode,
    Meeting,
    MeetingOutcome,
    MeetingSource,
    MeetingStatus,
)
from marketingiq.domain.models import (
    AuditLog,
    Company,
    ContactCandidate,
    ContactEmail,
    Organization,
    OrganizationMembership,
    User,
)
from marketingiq.domain.outbound import OutboundSendAttempt, OutboundSendStatus
from marketingiq.domain.pipeline import OpportunityStage, SalesOpportunity
from marketingiq.domain.replies import InboundReply
from marketingiq.infrastructure.calendars import (
    CalendarAuthError,
    CalendarError,
    CalendarRegistry,
    EventRequest,
)

SLOT_STEP_MINUTES = 30
DEFAULT_WEEKDAYS = [6, 0, 1, 2, 3]  # Sunday to Thursday
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,46}[a-z0-9])$")
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,24}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
RESERVED_SLUGS = {"admin", "api", "app", "book", "static", "health", "login"}
MAX_BOOKINGS_PER_PAGE_PER_HOUR = 10
MAX_OPEN_BOOKINGS_PER_GUEST = 2
STATE_PURPOSE = "calendar-connect"
REF_PURPOSE = "booking-ref"


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo((name or "").strip() or "Asia/Riyadh")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Asia/Riyadh")


def _clock(value: str) -> time:
    match = HHMM_RE.match(value or "")
    if not match:
        raise ValueError("Times must look like 09:30")
    return time(int(match.group(1)), int(match.group(2)))


def _country_for(zone_name: str) -> str | None:
    return next((code for code, name in TIMEZONES.items() if name == zone_name), None)


def _overlaps(start: datetime, end: datetime, busy: Iterable[tuple[datetime, datetime]]) -> bool:
    return any(start < b_end and b_start < end for b_start, b_end in busy)


# ---------------------------------------------------------------------------------------------
# Free times
# ---------------------------------------------------------------------------------------------


def free_slots(
    settings: BookingSettings,
    busy: list[tuple[datetime, datetime]],
    now: datetime,
    *,
    booked_per_day: dict[date, int] | None = None,
    limit: int | None = None,
) -> list[datetime]:
    """Start times (UTC) within the booking hours that are free, with buffers and notice."""
    zone = _zone(settings.timezone)
    duration = timedelta(minutes=settings.duration_minutes)
    buffer = timedelta(minutes=settings.buffer_minutes)
    earliest = now + timedelta(hours=settings.min_notice_hours)
    country = _country_for(settings.timezone)
    weekdays = set(settings.weekdays or DEFAULT_WEEKDAYS)
    opening, closing = _clock(settings.day_start), _clock(settings.day_end)
    booked = booked_per_day or {}
    slots: list[datetime] = []
    today = now.astimezone(zone).date()
    for offset in range(settings.horizon_days + 1):
        day = today + timedelta(days=offset)
        if day.weekday() not in weekdays or describe(day, country).holiday:
            continue
        taken = booked.get(day, 0)
        if taken >= settings.max_per_day:
            continue
        moment = datetime.combine(day, opening, tzinfo=zone)
        end_of_day = datetime.combine(day, closing, tzinfo=zone)
        while moment + duration <= end_of_day:
            if moment >= earliest and not _overlaps(
                moment - buffer, moment + duration + buffer, busy
            ):
                slots.append(moment.astimezone(UTC))
                if limit and len(slots) >= limit:
                    return slots
            moment += timedelta(minutes=SLOT_STEP_MINUTES)
    return slots


def spread_slots(slots: list[datetime], count: int, zone: ZoneInfo) -> list[datetime]:
    """Pick times on different days (morning first, then afternoon) for a reply."""
    picked: list[datetime] = []
    seen: set[date] = set()
    for slot in slots:
        day = slot.astimezone(zone).date()
        if day in seen:
            continue
        if picked and len(picked) % 2 == 1 and slot.astimezone(zone).hour < 12:
            # prefer an afternoon time for the second suggestion when there is one that day
            later = next(
                (
                    s
                    for s in slots
                    if s.astimezone(zone).date() == day and s.astimezone(zone).hour >= 13
                ),
                None,
            )
            slot = later or slot
        picked.append(slot)
        seen.add(day)
        if len(picked) == count:
            break
    return picked


# ---------------------------------------------------------------------------------------------
# Signed links (OAuth state and booking references)
# ---------------------------------------------------------------------------------------------


class SignedLinks:
    def __init__(self, secret: str, public_base_url: str | None) -> None:
        self.secret = secret
        self.base_url = (public_base_url or "").rstrip("/")

    def oauth_state(self, organization_id: str, user_id: str, provider: str, now: datetime) -> str:
        return jwt.encode(
            {
                "p": STATE_PURPOSE,
                "o": organization_id,
                "u": user_id,
                "c": provider,
                "n": secrets.token_urlsafe(8),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            self.secret,
            algorithm="HS256",
        )

    def parse_oauth_state(
        self, token: str, now: datetime | None = None
    ) -> tuple[str, str, str]:
        try:
            # Expiry is checked against ``now`` (the planner's clock), not the library's clock.
            data = jwt.decode(
                token, self.secret, algorithms=["HS256"], options={"verify_exp": False}
            )
        except jwt.PyJWTError:
            raise ConflictError("CALENDAR_LINK_EXPIRED") from None
        moment = now or datetime.now(UTC)
        try:
            expires = int(data.get("exp"))
        except (TypeError, ValueError):
            raise ConflictError("CALENDAR_LINK_EXPIRED") from None
        if data.get("p") != STATE_PURPOSE or moment.timestamp() > expires:
            raise ConflictError("CALENDAR_LINK_EXPIRED")
        return str(data["o"]), str(data["u"]), str(data["c"])

    def redirect_uri(self, provider: str) -> str:
        if not self.base_url:
            raise ConflictError("PUBLIC_URL_NOT_SET")
        return f"{self.base_url}/api/v1/calendar/oauth/{provider.lower()}/callback"

    def booking_ref(self, reply_id: str) -> str:
        """Short signed reference for a reply, so a booking is linked to that conversation."""
        return f"{reply_id}.{self._sign(reply_id)}"

    def parse_booking_ref(self, token: str | None) -> str | None:
        reply_id, _, signature = (token or "").partition(".")
        if not reply_id or not signature:
            return None
        return reply_id if hmac.compare_digest(signature, self._sign(reply_id)) else None

    def _sign(self, value: str) -> str:
        digest = hmac.new(
            self.secret.encode("utf-8"), f"{REF_PURPOSE}:{value}".encode(), hashlib.sha256
        ).digest()
        return base64.urlsafe_b64encode(digest[:12]).decode("ascii").rstrip("=")

    def booking_url(self, slug: str, ref: str | None = None) -> str | None:
        if not self.base_url:
            return None
        return f"{self.base_url}/book/{slug}" + (f"?r={ref}" if ref else "")


# ---------------------------------------------------------------------------------------------
# Calendar access shared by every flow
# ---------------------------------------------------------------------------------------------


class MeetingPlanner:
    def __init__(
        self,
        session: Session,
        registry: CalendarRegistry,
        cipher: TokenCipher,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.registry = registry
        self.cipher = cipher
        self.now = now or datetime.now(UTC)

    def connection(self, organization_id: str, user_id: str) -> CalendarConnection | None:
        return self.session.scalar(
            select(CalendarConnection).where(
                CalendarConnection.organization_id == organization_id,
                CalendarConnection.user_id == user_id,
            )
        )

    def settings(self, organization_id: str, user_id: str) -> BookingSettings | None:
        return self.session.scalar(
            select(BookingSettings).where(
                BookingSettings.organization_id == organization_id,
                BookingSettings.user_id == user_id,
            )
        )

    def access_token(self, connection: CalendarConnection) -> str:
        if connection.status != CalendarConnectionStatus.ACTIVE.value:
            raise ConflictError("CALENDAR_RECONNECT_NEEDED")
        client = self.registry.get(connection.provider)
        try:
            expires = _aware(connection.expires_at)
            if expires is None or expires > self.now + timedelta(minutes=2):
                return self.cipher.decrypt(connection.access_token)
            if not connection.refresh_token:
                raise CalendarAuthError("Calendar access expired")
            tokens = client.refresh(self.cipher.decrypt(connection.refresh_token))
        except (CalendarAuthError, TokenCipherError) as error:
            self._needs_reconnect(connection, str(error))
            raise ConflictError("CALENDAR_RECONNECT_NEEDED") from None
        except CalendarError:
            raise ConflictError("CALENDAR_UNAVAILABLE") from None
        connection.access_token = self.cipher.encrypt(tokens.access_token)
        if tokens.refresh_token:
            connection.refresh_token = self.cipher.encrypt(tokens.refresh_token)
        connection.expires_at = tokens.expires_at
        connection.last_error = None
        self.session.flush()
        return tokens.access_token

    def _needs_reconnect(self, connection: CalendarConnection, reason: str) -> None:
        connection.status = CalendarConnectionStatus.NEEDS_RECONNECT.value
        connection.last_error = reason[:200]
        self.session.flush()

    def _call(self, connection: CalendarConnection, action):
        token = self.access_token(connection)
        try:
            result = action(self.registry.get(connection.provider), token)
        except CalendarAuthError as error:
            self._needs_reconnect(connection, str(error))
            raise ConflictError("CALENDAR_RECONNECT_NEEDED") from None
        except CalendarError as error:
            connection.last_error = str(error)[:200]
            self.session.flush()
            raise ConflictError("CALENDAR_UNAVAILABLE") from None
        connection.last_used_at = self.now
        return result

    def _local_meetings(self, settings: BookingSettings, start: datetime, end: datetime):
        return list(
            self.session.scalars(
                select(Meeting).where(
                    Meeting.host_user_id == settings.user_id,
                    Meeting.status == MeetingStatus.SCHEDULED.value,
                    Meeting.start_at < end,
                    Meeting.end_at > start,
                )
            )
        )

    def slots(
        self,
        settings: BookingSettings,
        connection: CalendarConnection,
        *,
        limit: int | None = None,
    ) -> list[datetime]:
        start = self.now
        end = self.now + timedelta(days=settings.horizon_days + 1)
        busy = self._call(connection, lambda client, token: client.busy(token, start, end))
        zone = _zone(settings.timezone)
        booked: dict[date, int] = {}
        for meeting in self._local_meetings(settings, start, end):
            meeting_start = _aware(meeting.start_at)
            meeting_end = _aware(meeting.end_at)
            busy.append((meeting_start, meeting_end))
            day = meeting_start.astimezone(zone).date()
            booked[day] = booked.get(day, 0) + 1
        return free_slots(settings, busy, self.now, booked_per_day=booked, limit=limit)

    def suggestions(self, organization_id: str, user_id: str, count: int = 2) -> list[datetime]:
        """Real free times for a reply; empty when no calendar is connected or it fails."""
        connection = self.connection(organization_id, user_id)
        settings = self.settings(organization_id, user_id)
        if connection is None or settings is None:
            return []
        if connection.status != CalendarConnectionStatus.ACTIVE.value:
            return []
        try:
            slots = self.slots(settings, connection, limit=60)
        except ConflictError:
            return []
        return spread_slots(slots, count, _zone(settings.timezone))

    def create_event(
        self,
        connection: CalendarConnection,
        settings: BookingSettings,
        meeting: Meeting,
        description: str,
    ) -> None:
        conference = settings.conference
        event = EventRequest(
            title=meeting.title,
            description=description,
            start=_aware(meeting.start_at),
            end=_aware(meeting.end_at),
            timezone=settings.timezone,
            attendee_email=meeting.guest_email,
            attendee_name=meeting.guest_name,
            online_meeting=conference == ConferenceMode.PROVIDER.value,
            location=settings.location_url if conference == ConferenceMode.CUSTOM.value else None,
            request_id=meeting.id,
        )
        created = self._call(connection, lambda client, token: client.create_event(token, event))
        meeting.provider = connection.provider
        meeting.provider_event_id = created.event_id
        meeting.join_url = created.join_url

    def cancel_event(self, connection: CalendarConnection, meeting: Meeting, note: str) -> None:
        if not meeting.provider_event_id or meeting.provider != connection.provider:
            return
        event_id = meeting.provider_event_id
        self._call(connection, lambda client, token: client.cancel_event(token, event_id, note))


# ---------------------------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------------------------


def connection_output(item: CalendarConnection | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "provider": item.provider,
        "account_email": item.account_email,
        "status": item.status,
        "last_error": item.last_error,
        "connected_at": item.created_at,
        "last_used_at": item.last_used_at,
    }


def settings_output(item: BookingSettings, links: SignedLinks) -> dict[str, Any]:
    return {
        "slug": item.slug,
        "enabled": item.enabled,
        "host_name": item.host_name,
        "title": item.title,
        "description": item.description,
        "duration_minutes": item.duration_minutes,
        "buffer_minutes": item.buffer_minutes,
        "min_notice_hours": item.min_notice_hours,
        "horizon_days": item.horizon_days,
        "max_per_day": item.max_per_day,
        "timezone": item.timezone,
        "weekdays": list(item.weekdays or DEFAULT_WEEKDAYS),
        "day_start": item.day_start,
        "day_end": item.day_end,
        "conference": item.conference,
        "location_url": item.location_url,
        "booking_url": links.booking_url(item.slug),
    }


def meeting_output(item: Meeting, now: datetime) -> dict[str, Any]:
    start, end = _aware(item.start_at), _aware(item.end_at)
    return {
        "id": item.id,
        "title": item.title,
        "guest_name": item.guest_name,
        "guest_email": item.guest_email,
        "guest_company": item.guest_company,
        "guest_note": item.guest_note,
        "guest_timezone": item.guest_timezone,
        "start_at": start,
        "end_at": end,
        "status": item.status,
        "source": item.source,
        "provider": item.provider,
        "join_url": item.join_url,
        "outcome": item.outcome,
        "outcome_note": item.outcome_note,
        "organization_company_id": item.organization_company_id,
        "inbound_reply_id": item.inbound_reply_id,
        "needs_outcome": item.status == MeetingStatus.SCHEDULED.value and end <= now,
    }


def _audit(
    session: Session,
    organization_id: str,
    actor: str | None,
    action: str,
    meeting: Meeting,
    extra: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            organization_id=organization_id,
            actor_user_id=actor,
            action=action,
            entity_type="meeting",
            entity_id=meeting.id,
            metadata_json={"status": meeting.status, **(extra or {})},
        )
    )


# ---------------------------------------------------------------------------------------------
# Linking a meeting to the outreach (pipeline + stopping follow-ups)
# ---------------------------------------------------------------------------------------------


def _latest_attempt_to(session: Session, organization_id: str, email: str):
    return session.scalar(
        select(OutboundSendAttempt)
        .join(ContactEmail, ContactEmail.id == OutboundSendAttempt.contact_email_id)
        .where(
            OutboundSendAttempt.organization_id == organization_id,
            OutboundSendAttempt.status == OutboundSendStatus.SENT,
            func.lower(ContactEmail.email) == email.strip().lower(),
        )
        .order_by(OutboundSendAttempt.requested_at.desc())
    )


def link_meeting(session: Session, meeting: Meeting, now: datetime) -> None:
    """Tie the meeting to the company we emailed: Meeting stage and follow-ups stop."""
    attempt = None
    if meeting.inbound_reply_id:
        reply = session.get(InboundReply, meeting.inbound_reply_id)
        if reply is not None and reply.organization_id == meeting.organization_id:
            attempt = session.get(OutboundSendAttempt, reply.initial_attempt_id)
    if attempt is None:
        attempt = _latest_attempt_to(session, meeting.organization_id, meeting.guest_email)
    if attempt is None:
        return
    meeting.send_attempt_id = attempt.id
    meeting.organization_company_id = attempt.organization_company_id
    membership = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == meeting.organization_id,
            OrganizationMembership.user_id == meeting.host_user_id,
        )
    )
    if membership is None:
        return
    tenant = TenantContext(meeting.organization_id, meeting.host_user_id, membership.role)
    from marketingiq.application.engagement import OutreachEngagementService
    from marketingiq.application.pipeline import SalesPipelineSyncService

    key = f"meeting-{meeting.id}"[:100]
    with session.begin_nested():
        exists = session.scalar(
            select(OutreachEngagementEvent.id).where(
                OutreachEngagementEvent.organization_id == meeting.organization_id,
                OutreachEngagementEvent.event_key == key,
            )
        )
        if exists is None:
            OutreachEngagementService(session, tenant, now=now).record(
                attempt.organization_company_id,
                attempt.id,
                event_type=EngagementEventType.POSITIVE_REPLY,
                event_key=key,
                reason_code="MEETING_BOOKED",
                occurred_at=now,
            )
        opportunity = SalesPipelineSyncService(session, now=now).ensure_for_sent_attempt(attempt)
        if opportunity is not None:
            _move(session, tenant, opportunity, OpportunityStage.MEETING, "MEETING_BOOKED", now)


def _move(
    session: Session,
    tenant: TenantContext,
    opportunity: SalesOpportunity,
    stage: OpportunityStage,
    reason: str,
    now: datetime,
    note: str | None = None,
) -> None:
    from marketingiq.application.pipeline import (
        STAGE_ORDER,
        TERMINAL_STAGES,
        SalesPipelineService,
    )

    if opportunity.stage in TERMINAL_STAGES:
        return
    if stage != OpportunityStage.LOST and STAGE_ORDER.get(opportunity.stage, 0) >= STAGE_ORDER.get(
        stage, 0
    ):
        return
    SalesPipelineService(session, tenant, now=now).move_stage(
        opportunity.organization_company_id,
        opportunity.id,
        stage,
        note=note,
        reason_code=reason,
    )


# ---------------------------------------------------------------------------------------------
# Signed-in user: calendar connection and booking settings
# ---------------------------------------------------------------------------------------------


class CalendarService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        planner: MeetingPlanner,
        links: SignedLinks,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.planner = planner
        self.links = links
        self.now = planner.now

    def status(self) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        settings = self.ensure_settings()
        configured = self.planner.registry.configured()
        return {
            "providers": configured,
            "public_url_set": bool(self.links.base_url),
            "redirect_uris": {
                provider.lower(): self.links.redirect_uri(provider)
                for provider in configured
                if self.links.base_url
            },
            "connection": connection_output(
                self.planner.connection(self.tenant.organization_id, self.tenant.actor_user_id)
            ),
            "settings": settings_output(settings, self.links),
        }

    def connect_url(self, provider: str) -> str:
        require_permission(self.tenant, Permission.READ)
        try:
            chosen = CalendarProvider(provider.upper())
        except ValueError:
            raise NotFoundError("Unknown calendar") from None
        client = self.planner.registry.get(chosen)
        if not client.configured:
            raise ConflictError("CALENDAR_PROVIDER_NOT_CONFIGURED")
        state = self.links.oauth_state(
            self.tenant.organization_id, self.tenant.actor_user_id, chosen.value, self.now
        )
        return client.authorize_url(state, self.links.redirect_uri(chosen.value))

    def disconnect(self) -> None:
        require_permission(self.tenant, Permission.READ)
        item = self.planner.connection(self.tenant.organization_id, self.tenant.actor_user_id)
        if item is not None:
            self.session.delete(item)
            self.session.flush()

    def ensure_settings(self) -> BookingSettings:
        item = self.planner.settings(self.tenant.organization_id, self.tenant.actor_user_id)
        if item is not None:
            return item
        user = self.session.get(User, self.tenant.actor_user_id)
        signature = default_signature(
            self.session, self.tenant.organization_id, self.tenant.actor_user_id
        )
        local = (user.email.split("@")[0] if user else "meet").lower()
        base = re.sub(r"[^a-z0-9]+", "-", local).strip("-")[:30] or "meet"
        if len(base) < 3:
            base = f"meet-{base}"
        slug = base
        while slug in RESERVED_SLUGS or self._slug_taken(slug):
            slug = f"{base}-{secrets.randbelow(9000) + 1000}"
        window = SendWindow.from_env()
        item = BookingSettings(
            organization_id=self.tenant.organization_id,
            user_id=self.tenant.actor_user_id,
            slug=slug,
            enabled=True,
            host_name=(signature.sender_name if signature else None) or local.title(),
            title="Introductory call",
            duration_minutes=30,
            buffer_minutes=15,
            min_notice_hours=12,
            horizon_days=14,
            max_per_day=4,
            timezone=str(getattr(window.timezone, "key", "Asia/Riyadh")),
            weekdays=sorted(window.weekdays) if window.weekdays else DEFAULT_WEEKDAYS,
            day_start="10:00",
            day_end="16:00",
            conference=ConferenceMode.PROVIDER.value,
        )
        self.session.add(item)
        self.session.flush()
        return item

    def _slug_taken(self, slug: str, mine: str | None = None) -> bool:
        query = select(BookingSettings.id).where(BookingSettings.slug == slug)
        if mine:
            query = query.where(BookingSettings.id != mine)
        return self.session.scalar(query) is not None

    def save_settings(self, values: dict[str, Any]) -> BookingSettings:
        require_permission(self.tenant, Permission.READ)
        item = self.ensure_settings()
        slug = str(values.get("slug") or item.slug).strip().lower()
        if not SLUG_RE.match(slug) or slug in RESERVED_SLUGS:
            raise ConflictError("BOOKING_LINK_INVALID")
        if self._slug_taken(slug, item.id):
            raise ConflictError("BOOKING_LINK_TAKEN")
        zone = str(values.get("timezone") or item.timezone).strip()
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ConflictError("BOOKING_TIMEZONE_INVALID") from None
        start = str(values.get("day_start") or item.day_start)
        end = str(values.get("day_end") or item.day_end)
        try:
            if _clock(start) >= _clock(end):
                raise ConflictError("BOOKING_HOURS_INVALID")
        except ValueError:
            raise ConflictError("BOOKING_HOURS_INVALID") from None
        weekdays = sorted({int(day) for day in values.get("weekdays") or [] if 0 <= int(day) <= 6})
        if not weekdays:
            raise ConflictError("BOOKING_DAYS_REQUIRED")
        conference = str(values.get("conference") or item.conference).upper()
        if conference not in {mode.value for mode in ConferenceMode}:
            raise ConflictError("BOOKING_CONFERENCE_INVALID")
        location = (values.get("location_url") or "").strip() or None
        if conference == ConferenceMode.CUSTOM.value and not (
            location and location.lower().startswith("https://")
        ):
            raise ConflictError("BOOKING_LINK_URL_REQUIRED")
        host = " ".join(str(values.get("host_name") or "").split())[:120]
        title = " ".join(str(values.get("title") or "").split())[:160]
        if not host or not title:
            raise ConflictError("BOOKING_NAME_REQUIRED")
        item.slug = slug
        item.enabled = bool(values.get("enabled", True))
        item.host_name = host
        item.title = title
        item.description = (str(values.get("description") or "").strip()[:1000]) or None
        item.duration_minutes = _bounded(values.get("duration_minutes"), 15, 120, 30)
        item.buffer_minutes = _bounded(values.get("buffer_minutes"), 0, 60, 15)
        item.min_notice_hours = _bounded(values.get("min_notice_hours"), 1, 168, 12)
        item.horizon_days = _bounded(values.get("horizon_days"), 3, 60, 14)
        item.max_per_day = _bounded(values.get("max_per_day"), 1, 12, 4)
        item.timezone = zone
        item.weekdays = weekdays
        item.day_start, item.day_end = start, end
        item.conference = conference
        item.location_url = location if conference == ConferenceMode.CUSTOM.value else None
        self.session.flush()
        return item


def _bounded(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def finish_calendar_connect(
    session: Session,
    planner: MeetingPlanner,
    links: SignedLinks,
    provider: str,
    code: str,
    state: str,
) -> str:
    """OAuth callback: store the user's calendar connection. Returns the organization id."""
    organization_id, user_id, chosen = links.parse_oauth_state(state, planner.now)
    if chosen.lower() != provider.lower():
        raise ConflictError("CALENDAR_LINK_EXPIRED")
    membership = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
        )
    )
    if membership is None:
        raise ConflictError("CALENDAR_LINK_EXPIRED")
    client = planner.registry.get(chosen)
    try:
        tokens = client.exchange(code, links.redirect_uri(chosen))
    except CalendarError:
        raise ConflictError("CALENDAR_CONNECT_FAILED") from None
    if not tokens.refresh_token:
        raise ConflictError("CALENDAR_CONNECT_NO_OFFLINE_ACCESS")
    item = planner.connection(organization_id, user_id)
    if item is None:
        item = CalendarConnection(organization_id=organization_id, user_id=user_id)
        session.add(item)
    item.provider = chosen
    item.account_email = tokens.account_email
    item.access_token = planner.cipher.encrypt(tokens.access_token)
    item.refresh_token = planner.cipher.encrypt(tokens.refresh_token)
    item.expires_at = tokens.expires_at
    item.scopes = (tokens.scopes or "")[:1000] or None
    item.status = CalendarConnectionStatus.ACTIVE.value
    item.last_error = None
    session.flush()
    session.add(
        AuditLog(
            organization_id=organization_id,
            actor_user_id=user_id,
            action="calendar.connected",
            entity_type="calendar_connection",
            entity_id=item.id,
            metadata_json={"provider": chosen},
        )
    )
    return organization_id


# ---------------------------------------------------------------------------------------------
# Signed-in user: meetings
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ScheduleRequest:
    start: datetime
    duration_minutes: int
    guest_name: str
    guest_email: str
    guest_company: str | None = None
    title: str | None = None
    note: str | None = None
    reply_id: str | None = None


def _clean_guest(name: str, email: str, company: str | None) -> tuple[str, str, str | None]:
    clean_name = " ".join((name or "").split())[:160]
    clean_email = (email or "").strip().lower()[:320]
    if not clean_name:
        raise ConflictError("MEETING_GUEST_NAME_REQUIRED")
    if not EMAIL_RE.match(clean_email):
        raise ConflictError("MEETING_GUEST_EMAIL_INVALID")
    return clean_name, clean_email, (" ".join((company or "").split())[:160] or None)


def _description(settings: BookingSettings, meeting: Meeting, organization_name: str | None) -> str:
    lines = []
    if settings.description:
        lines.append(settings.description)
    who = meeting.guest_name + (f" ({meeting.guest_company})" if meeting.guest_company else "")
    lines.append(f"With: {who}")
    if meeting.guest_note:
        lines.append(f"Note from {meeting.guest_name}: {meeting.guest_note}")
    if settings.conference == ConferenceMode.CUSTOM.value and settings.location_url:
        lines.append(f"Join: {settings.location_url}")
    if organization_name:
        lines.append(f"Host: {settings.host_name}, {organization_name}")
    return "\n\n".join(lines)


class MeetingService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        planner: MeetingPlanner,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.planner = planner
        self.now = planner.now

    def list(self, scope: str = "upcoming") -> list[dict[str, Any]]:
        require_permission(self.tenant, Permission.READ)
        query = select(Meeting).where(Meeting.organization_id == self.tenant.organization_id)
        recent = self.now - timedelta(days=90)
        if scope == "upcoming":
            query = query.where(
                Meeting.end_at > self.now - timedelta(hours=12),
                Meeting.status != MeetingStatus.CANCELLED.value,
            ).order_by(Meeting.start_at)
        else:
            query = query.where(Meeting.start_at >= recent).order_by(Meeting.start_at.desc())
        return [meeting_output(item, self.now) for item in self.session.scalars(query.limit(300))]

    def _mine(self) -> tuple[BookingSettings, CalendarConnection]:
        settings = self.planner.settings(self.tenant.organization_id, self.tenant.actor_user_id)
        connection = self.planner.connection(self.tenant.organization_id, self.tenant.actor_user_id)
        if connection is None:
            raise ConflictError("CALENDAR_NOT_CONNECTED")
        if settings is None:
            settings = CalendarService(
                self.session, self.tenant, self.planner, SignedLinks("x" * 32, None)
            ).ensure_settings()
        return settings, connection

    def free_times(self, limit: int = 40) -> list[datetime]:
        require_permission(self.tenant, Permission.READ)
        settings, connection = self._mine()
        return self.planner.slots(settings, connection, limit=limit)

    def schedule(self, request: ScheduleRequest) -> Meeting:
        require_permission(self.tenant, Permission.MANAGE_PIPELINE)
        settings, connection = self._mine()
        name, email, company = _clean_guest(
            request.guest_name, request.guest_email, request.guest_company
        )
        start = _aware(request.start).astimezone(UTC)
        if start <= self.now:
            raise ConflictError("MEETING_TIME_IN_PAST")
        duration = _bounded(request.duration_minutes, 15, 180, settings.duration_minutes)
        reply = None
        if request.reply_id:
            reply = self.session.get(InboundReply, request.reply_id)
            if reply is None or reply.organization_id != self.tenant.organization_id:
                raise NotFoundError("Reply not found")
            if company is None:
                found = self.session.get(Company, reply.company_id)
                company = found.canonical_name if found else None
        meeting = Meeting(
            id=_new_id(),
            organization_id=self.tenant.organization_id,
            host_user_id=self.tenant.actor_user_id,
            inbound_reply_id=reply.id if reply else None,
            title=(" ".join((request.title or "").split())[:200] or _title(settings, company)),
            guest_name=name,
            guest_email=email,
            guest_company=company,
            guest_note=(request.note or "").strip()[:2000] or None,
            start_at=start,
            end_at=start + timedelta(minutes=duration),
            status=MeetingStatus.SCHEDULED.value,
            source=MeetingSource.SCHEDULED_BY_USER.value,
        )
        organization = self.session.get(Organization, self.tenant.organization_id)
        self.planner.create_event(
            connection,
            settings,
            meeting,
            _description(settings, meeting, organization.name if organization else None),
        )
        self.session.add(meeting)
        self.session.flush()
        try:
            link_meeting(self.session, meeting, self.now)
        except ApplicationError:
            pass  # the meeting stands even if the pipeline cannot be updated
        if reply is not None and not reply.outcome:
            reply.outcome = "MEETING_BOOKED"
        _audit(
            self.session,
            self.tenant.organization_id,
            self.tenant.actor_user_id,
            "meeting.scheduled",
            meeting,
        )
        self.session.flush()
        return meeting

    def _get(self, meeting_id: str) -> Meeting:
        item = self.session.scalar(
            select(Meeting).where(
                Meeting.id == meeting_id,
                Meeting.organization_id == self.tenant.organization_id,
            )
        )
        if item is None:
            raise NotFoundError("Meeting not found")
        return item

    def cancel(self, meeting_id: str, note: str | None = None) -> Meeting:
        require_permission(self.tenant, Permission.MANAGE_PIPELINE)
        item = self._get(meeting_id)
        if item.status != MeetingStatus.SCHEDULED.value:
            raise ConflictError("MEETING_NOT_SCHEDULED")
        connection = self.planner.connection(item.organization_id, item.host_user_id)
        if connection is not None and connection.status == CalendarConnectionStatus.ACTIVE.value:
            self.planner.cancel_event(
                connection, item, (note or "This meeting has been cancelled.")[:500]
            )
        item.status = MeetingStatus.CANCELLED.value
        item.cancelled_at = self.now
        item.outcome_note = (note or "").strip()[:2000] or item.outcome_note
        _audit(
            self.session,
            item.organization_id,
            self.tenant.actor_user_id,
            "meeting.cancelled",
            item,
        )
        self.session.flush()
        return item

    def record_outcome(
        self,
        meeting_id: str,
        status: str,
        outcome: str | None,
        note: str | None,
    ) -> Meeting:
        require_permission(self.tenant, Permission.MANAGE_PIPELINE)
        item = self._get(meeting_id)
        if item.status == MeetingStatus.CANCELLED.value:
            raise ConflictError("MEETING_CANCELLED")
        if status not in (MeetingStatus.COMPLETED.value, MeetingStatus.NO_SHOW.value):
            raise ConflictError("MEETING_OUTCOME_INVALID")
        if status == MeetingStatus.COMPLETED.value:
            if outcome not in {value.value for value in MeetingOutcome}:
                raise ConflictError("MEETING_OUTCOME_REQUIRED")
        else:
            outcome = None
        item.status = status
        item.outcome = outcome
        item.outcome_note = (note or "").strip()[:2000] or None
        item.completed_at = self.now
        self.session.flush()
        stage = {
            MeetingOutcome.PROPOSAL.value: OpportunityStage.PROPOSAL,
            MeetingOutcome.LOST.value: OpportunityStage.LOST,
        }.get(outcome or "")
        if stage is not None and item.organization_company_id:
            opportunity = self.session.scalar(
                select(SalesOpportunity)
                .where(
                    SalesOpportunity.organization_id == item.organization_id,
                    SalesOpportunity.organization_company_id == item.organization_company_id,
                )
                .order_by(SalesOpportunity.created_at.desc())
            )
            if opportunity is not None:
                _move(
                    self.session,
                    self.tenant,
                    opportunity,
                    stage,
                    f"MEETING_{outcome}",
                    self.now,
                    note=item.outcome_note,
                )
        _audit(
            self.session,
            item.organization_id,
            self.tenant.actor_user_id,
            "meeting.outcome",
            item,
            {"outcome": outcome},
        )
        self.session.flush()
        return item


def _new_id() -> str:
    from marketingiq.domain.models import new_id

    return new_id()


def _title(settings: BookingSettings, company: str | None) -> str:
    return (f"{settings.title}: {company}" if company else settings.title)[:200]


# ---------------------------------------------------------------------------------------------
# Public booking page (no sign-in)
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BookingRequest:
    start: str
    name: str
    email: str
    company: str | None = None
    note: str | None = None
    timezone: str | None = None
    ref: str | None = None
    website: str | None = None  # left empty by people; bots fill it


class PublicBookingService:
    def __init__(self, session: Session, planner: MeetingPlanner, links: SignedLinks) -> None:
        self.session = session
        self.planner = planner
        self.links = links
        self.now = planner.now

    def _open(self, slug: str) -> tuple[BookingSettings, CalendarConnection]:
        settings = self.session.scalar(
            select(BookingSettings).where(BookingSettings.slug == (slug or "").strip().lower())
        )
        if settings is None or not settings.enabled:
            raise NotFoundError("Booking page not found")
        connection = self.planner.connection(settings.organization_id, settings.user_id)
        if connection is None or connection.status != CalendarConnectionStatus.ACTIVE.value:
            raise ConflictError("BOOKING_UNAVAILABLE")
        member = self.session.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.organization_id == settings.organization_id,
                OrganizationMembership.user_id == settings.user_id,
            )
        )
        if member is None:
            raise NotFoundError("Booking page not found")
        return settings, connection

    def _reply(self, settings: BookingSettings, ref: str | None) -> InboundReply | None:
        reply_id = self.links.parse_booking_ref(ref)
        if not reply_id:
            return None
        reply = self.session.get(InboundReply, reply_id)
        if reply is None or reply.organization_id != settings.organization_id:
            return None
        return reply

    def page(self, slug: str, ref: str | None = None) -> dict[str, Any]:
        settings, connection = self._open(slug)
        try:
            slots = self.planner.slots(settings, connection)
        except ConflictError:
            raise ConflictError("BOOKING_UNAVAILABLE") from None
        organization = self.session.get(Organization, settings.organization_id)
        prefill: dict[str, str | None] = {}
        reply = self._reply(settings, ref)
        if reply is not None:
            contact = self.session.get(ContactCandidate, reply.contact_id)
            company = self.session.get(Company, reply.company_id)
            parts = (contact.first_name, contact.last_name) if contact else ()
            name = " ".join(part for part in parts if part)
            prefill = {
                "name": name or None,
                "email": reply.from_email,
                "company": company.canonical_name if company else None,
            }
        return {
            "host_name": settings.host_name,
            "organization_name": organization.name if organization else None,
            "title": settings.title,
            "description": settings.description,
            "duration_minutes": settings.duration_minutes,
            "timezone": settings.timezone,
            "conference": _conference_label(settings, connection),
            "slots": slots,
            "prefill": prefill,
        }

    def book(self, slug: str, request: BookingRequest) -> dict[str, Any]:
        if request.website:
            raise ConflictError("BOOKING_REJECTED")
        settings, connection = self._open(slug)
        name, email, company = _clean_guest(request.name, request.email, request.company)
        try:
            start = _aware(datetime.fromisoformat(request.start.replace("Z", "+00:00")))
        except (ValueError, AttributeError):
            raise ConflictError("BOOKING_TIME_INVALID") from None
        start = start.astimezone(UTC)
        hour_ago = self.now - timedelta(hours=1)
        recent = self.session.scalar(
            select(func.count(Meeting.id)).where(
                Meeting.host_user_id == settings.user_id,
                Meeting.source == MeetingSource.BOOKING_PAGE.value,
                Meeting.created_at >= hour_ago,
            )
        )
        if (recent or 0) >= MAX_BOOKINGS_PER_PAGE_PER_HOUR:
            raise ConflictError("BOOKING_TRY_LATER")
        open_for_guest = self.session.scalar(
            select(func.count(Meeting.id)).where(
                Meeting.host_user_id == settings.user_id,
                Meeting.guest_email == email,
                Meeting.status == MeetingStatus.SCHEDULED.value,
                Meeting.end_at > self.now,
            )
        )
        if (open_for_guest or 0) >= MAX_OPEN_BOOKINGS_PER_GUEST:
            raise ConflictError("BOOKING_ALREADY_BOOKED")
        try:
            free = self.planner.slots(settings, connection)
        except ConflictError:
            raise ConflictError("BOOKING_UNAVAILABLE") from None
        if start not in free:
            raise ConflictError("BOOKING_TIME_TAKEN")
        guest_zone = (request.timezone or "").strip()[:64]
        try:
            ZoneInfo(guest_zone)
        except (ZoneInfoNotFoundError, ValueError):
            guest_zone = ""
        reply = self._reply(settings, request.ref)
        meeting = Meeting(
            id=_new_id(),
            organization_id=settings.organization_id,
            host_user_id=settings.user_id,
            inbound_reply_id=reply.id if reply else None,
            title=_title(settings, company),
            guest_name=name,
            guest_email=email,
            guest_company=company,
            guest_note=(request.note or "").strip()[:2000] or None,
            guest_timezone=guest_zone or None,
            start_at=start,
            end_at=start + timedelta(minutes=settings.duration_minutes),
            status=MeetingStatus.SCHEDULED.value,
            source=MeetingSource.BOOKING_PAGE.value,
        )
        organization = self.session.get(Organization, settings.organization_id)
        try:
            self.planner.create_event(
                connection,
                settings,
                meeting,
                _description(settings, meeting, organization.name if organization else None),
            )
        except ConflictError:
            raise ConflictError("BOOKING_UNAVAILABLE") from None
        self.session.add(meeting)
        self.session.flush()
        try:
            link_meeting(self.session, meeting, self.now)
        except ApplicationError:
            pass  # the meeting stands even if the pipeline cannot be updated
        if reply is not None and not reply.outcome:
            reply.outcome = "MEETING_BOOKED"
        _audit(self.session, settings.organization_id, None, "meeting.booked", meeting)
        self.session.flush()
        return {
            "title": meeting.title,
            "start_at": meeting.start_at,
            "end_at": meeting.end_at,
            "host_name": settings.host_name,
            "join_url": meeting.join_url,
            "email": email,
        }


def _conference_label(settings: BookingSettings, connection: CalendarConnection) -> str:
    if settings.conference == ConferenceMode.PROVIDER.value:
        return "Google Meet" if connection.provider == "GOOGLE" else "Microsoft Teams"
    if settings.conference == ConferenceMode.CUSTOM.value:
        return "Video call"
    return "Call details in the invitation"
