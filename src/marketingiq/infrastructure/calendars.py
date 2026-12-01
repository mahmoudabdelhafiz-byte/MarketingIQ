"""Google Calendar and Microsoft 365 (Outlook) calendar clients.

The platform registers one OAuth app with each provider; every user then connects their own
calendar through it. Settings (cPanel environment):

- GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET
- MICROSOFT_OAUTH_CLIENT_ID, MICROSOFT_OAUTH_CLIENT_SECRET, MICROSOFT_OAUTH_TENANT (default
  "common": any work, school or personal Microsoft account)

Scopes are the minimum needed: read busy times and create or cancel the user's own events.
Provider responses never include tokens in error messages.
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from marketingiq.domain.meetings import CalendarProvider

TIMEOUT = 20.0


class CalendarError(RuntimeError):
    """A calendar request failed; the message is safe to show."""

    category = "CALENDAR_ERROR"


class CalendarAuthError(CalendarError):
    """Access was withdrawn or has expired: the user needs to reconnect."""

    category = "CALENDAR_RECONNECT"


class CalendarNotConfigured(CalendarError):
    category = "CALENDAR_NOT_CONFIGURED"


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: str | None
    account_email: str | None = None


@dataclass(frozen=True)
class EventRequest:
    title: str
    description: str
    start: datetime
    end: datetime
    timezone: str
    attendee_email: str
    attendee_name: str
    online_meeting: bool  # create a Meet / Teams link
    location: str | None
    request_id: str  # idempotency for the conference link


@dataclass(frozen=True)
class CreatedEvent:
    event_id: str
    join_url: str | None


class CalendarClient(Protocol):
    provider: CalendarProvider

    @property
    def configured(self) -> bool: ...

    def authorize_url(self, state: str, redirect_uri: str) -> str: ...

    def exchange(self, code: str, redirect_uri: str) -> TokenSet: ...

    def refresh(self, refresh_token: str) -> TokenSet: ...

    def busy(self, access_token: str, start: datetime, end: datetime) -> list[tuple]: ...

    def create_event(self, access_token: str, event: EventRequest) -> CreatedEvent: ...

    def cancel_event(self, access_token: str, event_id: str, message: str) -> None: ...


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if "." in text:  # Microsoft sends 7 fractional digits
        head, _, tail = text.partition(".")
        digits = "".join(ch for ch in tail if ch.isdigit())
        rest = tail[len(digits) :]
        text = f"{head}.{digits[:6]}{rest}"
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _email_from_id_token(id_token: str | None) -> str | None:
    """Read the email claim from an ID token received directly from the provider over TLS."""
    if not id_token or id_token.count(".") != 2:
        return None
    payload = id_token.split(".")[1]
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    email = data.get("email") or data.get("preferred_username") or data.get("upn")
    return str(email)[:320] if email else None


class _HttpClient:
    name = "Calendar"

    def __init__(self, client_factory: Callable[[], httpx.Client] | None = None) -> None:
        self._client_factory = client_factory or (lambda: httpx.Client(timeout=TIMEOUT))

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            with self._client_factory() as client:
                response = client.request(method, url, timeout=TIMEOUT, **kwargs)
        except httpx.TimeoutException:
            raise CalendarError(f"{self.name} did not answer in time") from None
        except httpx.HTTPError as error:
            raise CalendarError(f"{self.name} request failed ({type(error).__name__})") from None
        return response

    def _json(self, response: httpx.Response, action: str) -> dict[str, Any]:
        if response.status_code in (401, 403):
            raise CalendarAuthError(f"{self.name} refused access; reconnect the calendar")
        if response.status_code == 400 and "invalid_grant" in response.text[:500]:
            raise CalendarAuthError(f"{self.name} access has expired; reconnect the calendar")
        if response.status_code >= 400:
            raise CalendarError(f"{self.name} could not {action} (HTTP {response.status_code})")
        if response.status_code == 204 or not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError:
            raise CalendarError(f"{self.name} returned an invalid response") from None
        if not isinstance(payload, dict):
            raise CalendarError(f"{self.name} returned an invalid response")
        return payload

    def _tokens(self, payload: dict[str, Any], keep_refresh: str | None = None) -> TokenSet:
        access = payload.get("access_token")
        if not access:
            raise CalendarError(f"{self.name} did not return an access token")
        expires_in = payload.get("expires_in")
        expires_at = (
            datetime.now(UTC) + timedelta(seconds=int(expires_in) - 60)
            if str(expires_in or "").isdigit()
            else None
        )
        return TokenSet(
            access_token=str(access),
            refresh_token=payload.get("refresh_token") or keep_refresh,
            expires_at=expires_at,
            scopes=(payload.get("scope") or None),
            account_email=_email_from_id_token(payload.get("id_token")),
        )


class GoogleCalendarClient(_HttpClient):
    provider = CalendarProvider.GOOGLE
    name = "Google Calendar"
    AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    API = "https://www.googleapis.com/calendar/v3"
    SCOPES = (
        "openid email "
        "https://www.googleapis.com/auth/calendar.events "
        "https://www.googleapis.com/auth/calendar.freebusy"
    )

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        super().__init__(client_factory)
        self.client_id = (client_id or os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
        self.client_secret = (
            client_secret or os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET") or ""
        ).strip()

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        if not self.configured:
            raise CalendarNotConfigured("Google calendar connection is not set up")
        query = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": self.SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
        return f"{self.AUTH_URL}?{urlencode(query)}"

    def exchange(self, code: str, redirect_uri: str) -> TokenSet:
        response = self._request(
            "POST",
            self.TOKEN_URL,
            data={
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        return self._tokens(self._json(response, "connect the calendar"))

    def refresh(self, refresh_token: str) -> TokenSet:
        response = self._request(
            "POST",
            self.TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
            },
        )
        return self._tokens(self._json(response, "renew access"), keep_refresh=refresh_token)

    def busy(self, access_token: str, start: datetime, end: datetime) -> list[tuple]:
        response = self._request(
            "POST",
            f"{self.API}/freeBusy",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"timeMin": _iso(start), "timeMax": _iso(end), "items": [{"id": "primary"}]},
        )
        payload = self._json(response, "read free times")
        calendar = (payload.get("calendars") or {}).get("primary") or {}
        if calendar.get("errors"):
            raise CalendarError("Google Calendar could not read free times")
        return [
            (_parse_time(item["start"]), _parse_time(item["end"]))
            for item in calendar.get("busy") or []
            if item.get("start") and item.get("end")
        ]

    def create_event(self, access_token: str, event: EventRequest) -> CreatedEvent:
        body: dict[str, Any] = {
            "summary": event.title,
            "description": event.description,
            "start": {"dateTime": event.start.isoformat(), "timeZone": event.timezone},
            "end": {"dateTime": event.end.isoformat(), "timeZone": event.timezone},
            "attendees": [{"email": event.attendee_email, "displayName": event.attendee_name}],
            "reminders": {"useDefault": True},
        }
        if event.location:
            body["location"] = event.location
        params = {"sendUpdates": "all"}
        if event.online_meeting:
            body["conferenceData"] = {
                "createRequest": {
                    "requestId": event.request_id,
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            }
            params["conferenceDataVersion"] = "1"
        response = self._request(
            "POST",
            f"{self.API}/calendars/primary/events",
            headers={"Authorization": f"Bearer {access_token}"},
            params=params,
            json=body,
        )
        payload = self._json(response, "create the meeting")
        join = payload.get("hangoutLink")
        if not join:
            for point in (payload.get("conferenceData") or {}).get("entryPoints") or []:
                if point.get("entryPointType") == "video":
                    join = point.get("uri")
                    break
        if not payload.get("id"):
            raise CalendarError("Google Calendar did not return the meeting")
        return CreatedEvent(str(payload["id"]), join or event.location)

    def cancel_event(self, access_token: str, event_id: str, message: str) -> None:
        response = self._request(
            "DELETE",
            f"{self.API}/calendars/primary/events/{event_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"sendUpdates": "all"},
        )
        if response.status_code in (404, 410):
            return
        self._json(response, "cancel the meeting")


class MicrosoftCalendarClient(_HttpClient):
    provider = CalendarProvider.MICROSOFT
    name = "Microsoft 365"
    GRAPH = "https://graph.microsoft.com/v1.0"
    SCOPES = "openid email offline_access User.Read Calendars.ReadWrite"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        tenant: str | None = None,
        client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        super().__init__(client_factory)
        self.client_id = (client_id or os.environ.get("MICROSOFT_OAUTH_CLIENT_ID") or "").strip()
        self.client_secret = (
            client_secret or os.environ.get("MICROSOFT_OAUTH_CLIENT_SECRET") or ""
        ).strip()
        self.tenant = (tenant or os.environ.get("MICROSOFT_OAUTH_TENANT") or "common").strip()
        base = f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0"
        self.auth_url = f"{base}/authorize"
        self.token_url = f"{base}/token"

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        if not self.configured:
            raise CalendarNotConfigured("Microsoft 365 calendar connection is not set up")
        query = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "response_mode": "query",
            "scope": self.SCOPES,
            "prompt": "select_account",
            "state": state,
        }
        return f"{self.auth_url}?{urlencode(query)}"

    def _token_request(self, data: dict[str, str], action: str, keep: str | None = None):
        response = self._request(
            "POST",
            self.token_url,
            data={
                **data,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": self.SCOPES,
            },
        )
        return self._tokens(self._json(response, action), keep_refresh=keep)

    def exchange(self, code: str, redirect_uri: str) -> TokenSet:
        tokens = self._token_request(
            {"code": code, "redirect_uri": redirect_uri, "grant_type": "authorization_code"},
            "connect the calendar",
        )
        if tokens.account_email:
            return tokens
        me = self._json(
            self._request(
                "GET",
                f"{self.GRAPH}/me",
                headers={"Authorization": f"Bearer {tokens.access_token}"},
                params={"$select": "mail,userPrincipalName"},
            ),
            "read the account",
        )
        email = me.get("mail") or me.get("userPrincipalName")
        return TokenSet(
            tokens.access_token,
            tokens.refresh_token,
            tokens.expires_at,
            tokens.scopes,
            str(email)[:320] if email else None,
        )

    def refresh(self, refresh_token: str) -> TokenSet:
        return self._token_request(
            {"refresh_token": refresh_token, "grant_type": "refresh_token"},
            "renew access",
            keep=refresh_token,
        )

    def busy(self, access_token: str, start: datetime, end: datetime) -> list[tuple]:
        busy: list[tuple] = []
        url: str | None = f"{self.GRAPH}/me/calendarView"
        params: dict[str, str] | None = {
            "startDateTime": _iso(start),
            "endDateTime": _iso(end),
            "$select": "start,end,showAs,isCancelled",
            "$top": "200",
        }
        for _ in range(10):  # follow paging, bounded
            if url is None:
                break
            response = self._request(
                "GET",
                url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Prefer": 'outlook.timezone="UTC"',
                },
                params=params,
            )
            payload = self._json(response, "read free times")
            for item in payload.get("value") or []:
                if item.get("isCancelled") or item.get("showAs") in ("free", "workingElsewhere"):
                    continue
                start_at = (item.get("start") or {}).get("dateTime")
                end_at = (item.get("end") or {}).get("dateTime")
                if start_at and end_at:
                    busy.append((_parse_time(start_at), _parse_time(end_at)))
            url = payload.get("@odata.nextLink")
            params = None
        return busy

    def create_event(self, access_token: str, event: EventRequest) -> CreatedEvent:
        body: dict[str, Any] = {
            "subject": event.title,
            "body": {"contentType": "text", "content": event.description},
            "start": {
                "dateTime": event.start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": "UTC",
            },
            "end": {
                "dateTime": event.end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": "UTC",
            },
            "attendees": [
                {
                    "emailAddress": {"address": event.attendee_email, "name": event.attendee_name},
                    "type": "required",
                }
            ],
            "transactionId": event.request_id,
        }
        if event.location:
            body["location"] = {"displayName": event.location}
        if event.online_meeting:
            body["isOnlineMeeting"] = True
            body["onlineMeetingProvider"] = "teamsForBusiness"
        response = self._request(
            "POST",
            f"{self.GRAPH}/me/events",
            headers={"Authorization": f"Bearer {access_token}"},
            json=body,
        )
        if response.status_code == 400 and event.online_meeting:
            # Personal Microsoft accounts cannot create Teams meetings; create it without.
            body.pop("isOnlineMeeting", None)
            body.pop("onlineMeetingProvider", None)
            response = self._request(
                "POST",
                f"{self.GRAPH}/me/events",
                headers={"Authorization": f"Bearer {access_token}"},
                json=body,
            )
        payload = self._json(response, "create the meeting")
        if not payload.get("id"):
            raise CalendarError("Microsoft 365 did not return the meeting")
        join = (payload.get("onlineMeeting") or {}).get("joinUrl") or event.location
        return CreatedEvent(str(payload["id"]), join)

    def cancel_event(self, access_token: str, event_id: str, message: str) -> None:
        response = self._request(
            "POST",
            f"{self.GRAPH}/me/events/{event_id}/cancel",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"comment": message[:500]},
        )
        if response.status_code in (404, 410):
            return
        self._json(response, "cancel the meeting")


class CalendarRegistry:
    def __init__(self, clients: list[CalendarClient]) -> None:
        self._clients = {client.provider: client for client in clients}

    def get(self, provider: CalendarProvider | str) -> CalendarClient:
        try:
            return self._clients[CalendarProvider(provider)]
        except (KeyError, ValueError):
            raise CalendarNotConfigured("Unknown calendar provider") from None

    def configured(self) -> dict[str, bool]:
        return {
            provider.value: bool(client.configured) for provider, client in self._clients.items()
        }


def build_calendar_registry() -> CalendarRegistry:
    return CalendarRegistry([GoogleCalendarClient(), MicrosoftCalendarClient()])
