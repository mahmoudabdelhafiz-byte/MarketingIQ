"""Meetings: free times, calendar connection, booking page, pipeline links, provider clients."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from test_follow_ups import sent_email
from test_outbound import FakeSender

from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.application.errors import ConflictError
from marketingiq.application.meetings import (
    BookingRequest,
    CalendarService,
    MeetingPlanner,
    MeetingService,
    PublicBookingService,
    ScheduleRequest,
    SignedLinks,
    finish_calendar_connect,
    free_slots,
    spread_slots,
)
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.engagement import EngagementEventType, OutreachEngagementEvent
from marketingiq.domain.meetings import (
    BookingSettings,
    CalendarConnection,
    CalendarProvider,
    Meeting,
)
from marketingiq.domain.models import MembershipRole
from marketingiq.domain.pipeline import OpportunityStage, SalesOpportunity
from marketingiq.infrastructure.calendars import (
    CalendarAuthError,
    CalendarRegistry,
    CreatedEvent,
    EventRequest,
    GoogleCalendarClient,
    MicrosoftCalendarClient,
    TokenSet,
)

SECRET = "a-secure-test-secret-that-is-long-enough"
NOW = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)  # Sunday 08:00 in Riyadh
MONDAY_10_RIYADH = datetime(2026, 12, 7, 7, 0, tzinfo=UTC)
GUEST = "ava.one@example.test"  # the contact we emailed in the seeded campaign


class FakeCalendar:
    provider = CalendarProvider.GOOGLE
    configured = True

    def __init__(self, busy=()):
        self.busy_times = list(busy)
        self.created: list[EventRequest] = []
        self.cancelled: list[str] = []
        self.refreshed = 0
        self.fail_auth = False

    def authorize_url(self, state, redirect_uri):
        return f"https://accounts.example/auth?state={state}&redirect_uri={redirect_uri}"

    def exchange(self, code, redirect_uri):
        assert code == "code-1"
        return TokenSet("access-1", "refresh-1", NOW + timedelta(hours=1), "s", "host@example.test")

    def refresh(self, refresh_token):
        if self.fail_auth:
            raise CalendarAuthError("Google Calendar access has expired")
        self.refreshed += 1
        return TokenSet("access-2", None, NOW + timedelta(hours=1), "s")

    def busy(self, token, start, end):
        return list(self.busy_times)

    def create_event(self, token, event):
        self.created.append(event)
        return CreatedEvent(f"evt-{len(self.created)}", "https://meet.google.com/abc-defg-hij")

    def cancel_event(self, token, event_id, message):
        self.cancelled.append(event_id)


def setup(session, busy=()):
    seeded, _draft, attempt = sent_email(session, FakeSender())
    fake = FakeCalendar(busy)
    planner = MeetingPlanner(session, CalendarRegistry([fake]), TokenCipher(SECRET), now=NOW)
    links = SignedLinks(SECRET, "https://miq.example")
    tenant = TenantContext(
        seeded["organization"].id, seeded["user"].id, MembershipRole.MARKETING_USER
    )
    calendar = CalendarService(session, tenant, planner, links)
    state = links.oauth_state(tenant.organization_id, tenant.actor_user_id, "GOOGLE", NOW)
    finish_calendar_connect(session, planner, links, "google", "code-1", state)
    settings = calendar.ensure_settings()
    return {
        "seeded": seeded,
        "attempt": attempt,
        "fake": fake,
        "planner": planner,
        "links": links,
        "tenant": tenant,
        "calendar": calendar,
        "settings": settings,
        "public": PublicBookingService(session, planner, links),
        "meetings": MeetingService(session, tenant, planner),
    }


def settings_for(**values) -> BookingSettings:
    base = dict(
        slug="sara",
        timezone="Asia/Riyadh",
        weekdays=[6, 0, 1, 2, 3],
        day_start="10:00",
        day_end="16:00",
        duration_minutes=30,
        buffer_minutes=15,
        min_notice_hours=12,
        horizon_days=14,
        max_per_day=4,
    )
    base.update(values)
    return BookingSettings(**base)


# Free times ------------------------------------------------------------------------------------


def test_free_times_respect_hours_notice_weekend_and_buffers():
    busy = [(MONDAY_10_RIYADH, MONDAY_10_RIYADH + timedelta(hours=1))]  # 10:00-11:00 Riyadh
    slots = free_slots(settings_for(), busy, NOW)
    first_day = [s for s in slots if s.date() == MONDAY_10_RIYADH.date()]
    # 10:00 and 10:30 are busy; 11:00 is inside the 15-minute gap; 15:30 is the last start.
    assert first_day[0] == MONDAY_10_RIYADH + timedelta(minutes=90)
    assert first_day[-1] == MONDAY_10_RIYADH + timedelta(hours=5, minutes=30)
    # Nothing on Sunday (12 hours' notice) or on Friday/Saturday.
    assert all(s >= NOW + timedelta(hours=12) for s in slots)
    assert all(s.astimezone(UTC).weekday() not in (4, 5) for s in slots)


def test_full_days_are_skipped_and_suggestions_are_on_different_days():
    settings = settings_for(max_per_day=1)
    slots = free_slots(settings, [], NOW, booked_per_day={MONDAY_10_RIYADH.date(): 1})
    assert slots[0].date() == (MONDAY_10_RIYADH + timedelta(days=1)).date()
    picked = spread_slots(free_slots(settings_for(), [], NOW), 2, settings_for_zone())
    assert len(picked) == 2 and picked[0].date() != picked[1].date()
    assert picked[1].astimezone(settings_for_zone()).hour >= 13


def settings_for_zone():
    from zoneinfo import ZoneInfo

    return ZoneInfo("Asia/Riyadh")


# Signed links and token storage ---------------------------------------------------------------


def test_signed_links_reject_tampering():
    links = SignedLinks(SECRET, "https://miq.example/")
    ref = links.booking_ref("reply-123")
    assert links.parse_booking_ref(ref) == "reply-123"
    assert links.parse_booking_ref("reply-999." + ref.split(".")[1]) is None
    assert links.booking_url("sara", ref) == f"https://miq.example/book/sara?r={ref}"
    state = links.oauth_state("org", "user", "GOOGLE", datetime.now(UTC))
    assert links.parse_oauth_state(state) == ("org", "user", "GOOGLE")
    with pytest.raises(ConflictError, match="CALENDAR_LINK_EXPIRED"):
        SignedLinks("another-secret-that-is-long-enough-too", None).parse_oauth_state(state)
    assert links.redirect_uri("GOOGLE") == (
        "https://miq.example/api/v1/calendar/oauth/google/callback"
    )


def test_tokens_are_encrypted_at_rest(session):
    ctx = setup(session)
    connection = session.scalar(select(CalendarConnection))
    assert connection.account_email == "host@example.test"
    assert "access-1" not in connection.access_token and "refresh-1" not in connection.refresh_token
    assert TokenCipher(SECRET).decrypt(connection.refresh_token) == "refresh-1"
    with pytest.raises(TokenCipherError):
        TokenCipher("another-secret-that-is-long-enough-too").decrypt(connection.access_token)
    assert ctx["calendar"].status()["connection"]["provider"] == "GOOGLE"


def test_expired_access_is_renewed_or_marked_for_reconnect(session):
    ctx = setup(session)
    connection = session.scalar(select(CalendarConnection))
    connection.expires_at = NOW - timedelta(minutes=1)
    assert ctx["planner"].access_token(connection) == "access-2"
    assert TokenCipher(SECRET).decrypt(connection.refresh_token) == "refresh-1"  # kept
    connection.expires_at = NOW - timedelta(minutes=1)
    ctx["fake"].fail_auth = True
    with pytest.raises(ConflictError, match="CALENDAR_RECONNECT_NEEDED"):
        ctx["planner"].access_token(connection)
    assert connection.status == "NEEDS_RECONNECT"
    assert ctx["planner"].suggestions(connection.organization_id, connection.user_id) == []


# Booking page ----------------------------------------------------------------------------------


def test_booking_creates_calendar_event_and_moves_pipeline(session):
    busy = [(MONDAY_10_RIYADH, MONDAY_10_RIYADH + timedelta(hours=1))]
    ctx = setup(session, busy)
    slug = ctx["settings"].slug
    page = ctx["public"].page(slug)
    assert page["conference"] == "Google Meet" and page["duration_minutes"] == 30
    first = page["slots"][0]
    assert first == MONDAY_10_RIYADH + timedelta(minutes=90)

    result = ctx["public"].book(
        slug,
        BookingRequest(
            start=first.isoformat(),
            name="Ava One",
            email="Ava.One@Example.test",
            company="Acme Logistics",
            note="Interested in the pilot",
            timezone="Africa/Cairo",
        ),
    )
    assert result["join_url"] == "https://meet.google.com/abc-defg-hij"
    event = ctx["fake"].created[0]
    assert event.attendee_email == GUEST and event.online_meeting
    assert "Interested in the pilot" in event.description

    meeting = session.scalar(select(Meeting))
    assert meeting.organization_company_id == ctx["seeded"]["relationship"].id
    assert meeting.guest_timezone == "Africa/Cairo" and meeting.provider_event_id == "evt-1"
    opportunity = session.scalar(
        select(SalesOpportunity).where(SalesOpportunity.send_attempt_id == ctx["attempt"].id)
    )
    assert opportunity.stage == OpportunityStage.MEETING
    events = session.scalars(
        select(OutreachEngagementEvent).where(
            OutreachEngagementEvent.send_attempt_id == ctx["attempt"].id
        )
    )
    assert EngagementEventType.POSITIVE_REPLY in {item.event_type for item in events}

    # The time is no longer offered and cannot be booked again.
    assert first not in ctx["public"].page(slug)["slots"]
    with pytest.raises(ConflictError, match="BOOKING_TIME_TAKEN"):
        ctx["public"].book(
            slug, BookingRequest(start=first.isoformat(), name="Other", email="o@other.test")
        )


def test_booking_rejects_bots_bad_emails_and_unknown_pages(session):
    ctx = setup(session)
    slug = ctx["settings"].slug
    start = ctx["public"].page(slug)["slots"][0].isoformat()
    with pytest.raises(ConflictError, match="BOOKING_REJECTED"):
        ctx["public"].book(
            slug, BookingRequest(start=start, name="Bot", email="b@x.test", website="spam")
        )
    with pytest.raises(ConflictError, match="MEETING_GUEST_EMAIL_INVALID"):
        ctx["public"].book(slug, BookingRequest(start=start, name="Ava", email="not-an-email"))
    from marketingiq.application.errors import NotFoundError

    with pytest.raises(NotFoundError):
        ctx["public"].page("no-such-page")
    ctx["settings"].enabled = False
    with pytest.raises(NotFoundError):
        ctx["public"].page(slug)


def test_booking_page_is_unavailable_without_an_active_calendar(session):
    ctx = setup(session)
    session.scalar(select(CalendarConnection)).status = "NEEDS_RECONNECT"
    with pytest.raises(ConflictError, match="BOOKING_UNAVAILABLE"):
        ctx["public"].page(ctx["settings"].slug)


def test_settings_validation_and_unique_links(session):
    ctx = setup(session)
    values = {
        "slug": "sara-ali",
        "host_name": "Sara Ali",
        "title": "Intro call",
        "timezone": "Africa/Cairo",
        "weekdays": [6, 0, 1, 2, 3],
        "day_start": "09:00",
        "day_end": "13:00",
        "conference": "CUSTOM",
        "location_url": "https://zoom.us/j/123",
        "duration_minutes": 45,
    }
    saved = ctx["calendar"].save_settings(values)
    assert saved.slug == "sara-ali" and saved.duration_minutes == 45
    with pytest.raises(ConflictError, match="BOOKING_LINK_URL_REQUIRED"):
        ctx["calendar"].save_settings({**values, "location_url": "http://zoom.us"})
    with pytest.raises(ConflictError, match="BOOKING_HOURS_INVALID"):
        ctx["calendar"].save_settings({**values, "day_end": "08:00"})
    with pytest.raises(ConflictError, match="BOOKING_LINK_INVALID"):
        ctx["calendar"].save_settings({**values, "slug": "api"})


# Scheduling, outcomes and cancelling ------------------------------------------------------------


def test_scheduled_meeting_outcome_moves_pipeline_to_proposal(session):
    ctx = setup(session)
    meeting = ctx["meetings"].schedule(
        ScheduleRequest(
            start=MONDAY_10_RIYADH + timedelta(hours=3),
            duration_minutes=45,
            guest_name="Ava One",
            guest_email=GUEST,
        )
    )
    assert meeting.end_at - meeting.start_at == timedelta(minutes=45)
    assert meeting.title.startswith("Introductory call")
    ctx["meetings"].record_outcome(meeting.id, "COMPLETED", "PROPOSAL", "Send pricing")
    opportunity = session.scalar(
        select(SalesOpportunity).where(SalesOpportunity.send_attempt_id == ctx["attempt"].id)
    )
    assert opportunity.stage == OpportunityStage.PROPOSAL
    with pytest.raises(ConflictError, match="MEETING_OUTCOME_REQUIRED"):
        ctx["meetings"].record_outcome(meeting.id, "COMPLETED", None, None)


def test_cancel_removes_the_calendar_event(session):
    ctx = setup(session)
    meeting = ctx["meetings"].schedule(
        ScheduleRequest(
            start=MONDAY_10_RIYADH,
            duration_minutes=30,
            guest_name="Someone",
            guest_email="someone@else.test",
        )
    )
    assert meeting.organization_company_id is None  # never emailed: no pipeline link
    ctx["meetings"].cancel(meeting.id)
    assert ctx["fake"].cancelled == ["evt-1"] and meeting.status == "CANCELLED"
    assert ctx["meetings"].list() == []
    with pytest.raises(ConflictError, match="MEETING_TIME_IN_PAST"):
        ctx["meetings"].schedule(
            ScheduleRequest(
                start=NOW - timedelta(hours=1),
                duration_minutes=30,
                guest_name="Late",
                guest_email="late@x.test",
            )
        )


def test_read_only_members_cannot_schedule(session):
    ctx = setup(session)
    reader = TenantContext(
        ctx["tenant"].organization_id, ctx["tenant"].actor_user_id, MembershipRole.READ_ONLY
    )
    from marketingiq.application.errors import AuthorizationError

    with pytest.raises(AuthorizationError):
        MeetingService(session, reader, ctx["planner"]).schedule(
            ScheduleRequest(
                start=MONDAY_10_RIYADH, duration_minutes=30, guest_name="A", guest_email=GUEST
            )
        )


def test_reply_suggestion_uses_calendar_times_and_personal_link(session):
    from test_replies import ALWAYS_OPEN, captured
    from test_replies import NOW as REPLY_NOW

    from marketingiq.application.outbound import OutboundSenderRegistry
    from marketingiq.application.replies import ReplyAssistantService

    sender, seeded, _attempt, reply = captured(session)
    slot = "2026-11-17T08:30:00+00:00"
    service = ReplyAssistantService(
        session,
        TenantContext(seeded["organization"].id, seeded["user"].id, MembershipRole.MARKETING_USER),
        OutboundSenderRegistry([sender]),
        now=REPLY_NOW,
        window=ALWAYS_OPEN,
        meeting_times=lambda item: ([slot], f"https://miq.example/book/sara?r={item.id}.sig"),
    )
    item = service.suggest(reply.id)
    assert item.suggested_slots == [slot]
    assert f"https://miq.example/book/sara?r={reply.id}.sig" in item.suggested_body


# Provider clients ------------------------------------------------------------------------------


def _client_factory(handler):
    transport = httpx.MockTransport(handler)
    return lambda: httpx.Client(transport=transport)


def test_google_client_reads_busy_times_and_creates_meet_events():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/freeBusy"):
            return httpx.Response(
                200,
                json={
                    "calendars": {
                        "primary": {
                            "busy": [
                                {"start": "2026-12-07T07:00:00Z", "end": "2026-12-07T08:00:00Z"}
                            ]
                        }
                    }
                },
            )
        if request.url.path.endswith("/events"):
            assert request.url.params["conferenceDataVersion"] == "1"
            assert request.url.params["sendUpdates"] == "all"
            body = json.loads(request.content)
            assert body["attendees"][0]["email"] == GUEST
            assert body["conferenceData"]["createRequest"]["requestId"] == "m-1"
            return httpx.Response(200, json={"id": "e1", "hangoutLink": "https://meet.google.com/x"})
        if request.url.path.endswith("/token"):
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(404)

    client = GoogleCalendarClient("id", "secret", _client_factory(handler))
    url = client.authorize_url("state-1", "https://miq.example/cb")
    assert "access_type=offline" in url and "calendar.freebusy" in url and "state=state-1" in url
    busy = client.busy("tok", NOW, NOW + timedelta(days=2))
    assert busy == [(MONDAY_10_RIYADH, MONDAY_10_RIYADH + timedelta(hours=1))]
    created = client.create_event(
        "tok",
        EventRequest(
            title="Intro",
            description="d",
            start=MONDAY_10_RIYADH,
            end=MONDAY_10_RIYADH + timedelta(minutes=30),
            timezone="Asia/Riyadh",
            attendee_email=GUEST,
            attendee_name="Ava",
            online_meeting=True,
            location=None,
            request_id="m-1",
        ),
    )
    assert created == CreatedEvent("e1", "https://meet.google.com/x")
    assert all(r.headers.get("authorization") == "Bearer tok" for r in seen)
    with pytest.raises(CalendarAuthError):
        client.refresh("old")
    assert not GoogleCalendarClient("", "", None).configured


def test_microsoft_client_skips_free_items_and_falls_back_without_teams():
    posts = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/calendarView"):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "start": {"dateTime": "2026-12-07T07:00:00.0000000"},
                            "end": {"dateTime": "2026-12-07T08:00:00.0000000"},
                            "showAs": "busy",
                        },
                        {
                            "start": {"dateTime": "2026-12-07T09:00:00.0000000"},
                            "end": {"dateTime": "2026-12-07T10:00:00.0000000"},
                            "showAs": "free",
                        },
                    ]
                },
            )
        if request.url.path.endswith("/me/events"):
            body = json.loads(request.content)
            posts.append(body)
            if body.get("isOnlineMeeting"):
                return httpx.Response(400, json={"error": {"code": "OnlineMeetingNotSupported"}})
            return httpx.Response(201, json={"id": "ms-1"})
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
        if request.url.path.endswith("/me"):
            return httpx.Response(200, json={"userPrincipalName": "sara@contoso.test"})
        return httpx.Response(404)

    client = MicrosoftCalendarClient("id", "secret", "common", _client_factory(handler))
    assert client.busy("tok", NOW, NOW + timedelta(days=2)) == [
        (MONDAY_10_RIYADH, MONDAY_10_RIYADH + timedelta(hours=1))
    ]
    created = client.create_event(
        "tok",
        EventRequest(
            title="Intro",
            description="d",
            start=MONDAY_10_RIYADH,
            end=MONDAY_10_RIYADH + timedelta(minutes=30),
            timezone="Asia/Riyadh",
            attendee_email=GUEST,
            attendee_name="Ava",
            online_meeting=True,
            location=None,
            request_id="m-1",
        ),
    )
    assert created.event_id == "ms-1" and created.join_url is None
    assert posts[0]["onlineMeetingProvider"] == "teamsForBusiness" and len(posts) == 2
    tokens = client.exchange("code", "https://miq.example/cb")
    assert tokens.account_email == "sara@contoso.test" and tokens.refresh_token is None
