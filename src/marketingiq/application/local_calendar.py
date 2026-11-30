"""Business calendar for outreach in Egypt, Saudi Arabia and the UAE.

Used to place sequence steps on working days, away from Eid holidays and the last ten days of
Ramadan, and to tell the drafting prompts when a date falls in Ramadan.

Islamic dates follow the expected Umm al-Qura calendar and can move by a day with the moon
sighting; national holidays are the fixed-date ones. Both are planning aids, not legal
calendars: a person confirms the dates before sending.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Python weekday(): Monday=0 ... Sunday=6
WEEKENDS = {"SA": {4, 5}, "EG": {4, 5}, "AE": {5, 6}}
DEFAULT_WEEKEND = {5, 6}
TIMEZONES = {"SA": "Asia/Riyadh", "AE": "Asia/Dubai", "EG": "Africa/Cairo"}

# (first day of Ramadan, Eid al-Fitr, Eid al-Adha) — expected dates, +/- 1 day.
ISLAMIC_YEARS = [
    (date(2026, 2, 18), date(2026, 3, 20), date(2026, 5, 27)),  # 1447 AH
    (date(2027, 2, 8), date(2027, 3, 10), date(2027, 5, 16)),  # 1448 AH
    (date(2028, 1, 28), date(2028, 2, 26), date(2028, 5, 5)),  # 1449 AH
]
FIXED_HOLIDAYS = {
    "SA": {(2, 22): "Founding Day", (9, 23): "Saudi National Day"},
    "AE": {(1, 1): "New Year's Day", (12, 1): "Commemoration Day", (12, 2): "UAE National Day",
           (12, 3): "UAE National Day"},
    "EG": {(1, 7): "Coptic Christmas", (1, 25): "Revolution Day / Police Day",
           (4, 25): "Sinai Liberation Day", (5, 1): "Labour Day", (6, 30): "June 30 Revolution",
           (7, 23): "Revolution Day", (10, 6): "Armed Forces Day"},
}  # fmt: skip
SEND_WINDOW = "09:30-11:30 local time"
RAMADAN_SEND_WINDOW = "10:00-13:00 local time"


@dataclass(frozen=True)
class DayInfo:
    day: date
    ramadan: bool
    last_ten_nights: bool
    holiday: str | None
    weekend: bool

    @property
    def workable(self) -> bool:
        return not (self.weekend or self.holiday or self.last_ten_nights)


def describe(day: date, country: str | None) -> DayInfo:
    country = (country or "").upper()
    ramadan = last_ten = False
    holiday = None
    for start, fitr, adha in ISLAMIC_YEARS:
        if start <= day < fitr:
            ramadan = True
            last_ten = day >= fitr - timedelta(days=10)
        if fitr - timedelta(days=1) <= day <= fitr + timedelta(days=3):
            holiday = "Eid al-Fitr"
        if adha - timedelta(days=1) <= day <= adha + timedelta(days=3):
            holiday = "Eid al-Adha (incl. Arafat Day)"
    holiday = holiday or FIXED_HOLIDAYS.get(country, {}).get((day.month, day.day))
    weekend = day.weekday() in WEEKENDS.get(country, DEFAULT_WEEKEND)
    return DayInfo(day, ramadan, last_ten, holiday, weekend)


def local_date(moment: datetime, country: str | None) -> date:
    """Today's date where the recipient is (UTC when the country or zone is unknown)."""
    zone = TIMEZONES.get((country or "").upper())
    if zone and moment.tzinfo is not None:
        try:
            return moment.astimezone(ZoneInfo(zone)).date()
        except ZoneInfoNotFoundError:
            pass
    return moment.date()


def next_outreach_day(earliest: date, country: str | None, limit_days: int = 60) -> DayInfo:
    """First workable day on or after ``earliest`` (skips weekends, holidays, last ten nights)."""
    day = earliest
    for _ in range(limit_days):
        info = describe(day, country)
        if info.workable:
            return info
        day += timedelta(days=1)
    return describe(earliest, country)


def calendar_note(info: DayInfo) -> str:
    """Short note for prompts and the sequence view."""
    if info.ramadan:
        return f"Ramadan (send {RAMADAN_SEND_WINDOW}; calm tone, no urgency)."
    return f"Normal working day (send {SEND_WINDOW})."


def skipped_reasons(earliest: date, chosen: date, country: str | None) -> list[str]:
    reasons, day = [], earliest
    while day < chosen:
        info = describe(day, country)
        if info.holiday:
            reasons.append(f"{day.isoformat()}: {info.holiday}")
        elif info.last_ten_nights:
            reasons.append(f"{day.isoformat()}: last ten days of Ramadan")
        day += timedelta(days=1)
    return sorted(set(reasons))


DEFAULT_SEND_ZONE = "Asia/Riyadh"


def next_send_time(now: datetime, country: str | None) -> datetime:
    """The next moment inside the recipient's send window on a workable local day (UTC).

    Window: 09:30-11:30 local, or 10:00-13:00 in Ramadan. A time inside today's window
    sends now; otherwise the window's start on the next workable day.
    """
    from datetime import UTC, time

    zone_name = TIMEZONES.get((country or "").upper(), DEFAULT_SEND_ZONE)
    try:
        zone = ZoneInfo(zone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    local_now = now.astimezone(zone)
    day = local_now.date()
    for _ in range(60):
        info = next_outreach_day(day, country)
        start, end = (time(10, 0), time(13, 0)) if info.ramadan else (time(9, 30), time(11, 30))
        window_start = datetime.combine(info.day, start, tzinfo=zone)
        window_end = datetime.combine(info.day, end, tzinfo=zone)
        if local_now < window_end:
            return max(local_now, window_start).astimezone(UTC)
        day = info.day + timedelta(days=1)
    return now
