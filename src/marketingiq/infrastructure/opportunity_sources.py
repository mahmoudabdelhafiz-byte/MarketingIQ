"""Where the opportunity radar looks.

- ``WorldBankNotices``: the World Bank's public procurement-notice API (no key needed). Open
  notices only: contract awards and notices whose deadline has passed are skipped.
- ``AIOpportunitySearch``: AI web search (OpenAI, Claude or DeepSeek, the same settings as AI
  company discovery) for tenders on portals and news of projects that point to a purchase.
  An item is kept only if it cites a page the search step actually retrieved.

Both return ``FoundOpportunity`` items; scoring, de-duplication and storage happen in
``application/opportunities.py``. Web content is treated as untrusted data.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from marketingiq.infrastructure.ai_config import (
    AIFeature,
    AIProviderName,
    AIProviderSettings,
    resolve_ai_settings,
)
from marketingiq.infrastructure.ai_discovery import (
    AIDiscoveryError,
    AIWebSearchDiscoveryProvider,
    anthropic_retrieved_urls,
    normalize_source_url,
    openai_sources_and_text,
)
from marketingiq.infrastructure.llm_clients import (
    ANTHROPIC_MESSAGES_URL,
    ANTHROPIC_VERSION,
    OPENAI_RESPONSES_URL,
    DeepSeekChatClient,
    LLMError,
    extract_json_object,
)
from marketingiq.prompts import load_prompt

WORLD_BANK_URL = "https://search.worldbank.org/api/v2/procnotices"
MAX_AI_ITEMS = 15
MAX_SEARCHES = 8
_RESULT = re.compile(r"<result>(.*?)</result>", re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")

# ISO code -> words that appear in World Bank country names (and in page text).
COUNTRY_WORDS: dict[str, tuple[str, ...]] = {
    "EG": ("egypt", "cairo", "alexandria", "sokhna", "port said", "damietta", "مصر"),
    "SA": ("saudi", "ksa", "riyadh", "jeddah", "dammam", "jubail", "yanbu", "السعودية"),
    "AE": ("united arab emirates", "uae", "emirates", "dubai", "abu dhabi", "sharjah",
           "jebel ali", "fujairah", "الإمارات"),
    "QA": ("qatar", "doha", "hamad port", "قطر"),
    "KW": ("kuwait", "الكويت"),
    "OM": ("oman", "muscat", "sohar", "salalah", "duqm", "عمان"),
    "BH": ("bahrain", "manama", "khalifa bin salman", "البحرين"),
    "JO": ("jordan", "aqaba", "الأردن"),
    "IQ": ("iraq", "basra", "umm qasr", "العراق"),
    "MA": ("morocco", "tanger", "casablanca", "المغرب"),
    "TN": ("tunisia", "تونس"),
    "DZ": ("algeria", "الجزائر"),
    "LY": ("libya", "ليبيا"),
    "LB": ("lebanon", "beirut", "لبنان"),
    "YE": ("yemen", "aden", "اليمن"),
    "DJ": ("djibouti", "جيبوتي"),
    "SD": ("sudan", "port sudan", "السودان"),
    "PK": ("pakistan", "karachi"),
    "IN": ("india",),
    "KE": ("kenya", "mombasa"),
    "TZ": ("tanzania", "dar es salaam"),
    "NG": ("nigeria", "lagos"),
}
COUNTRY_NAMES = {
    "EG": "Egypt", "SA": "Saudi Arabia", "AE": "United Arab Emirates", "QA": "Qatar",
    "KW": "Kuwait", "OM": "Oman", "BH": "Bahrain", "JO": "Jordan", "IQ": "Iraq",
    "MA": "Morocco", "TN": "Tunisia", "DZ": "Algeria", "LY": "Libya", "LB": "Lebanon",
    "YE": "Yemen", "DJ": "Djibouti", "SD": "Sudan", "PK": "Pakistan", "IN": "India",
    "KE": "Kenya", "TZ": "Tanzania", "NG": "Nigeria",
}
REGION_WORDS = ("middle east", "mena", "gcc", "gulf", "arab", "الخليج", "الشرق الأوسط")


@dataclass(frozen=True)
class FoundOpportunity:
    source: str
    kind: str
    title: str
    url: str | None
    external_id: str | None = None
    buyer_name: str | None = None
    buyer_domain: str | None = None
    country: str | None = None
    published_at: datetime | None = None
    deadline_at: datetime | None = None
    value_text: str | None = None
    summary: str | None = None
    fit_score: int | None = None  # the AI's own estimate, when it gave one
    fit_reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def dedupe_key(self) -> str:
        if self.external_id:
            # World Bank notices found worldwide are the same notices as the radar's.
            source = "WORLD_BANK" if self.source == "WB_WORLD" else self.source
            basis = f"{source}:{self.external_id}"
        elif self.url:
            basis = "url:" + (normalize_source_url(self.url) or self.url)
        else:
            basis = "title:" + " ".join(self.title.lower().split())
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()


@dataclass
class SearchOutcome:
    items: list[FoundOpportunity]
    notes: list[str] = field(default_factory=list)
    searches: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def country_matches(text: str | None, countries: Sequence[str]) -> bool:
    if not countries:
        return True
    value = (text or "").lower()
    if not value:
        return False
    for code in countries:
        words = COUNTRY_WORDS.get(code.upper(), (code.lower(),))
        if any(word in value for word in words):
            return True
    # "GCC" or "Middle East" names no single country; keep it when Gulf countries were chosen.
    gulf = {"SA", "AE", "QA", "KW", "OM", "BH"}
    return bool(gulf & {c.upper() for c in countries}) and any(w in value for w in REGION_WORDS)


_TRACKING = ("utm_", "fbclid", "gclid", "ref", "source")


def url_keys(value: str) -> set[str]:
    """Forms of a URL to compare a cited page with the pages search retrieved.

    Search tools add tracking parameters (``?utm_source=openai``) to cited links, and pages
    are reached with or without a trailing slash or query, so both a cleaned full form and a
    path-only form are compared.
    """
    normal = normalize_source_url(value)
    if not normal:
        return set()
    parts = urlsplit(normal)
    query = "&".join(
        pair
        for pair in parts.query.split("&")
        if pair and not pair.lower().startswith(_TRACKING)
    )
    path = parts.path.rstrip("/")
    return {
        urlunsplit((parts.scheme, parts.netloc, path, query, "")),
        urlunsplit((parts.scheme, parts.netloc, path, "", "")),
    }


def plain_text(value: Any, limit: int = 1200) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = " ".join(html.unescape(_TAGS.sub(" ", value)).split())
    return text[:limit] or None


def parse_day(value: Any) -> datetime | None:
    """Dates as the sources write them: 2026-12-31, 2026-12-31T00:00:00Z or 21-Sep-2026."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


# ------------------------------------------------------------------------------- World Bank


class WorldBankNotices:
    key = "WORLD_BANK"
    label = "World Bank procurement notices"

    def __init__(self, client: httpx.Client | None = None, rows: int = 50) -> None:
        self._client = client
        self.rows = rows

    def search(
        self, keywords: Sequence[str], countries: Sequence[str], now: datetime
    ) -> SearchOutcome:
        outcome = SearchOutcome([])
        seen: set[str] = set()
        # English keywords only: the notices are published in English (and some French).
        terms = [k for k in keywords if k.isascii()][:6]
        for term in terms:
            try:
                notices = self._fetch(term)
            except (httpx.HTTPError, ValueError):
                outcome.notes.append(f"World Bank search for '{term}' failed; try again later.")
                continue
            outcome.searches += 1
            for notice in notices:
                item = self._item(notice, countries, now)
                if item and item.external_id not in seen:
                    seen.add(item.external_id or "")
                    outcome.items.append(item)
        return outcome

    def _fetch(self, term: str) -> list[dict[str, Any]]:
        params = {"format": "json", "rows": str(self.rows), "os": "0", "qterm": term}
        if self._client is not None:
            response = self._client.get(WORLD_BANK_URL, params=params, timeout=30)
        else:
            response = httpx.get(WORLD_BANK_URL, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()
        notices = data.get("procnotices") if isinstance(data, dict) else None
        if isinstance(notices, dict):  # older responses keyed notices by id
            notices = list(notices.values())
        return [n for n in notices or [] if isinstance(n, dict)]

    def _item(
        self, notice: dict[str, Any], countries: Sequence[str], now: datetime
    ) -> FoundOpportunity | None:
        notice_type = str(notice.get("notice_type") or "")
        if "award" in notice_type.lower():
            return None
        deadline = parse_day(notice.get("submission_deadline_date"))
        if deadline is None or deadline.date() < now.date():
            return None
        country = str(notice.get("project_ctry_name") or "") or None
        if not country_matches(country, countries):
            return None
        notice_id = str(notice.get("id") or "").strip()
        if not notice_id:
            return None
        title = plain_text(notice.get("bid_description"), 500) or plain_text(
            notice.get("project_name"), 500
        )
        if not title:
            return None
        summary_parts = [
            plain_text(notice.get("project_name"), 300),
            plain_text(notice.get("procurement_group"), 80),
            plain_text(notice.get("procurement_method_name"), 120),
            plain_text(notice.get("notice_text"), 900),
        ]
        return FoundOpportunity(
            source=self.key,
            kind="TENDER",
            title=title,
            url=f"https://projects.worldbank.org/en/projects-operations/procurement-detail/{notice_id}",
            external_id=notice_id[:120],
            buyer_name=plain_text(notice.get("contact_organization"), 255),
            country=country[:80] if country else None,
            published_at=parse_day(notice.get("noticedate")),
            deadline_at=deadline,
            summary=" | ".join(p for p in summary_parts if p)[:2000] or None,
            raw={
                "notice_type": notice_type,
                "project_id": notice.get("project_id"),
                "bid_reference_no": notice.get("bid_reference_no"),
            },
        )


# ------------------------------------------------------------------------------- AI web search

_PROMPT = load_prompt("opportunity-search")
PROMPT_VERSION = _PROMPT.ref
_SCHEMA = (
    '{"opportunities": [{"kind": "TENDER|SIGNAL", "title": str, "buyer": str, '
    '"buyer_domain": str|null, "country": str, "deadline": "YYYY-MM-DD"|null, '
    '"published": "YYYY-MM-DD"|null, "value": str|null, "summary": str, '
    '"fit_score": int, "fit_reason": str, "url": str}]}'
)


@dataclass(frozen=True)
class SellerProfile:
    product_name: str
    offer: str
    keywords: tuple[str, ...]
    exclude_keywords: tuple[str, ...]
    countries: tuple[str, ...]


def build_opportunity_prompt(profile: SellerProfile, today: date, max_items: int) -> str:
    payload = {
        "today": today.isoformat(),
        "seller_offer": {"product": profile.product_name, "description": profile.offer[:1500]},
        "keywords": list(profile.keywords)[:30],
        "exclude_words": list(profile.exclude_keywords)[:30],
        # Full names: a bare "SA" reads as South Africa as easily as Saudi Arabia.
        "countries": [COUNTRY_NAMES.get(c.upper(), c) for c in profile.countries][:15],
    }
    rules = "\n".join(f"- {rule}" for rule in _PROMPT.rules)
    return (
        "Find current opportunities for this seller.\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n\n"
        f"Rules:\n{rules}\n\n"
        f"Return at most {max_items} items. Finish with exactly one block "
        f"<result>{_SCHEMA}</result> containing JSON only."
    )


# Official e-procurement portals (and a few multilateral and trade sources that republish
# public tenders), by country. Searched only when the profile uses the TENDER_PORTALS source.
TENDER_PORTALS: dict[str, tuple[str, ...]] = {
    "SA": ("etimad.sa", "mawani.gov.sa"),
    "EG": ("etenders.gov.eg",),
    "AE": ("esupply.dubai.gov.ae", "adportsgroup.com", "dewa.gov.ae"),
    "QA": ("monaqasat.mof.gov.qa", "ashghal.gov.qa"),
    "KW": ("capt.gov.kw",),
    "OM": ("tenderboard.gov.om", "asyad.om"),
    "BH": ("tenderboard.gov.bh",),
    "JO": ("gtd.gov.jo",),
}
REGIONAL_TENDER_SOURCES = (
    "gulfconstructiononline.com", "ungm.org", "isdb.org", "afdb.org", "ebrd.com",
)
MAX_DOMAINS = 20  # web search tools accept a limited list of domains


def tender_domains(countries: Iterable[str]) -> list[str]:
    codes = [c.upper() for c in countries] or list(TENDER_PORTALS)
    domains: list[str] = []
    for code in codes:
        domains.extend(TENDER_PORTALS.get(code, ()))
    domains.extend(REGIONAL_TENDER_SOURCES)
    return list(dict.fromkeys(domains))[:MAX_DOMAINS]


def portal_instructions(domains: list[str]) -> str:
    return (
        "\n\nThis search is for formal tenders only: open tenders, RFPs, RFQs, expressions of "
        "interest and pre-qualifications published on official procurement portals and the "
        "trade sources listed here, not news. Set kind to TENDER, give the tender or reference "
        "number in the title when the page shows it, and the submission deadline. Sources: "
        + ", ".join(domains)
    )


class AIOpportunitySearch:
    key = "AI_WEB"
    label = "AI web search"

    def __init__(
        self, settings: AIProviderSettings | None = None, client: httpx.Client | None = None
    ) -> None:
        self.settings = settings or resolve_ai_settings(AIFeature.DISCOVERY)
        # Reuse the discovery provider's HTTP handling (one retry on dropped connections).
        self._http = AIWebSearchDiscoveryProvider(self.settings, client)
        self._client = client

    @property
    def configured(self) -> bool:
        return self.settings.configured

    def search(
        self, profile: SellerProfile, now: datetime, *, portals: bool = False
    ) -> SearchOutcome:
        """Search the web; with ``portals`` only official tender portals for the countries."""
        self._domains = tender_domains(profile.countries) if portals else []
        self._source = "TENDER_PORTALS" if portals else self.key
        prompt = build_opportunity_prompt(profile, now.date(), MAX_AI_ITEMS)
        if self._domains:
            prompt += portal_instructions(self._domains)
        backends = {
            AIProviderName.OPENAI: self._openai,
            AIProviderName.ANTHROPIC: self._anthropic,
            AIProviderName.DEEPSEEK: self._deepseek,
        }
        outcome, raw_items, retrieved = backends[self.settings.provider](prompt, profile)
        allowed: set[str] = set()
        for url in retrieved:
            allowed |= url_keys(url)
        reasons: dict[str, int] = {}
        for entry in raw_items[:MAX_AI_ITEMS]:
            item, reason = self._item(entry, allowed, profile, now)
            if item is None:
                reasons[reason] = reasons.get(reason, 0) + 1
                continue
            outcome.items.append(item)
        if reasons:
            detail = ", ".join(f"{count} {reason}" for reason, count in sorted(reasons.items()))
            outcome.notes.append(f"AI search: {sum(reasons.values())} item(s) left out ({detail}).")
        elif not raw_items:
            outcome.notes.append("AI search found nothing current for these search words.")
        return outcome

    def _item(
        self,
        entry: dict[str, Any],
        allowed: set[str],
        profile: SellerProfile,
        now: datetime,
    ) -> tuple[FoundOpportunity | None, str]:
        url = entry.get("url")
        if not isinstance(url, str) or not (url_keys(url) & allowed):
            return None, "without a page the search opened"
        title = plain_text(entry.get("title"), 500)
        if not title:
            return None, "without a title"
        kind = "TENDER" if str(entry.get("kind") or "").upper() == "TENDER" else "SIGNAL"
        deadline = parse_day(entry.get("deadline"))
        if kind == "TENDER" and deadline is not None and deadline.date() < now.date():
            return None, "already closed"
        country = plain_text(entry.get("country"), 80)
        if profile.countries and country and not country_matches(country, profile.countries):
            return None, "outside the chosen countries"
        domain = entry.get("buyer_domain")
        domain = domain.strip().lower()[:255] if isinstance(domain, str) and domain else None
        try:
            score = max(0, min(100, int(entry.get("fit_score"))))
        except (TypeError, ValueError):
            score = None
        return (
            FoundOpportunity(
                source=getattr(self, "_source", self.key),
                kind=kind,
                title=title,
                url=url.strip()[:2000],
                buyer_name=plain_text(entry.get("buyer"), 255),
                buyer_domain=domain,
                country=country,
                published_at=parse_day(entry.get("published")),
                deadline_at=deadline,
                value_text=plain_text(entry.get("value"), 120),
                summary=plain_text(entry.get("summary"), 2000),
                fit_score=score,
                fit_reason=plain_text(entry.get("fit_reason"), 600),
            ),
            "",
        )

    # -------------------------------------------------------------------------- backends

    def _openai(
        self, prompt: str, profile: SellerProfile
    ) -> tuple[SearchOutcome, list[dict[str, Any]], set[str]]:
        data = self._http._post(
            OPENAI_RESPONSES_URL,
            {
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            {
                "model": self.settings.model,
                "instructions": _PROMPT.system,
                "input": prompt,
                "tools": [
                    {"type": "web_search", "filters": {"allowed_domains": self._domains}}
                    if getattr(self, "_domains", None)
                    else {"type": "web_search"}
                ],
                "include": ["web_search_call.action.sources"],
                "max_tool_calls": MAX_SEARCHES,
                "max_output_tokens": 6000,
            },
        )
        output = data.get("output")
        if not isinstance(output, list):
            raise AIDiscoveryError("MALFORMED_RESPONSE")
        urls, searches, text = openai_sources_and_text(output)
        usage = data.get("usage") or {}
        outcome = SearchOutcome(
            [], [], searches, _int(usage.get("input_tokens")), _int(usage.get("output_tokens"))
        )
        return outcome, parse_opportunities(text), urls

    def _anthropic(
        self, prompt: str, profile: SellerProfile
    ) -> tuple[SearchOutcome, list[dict[str, Any]], set[str]]:
        headers = {
            "x-api-key": self.settings.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        content: list[dict[str, Any]] = []
        outcome = SearchOutcome([])
        for _ in range(4):
            data = self._http._post(
                ANTHROPIC_MESSAGES_URL,
                headers,
                {
                    "model": self.settings.model,
                    "max_tokens": 6000,
                    "system": _PROMPT.system,
                    "messages": messages,
                    "tools": [
                        {
                            "type": "web_search_20250305",
                            "name": "web_search",
                            "max_uses": MAX_SEARCHES,
                            **(
                                {"allowed_domains": self._domains}
                                if getattr(self, "_domains", None)
                                else {}
                            ),
                        }
                    ],
                },
            )
            blocks = data.get("content")
            if not isinstance(blocks, list):
                raise AIDiscoveryError("MALFORMED_RESPONSE")
            content.extend(b for b in blocks if isinstance(b, dict))
            usage = data.get("usage") or {}
            outcome.input_tokens += _int(usage.get("input_tokens"))
            outcome.output_tokens += _int(usage.get("output_tokens"))
            outcome.searches += _int(
                (usage.get("server_tool_use") or {}).get("web_search_requests")
            )
            if data.get("stop_reason") != "pause_turn":
                break
            messages = [messages[0], {"role": "assistant", "content": content}]
        text = "".join(
            b["text"] for b in content if b.get("type") == "text" and isinstance(b.get("text"), str)
        )
        return outcome, parse_opportunities(text), anthropic_retrieved_urls(content)

    def _deepseek(
        self, prompt: str, profile: SellerProfile
    ) -> tuple[SearchOutcome, list[dict[str, Any]], set[str]]:
        outcome = SearchOutcome([])
        results: dict[str, dict[str, Any]] = {}
        for query in deepseek_queries(profile, getattr(self, "_domains", None)):
            items = self._http._deepseek_search(query)
            if items is None:
                continue
            outcome.searches += 1
            for item in items:
                url = item.get("url")
                if isinstance(url, str) and url.strip() and url not in results:
                    results[url] = item
        if outcome.searches == 0:
            raise AIDiscoveryError("SEARCH_UNAVAILABLE")
        shortlist = list(results.values())[:60]
        chat = DeepSeekChatClient(self.settings, self._client)
        pages = json.dumps(
            [
                {"url": i.get("url"), "title": i.get("title"), "snippet": i.get("snippet")}
                for i in shortlist
            ],
            ensure_ascii=False,
        )
        try:
            response = chat.complete(
                prompt + "\n\nUse only these retrieved pages:\n" + pages,
                max_output_tokens=4000,
                system=_PROMPT.system,
            )
        except LLMError as error:
            raise AIDiscoveryError(error.category) from None
        outcome.input_tokens += _int(response.input_tokens)
        outcome.output_tokens += _int(response.output_tokens)
        return outcome, parse_opportunities(response.text), {i["url"] for i in shortlist}


def deepseek_queries(profile: SellerProfile, domains: list[str] | None = None) -> list[str]:
    if domains:
        # One query per portal, with the strongest keywords.
        words = " OR ".join(f'"{k}"' for k in profile.keywords[:3])
        return [f"site:{d} {words}"[:256] for d in domains[:MAX_SEARCHES]]
    countries = [COUNTRY_WORDS.get(c.upper(), (c,))[0] for c in profile.countries][:3] or [""]
    queries: list[str] = []
    for keyword in profile.keywords[:4]:
        arabic = not keyword.isascii()
        word = "مناقصة" if arabic else "tender"
        for country in countries:
            queries.append(f"{keyword} {word} {'' if arabic else country}".strip()[:128])
    return queries[:MAX_SEARCHES]


def parse_opportunities(text: str) -> list[dict[str, Any]]:
    matches = _RESULT.findall(text or "")
    if not matches:
        raise AIDiscoveryError("MALFORMED_RESPONSE")
    try:
        payload = extract_json_object(matches[-1])
    except ValueError:
        raise AIDiscoveryError("MALFORMED_RESPONSE") from None
    items = payload.get("opportunities") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise AIDiscoveryError("MALFORMED_RESPONSE")
    return [item for item in items if isinstance(item, dict)]


def keyword_score(
    text: str, keywords: Iterable[str], exclude: Iterable[str]
) -> tuple[int, list[str]]:
    """A plain score for items no AI looked at: share of keywords found, 0 if excluded."""
    haystack = (text or "").lower()
    if any(word.strip() and word.strip().lower() in haystack for word in exclude):
        return 0, []
    words = [k.strip().lower() for k in keywords if k.strip()]
    if not words:
        return 50, []
    hits = [w for w in words if w in haystack]
    if not hits:
        return 0, []
    # One strong keyword already makes an item worth a look; more raise the score.
    return min(100, 65 + 10 * (len(hits) - 1)), hits


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
