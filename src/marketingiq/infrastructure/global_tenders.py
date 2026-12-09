"""Worldwide tenders from free, official open-data sources (no AI, no paid data).

- TED: the EU's Tenders Electronic Daily search API (anonymous).
- UK Find a Tender: OCDS release packages (open data, no key).
- CanadaBuys: the federal "new tender notices" open-data CSV.
- World Bank: procurement notices in every country.
- SAM.gov: US federal opportunities, only when SAM_GOV_API_KEY is set (free key).

Each source fetches once per run; matching against each product's search words happens
locally, so one daily run serves every organization. All notices are public; the code only
reads them and keeps the title, buyer, dates, a short summary and the link to the notice.
"""

from __future__ import annotations

import csv
import io
import logging
import os
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from marketingiq.infrastructure.opportunity_sources import (
    FoundOpportunity,
    WorldBankNotices,
    parse_day,
    plain_text,
)

log = logging.getLogger(__name__)

TED_URL = "https://api.ted.europa.eu/v3/notices/search"
UK_FTS_URL = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
CANADABUYS_URL = (
    "https://canadabuys.canada.ca/opendata/pub/newTenderNotice-nouvelAvisAppelOffres.csv"
)
SAM_URL = "https://api.sam.gov/opportunities/v2/search"
LOOKBACK = timedelta(days=3)  # overlap so a missed day is caught up; duplicates are dropped
MAX_UK_PAGES = 15
TED_PAGE = 100
GLOBAL_SOURCES = ("TED", "UK_FTS", "CANADABUYS", "SAM_GOV", "WB_WORLD")
SOURCE_LABELS = {
    "TED": "EU (TED)",
    "UK_FTS": "UK Find a Tender",
    "CANADABUYS": "CanadaBuys",
    "SAM_GOV": "SAM.gov (US)",
    "WB_WORLD": "World Bank",
}


class GlobalFetchError(Exception):
    pass


def _get(client: httpx.Client | None, url: str, **kwargs: Any) -> httpx.Response:
    kwargs.setdefault("timeout", 60)
    response = client.get(url, **kwargs) if client else httpx.get(url, **kwargs)
    response.raise_for_status()
    return response


def _text_in(value: Any, lang: str = "eng") -> str | None:
    """TED multilingual fields: {"eng": "..."} or {"eng": ["..."]}; English first."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return next((str(v) for v in value if v), None)
    if isinstance(value, dict):
        for key in (lang, "ENG", "en", *value.keys()):
            if key in value:
                found = _text_in(value[key], lang)
                if found:
                    return found
    return None


def matches(text: str, keywords: Sequence[str]) -> bool:
    lowered = (text or "").lower()
    return any(k.strip() and k.strip().lower() in lowered for k in keywords)


class TEDNotices:
    key = "TED"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client

    def search(self, keywords: Sequence[str], now: datetime) -> list[FoundOpportunity]:
        words = [k.replace('"', "") for k in keywords if k.isascii() and k.strip()][:12]
        if not words:
            return []
        since = (now - LOOKBACK).strftime("%Y%m%d")
        text = " OR ".join(f'FT~"{w}"' for w in words)
        query = (
            f"({text}) AND publication-date>={since} "
            "AND notice-type IN (cn-standard cn-social cn-desg pin-cfc-standard) "
            "SORT BY publication-date DESC"
        )
        body = {
            "query": query,
            "fields": [
                "publication-number", "notice-title", "buyer-name", "buyer-country",
                "deadline-date-lot", "publication-date", "description-lot",
            ],
            "limit": TED_PAGE,
            "page": 1,
            "scope": "ACTIVE",
        }
        if self._client:
            response = self._client.post(TED_URL, json=body, timeout=60)
        else:
            response = httpx.post(TED_URL, json=body, timeout=60)
        if response.status_code >= 400:
            raise GlobalFetchError(f"TED answered {response.status_code}: {response.text[:200]}")
        items = []
        for notice in response.json().get("notices") or []:
            number = str(notice.get("publication-number") or "").strip()
            title = plain_text(_text_in(notice.get("notice-title")), 500)
            if not number or not title:
                continue
            deadlines = notice.get("deadline-date-lot") or []
            if isinstance(deadlines, str):
                deadlines = [deadlines]
            deadline = min(
                (d for d in (parse_day(str(x)[:10]) for x in deadlines) if d), default=None
            )
            if deadline is not None and deadline.date() < now.date():
                continue
            country = notice.get("buyer-country")
            if isinstance(country, list):
                country = ", ".join(str(c) for c in country[:3])
            items.append(
                FoundOpportunity(
                    source=self.key,
                    kind="TENDER",
                    title=title,
                    url=f"https://ted.europa.eu/en/notice/-/detail/{number}",
                    external_id=number[:120],
                    buyer_name=plain_text(_text_in(notice.get("buyer-name")), 255),
                    country=plain_text(country, 80) if country else None,
                    published_at=parse_day(str(notice.get("publication-date") or "")[:10]),
                    deadline_at=deadline,
                    summary=plain_text(_text_in(notice.get("description-lot")), 1500),
                )
            )
        return items


class UKFindATender:
    """Every UK tender notice updated in the look-back window, filtered locally."""

    key = "UK_FTS"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client
        self._cache: list[FoundOpportunity] | None = None

    def search(self, keywords: Sequence[str], now: datetime) -> list[FoundOpportunity]:
        if self._cache is None:
            self._cache = self._fetch(now)
        return [i for i in self._cache if matches(f"{i.title} {i.summary or ''}", keywords)]

    def _fetch(self, now: datetime) -> list[FoundOpportunity]:
        params: dict[str, str] = {
            "stages": "tender",
            "limit": "100",
            "updatedFrom": (now - LOOKBACK).strftime("%Y-%m-%dT%H:%M:%S"),
        }
        out: dict[str, FoundOpportunity] = {}
        url = UK_FTS_URL
        for _ in range(MAX_UK_PAGES):
            data = _get(self._client, url, params=params).json()
            for release in data.get("releases") or []:
                item = self._item(release, now)
                if item:
                    out[item.external_id or item.title] = item
            next_url = (data.get("links") or {}).get("next")
            cursor = data.get("cursor") or (data.get("links") or {}).get("cursor")
            if next_url:
                url, params = next_url, {}
            elif cursor:
                params = {**params, "cursor": str(cursor)}
            else:
                break
        return list(out.values())

    def _item(self, release: dict[str, Any], now: datetime) -> FoundOpportunity | None:
        tender = release.get("tender") or {}
        if str(tender.get("status") or "active").lower() not in {"active", "planned"}:
            return None
        title = plain_text(tender.get("title"), 500)
        notice_id = str(release.get("id") or "").strip()
        if not title or not notice_id:
            return None
        deadline = parse_day(str((tender.get("tenderPeriod") or {}).get("endDate") or "")[:10])
        if deadline is not None and deadline.date() < now.date():
            return None
        value = tender.get("value") or {}
        amount = value.get("amount")
        return FoundOpportunity(
            source=self.key,
            kind="TENDER",
            title=title,
            url=f"https://www.find-tender.service.gov.uk/Notice/{notice_id}",
            external_id=notice_id[:120],
            buyer_name=plain_text((release.get("buyer") or {}).get("name"), 255),
            country="United Kingdom",
            published_at=parse_day(str(release.get("date") or "")[:10]),
            deadline_at=deadline,
            value_text=f"{amount:,.0f} {value.get('currency', '')}".strip()
            if isinstance(amount, (int, float))
            else None,
            summary=plain_text(tender.get("description"), 1500),
        )


class CanadaBuysNotices:
    key = "CANADABUYS"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client
        self._cache: list[FoundOpportunity] | None = None

    def search(self, keywords: Sequence[str], now: datetime) -> list[FoundOpportunity]:
        if self._cache is None:
            self._cache = self._fetch(now)
        return [i for i in self._cache if matches(f"{i.title} {i.summary or ''}", keywords)]

    def _fetch(self, now: datetime) -> list[FoundOpportunity]:
        response = _get(self._client, CANADABUYS_URL)
        text = response.content.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(text)))
        out = []
        for row in rows:
            item = self._item(row, now)
            if item:
                out.append(item)
        return out

    @staticmethod
    def _col(row: dict[str, str], *prefixes: str, english: bool = False) -> str | None:
        for key, value in row.items():
            if not key:
                continue
            if any(key.startswith(p) for p in prefixes) and (not english or "eng" in key):
                if value and value.strip():
                    return value.strip()
        return None

    def _item(self, row: dict[str, str], now: datetime) -> FoundOpportunity | None:
        title = plain_text(self._col(row, "title-titre", english=True), 500)
        ref = self._col(row, "referenceNumber", "solicitationNumber")
        if not title or not ref:
            return None
        deadline = parse_day((self._col(row, "tenderClosingDate") or "")[:10])
        if deadline is not None and deadline.date() < now.date():
            return None
        url = self._col(row, "noticeURL", english=True) or self._col(row, "noticeURL")
        return FoundOpportunity(
            source=self.key,
            kind="TENDER",
            title=title,
            url=url
            or f"https://canadabuys.canada.ca/en/tender-opportunities/tender-notice/{ref}",
            external_id=ref[:120],
            buyer_name=plain_text(self._col(row, "contractingEntityName", english=True), 255),
            country="Canada",
            published_at=parse_day((self._col(row, "publicationDate") or "")[:10]),
            deadline_at=deadline,
            summary=plain_text(self._col(row, "tenderDescription", english=True), 1500),
        )


class SAMGovNotices:
    key = "SAM_GOV"

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("SAM_GOV_API_KEY", "")
        self._client = client

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip())

    def search(self, keywords: Sequence[str], now: datetime) -> list[FoundOpportunity]:
        if not self.configured:
            return []
        out: dict[str, FoundOpportunity] = {}
        for word in [k for k in keywords if k.isascii()][:5]:
            params = {
                "api_key": self.api_key,
                "postedFrom": (now - LOOKBACK).strftime("%m/%d/%Y"),
                "postedTo": now.strftime("%m/%d/%Y"),
                "title": word,
                "ptype": "o,k,p,r",
                "limit": "50",
            }
            data = _get(self._client, SAM_URL, params=params).json()
            for opp in data.get("opportunitiesData") or []:
                notice_id = str(opp.get("noticeId") or "")
                title = plain_text(opp.get("title"), 500)
                if not notice_id or not title:
                    continue
                deadline = parse_day(str(opp.get("responseDeadLine") or "")[:10])
                if deadline is not None and deadline.date() < now.date():
                    continue
                out[notice_id] = FoundOpportunity(
                    source=self.key,
                    kind="TENDER",
                    title=title,
                    url=opp.get("uiLink") or f"https://sam.gov/opp/{notice_id}/view",
                    external_id=notice_id[:120],
                    buyer_name=plain_text(opp.get("fullParentPathName"), 255),
                    country="United States",
                    published_at=parse_day(str(opp.get("postedDate") or "")[:10]),
                    deadline_at=deadline,
                )
        return list(out.values())


class WorldBankWorldwide:
    key = "WB_WORLD"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._inner = WorldBankNotices(client)

    def search(self, keywords: Sequence[str], now: datetime) -> list[FoundOpportunity]:
        outcome = self._inner.search(keywords, [], now)
        if outcome.notes and not outcome.items:
            raise GlobalFetchError(outcome.notes[0])
        # Same notice as the radar's World Bank source: keep the radar's de-duplication key.
        return [
            FoundOpportunity(**{**item.__dict__, "source": self.key}) for item in outcome.items
        ]


def default_global_sources(client: httpx.Client | None = None) -> list[Any]:
    return [
        TEDNotices(client),
        UKFindATender(client),
        CanadaBuysNotices(client),
        WorldBankWorldwide(client),
        SAMGovNotices(client=client),
    ]


def run_sources(
    sources: Sequence[Any], keywords: Sequence[str], now: datetime
) -> tuple[list[FoundOpportunity], list[str]]:
    """Ask every source; one failing source becomes a note, not a failed run."""
    items: list[FoundOpportunity] = []
    notes: list[str] = []
    for source in sources:
        if getattr(source, "configured", True) is False:
            continue
        label = SOURCE_LABELS.get(source.key, source.key)
        try:
            items.extend(source.search(keywords, now))
        except (httpx.HTTPError, ValueError, GlobalFetchError, csv.Error) as error:
            log.warning("Global tenders: %s failed: %s", source.key, error)
            notes.append(f"{label} could not be reached today; it will be tried tomorrow.")
    return items, notes


def utc_now() -> datetime:
    return datetime.now(UTC)
