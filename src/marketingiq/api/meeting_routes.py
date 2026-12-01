"""Meetings: calendar connection (Google / Microsoft 365), booking settings, meetings, and the
public booking page API."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.errors import ApplicationError
from marketingiq.application.meetings import (
    BookingRequest,
    CalendarService,
    MeetingPlanner,
    MeetingService,
    PublicBookingService,
    ScheduleRequest,
    SignedLinks,
    finish_calendar_connect,
    meeting_output,
    settings_output,
)
from marketingiq.application.tenant import TenantContext
from marketingiq.infrastructure.calendars import build_calendar_registry


class BookingSettingsRequest(BaseModel):
    slug: str = Field(min_length=3, max_length=48)
    enabled: bool = True
    host_name: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    duration_minutes: int = Field(default=30, ge=15, le=120)
    buffer_minutes: int = Field(default=15, ge=0, le=60)
    min_notice_hours: int = Field(default=12, ge=1, le=168)
    horizon_days: int = Field(default=14, ge=3, le=60)
    max_per_day: int = Field(default=4, ge=1, le=12)
    timezone: str = Field(min_length=1, max_length=64)
    weekdays: list[int] = Field(min_length=1, max_length=7)
    day_start: str = Field(pattern=r"^\d\d:\d\d$")
    day_end: str = Field(pattern=r"^\d\d:\d\d$")
    conference: Literal["PROVIDER", "CUSTOM", "NONE"] = "PROVIDER"
    location_url: str | None = Field(default=None, max_length=500)


class ScheduleMeetingRequest(BaseModel):
    start: datetime
    duration_minutes: int = Field(default=30, ge=15, le=180)
    guest_name: str = Field(min_length=1, max_length=160)
    guest_email: str = Field(min_length=3, max_length=320)
    guest_company: str | None = Field(default=None, max_length=160)
    title: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)
    reply_id: str | None = Field(default=None, max_length=36)


class CancelMeetingRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class OutcomeRequest(BaseModel):
    status: Literal["COMPLETED", "NO_SHOW"]
    outcome: Literal["INTERESTED", "PROPOSAL", "NOT_NOW", "LOST"] | None = None
    note: str | None = Field(default=None, max_length=2000)


class PublicBookingBody(BaseModel):
    start: str = Field(min_length=10, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=320)
    company: str | None = Field(default=None, max_length=160)
    note: str | None = Field(default=None, max_length=1000)
    timezone: str | None = Field(default=None, max_length=64)
    ref: str | None = Field(default=None, max_length=1000)
    website: str | None = Field(default=None, max_length=200)


def build_planner(app: FastAPI, db: Session) -> MeetingPlanner:
    registry = getattr(app.state, "calendar_registry", None)
    if registry is None:
        registry = app.state.calendar_registry = build_calendar_registry()
    now_factory = getattr(app.state, "meetings_clock", None)
    return MeetingPlanner(
        db,
        registry,
        TokenCipher(app.state.auth_secret),
        now=now_factory() if now_factory else datetime.now(UTC),
    )


def signed_links(app: FastAPI) -> SignedLinks:
    return SignedLinks(app.state.auth_secret, getattr(app.state, "public_base_url", None))


def register_meeting_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]

    def calendar(context: TenantContext, db: Session) -> CalendarService:
        return CalendarService(db, context, build_planner(app, db), signed_links(app))

    def meetings(context: TenantContext, db: Session) -> MeetingService:
        return MeetingService(db, context, build_planner(app, db))

    # Calendar connection and booking settings ------------------------------------------------

    @app.get(prefix + "/calendar")
    def calendar_status(context: Tenant, db: DB):
        return calendar(context, db).status()

    @app.post(prefix + "/calendar/connect/{provider}")
    def calendar_connect(provider: str, context: Tenant, db: DB):
        return {"url": calendar(context, db).connect_url(provider)}

    @app.delete(prefix + "/calendar", status_code=204, response_class=Response)
    def calendar_disconnect(context: Tenant, db: DB):
        calendar(context, db).disconnect()
        return Response(status_code=204)

    @app.put(prefix + "/booking-settings")
    def save_booking_settings(body: BookingSettingsRequest, context: Tenant, db: DB):
        item = calendar(context, db).save_settings(body.model_dump())
        return settings_output(item, signed_links(app))

    # Meetings ----------------------------------------------------------------------------------

    @app.get(prefix + "/meetings")
    def list_meetings(
        context: Tenant, db: DB, scope: Literal["upcoming", "recent"] = "upcoming"
    ):
        return meetings(context, db).list(scope)

    @app.get(prefix + "/meetings/free-times")
    def free_times(context: Tenant, db: DB):
        return {"slots": meetings(context, db).free_times()}

    @app.post(prefix + "/meetings", status_code=201)
    def schedule_meeting(body: ScheduleMeetingRequest, context: Tenant, db: DB):
        svc = meetings(context, db)
        item = svc.schedule(ScheduleRequest(**body.model_dump()))
        return meeting_output(item, svc.now)

    @app.post(prefix + "/meetings/{meeting_id}/cancel")
    def cancel_meeting(meeting_id: str, body: CancelMeetingRequest, context: Tenant, db: DB):
        svc = meetings(context, db)
        return meeting_output(svc.cancel(meeting_id, body.note), svc.now)

    @app.post(prefix + "/meetings/{meeting_id}/outcome")
    def meeting_outcome(meeting_id: str, body: OutcomeRequest, context: Tenant, db: DB):
        svc = meetings(context, db)
        item = svc.record_outcome(meeting_id, body.status, body.outcome, body.note)
        return meeting_output(item, svc.now)

    # OAuth callback (the signed state identifies the user) ---------------------------------

    @app.get("/api/v1/calendar/oauth/{provider}/callback", include_in_schema=False)
    def calendar_callback(
        provider: str,
        db: DB,
        code: str = "",
        state: str = "",
        error: str = "",
    ):
        if error or not code or not state:
            return RedirectResponse("/app#/meetings/not-connected", status_code=303)
        try:
            finish_calendar_connect(
                db, build_planner(app, db), signed_links(app), provider, code, state
            )
        except ApplicationError as failure:
            reason = str(failure).lower().replace("_", "-")[:60]
            return RedirectResponse(f"/app#/meetings/{reason}", status_code=303)
        return RedirectResponse("/app#/meetings/connected", status_code=303)

    # Public booking page API (no sign-in) -----------------------------------------------------

    @app.get("/api/v1/public/booking/{slug}", include_in_schema=False)
    def public_booking(slug: str, db: DB, r: str | None = None):
        return PublicBookingService(db, build_planner(app, db), signed_links(app)).page(slug, r)

    @app.post("/api/v1/public/booking/{slug}", include_in_schema=False)
    def public_book(slug: str, body: PublicBookingBody, db: DB):
        svc = PublicBookingService(db, build_planner(app, db), signed_links(app))
        return svc.book(slug, BookingRequest(**body.model_dump()))
