"""Buying signals from the company's own website, kept with the exact page and sentence.

The detector reads the homepage and a few same-site pages a buyer signal usually lives on
(careers, news, media, about), and matches the playbook's English and Arabic patterns. Each hit
is stored as a company fact ``signal:<id>`` with an Evidence row holding the page URL and the
quoted sentence, so a person can open the page and check it. Nothing is inferred: no match, no
signal. A quote that only mentions years before last year is kept but marked stale, and stale
signals do not count in the lead score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.playbooks import Playbook, normalize, playbook_for_product
from marketingiq.application.role_resolver import _ARABIC_DIACRITICS
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import (
    Company,
    CompanyFact,
    CompanyIdentifier,
    DataClassification,
    DataSource,
    Evidence,
    OrganizationCompany,
    Product,
    RedistributionStatus,
)
from marketingiq.domain.providers import ProviderError

MODEL_VERSION = "buying-signals-v1"
MAX_PAGES = 6
QUOTE_CHARS = 280
MIN_QUOTE_WORDS = 6  # shorter matches are menu labels or headings, not statements
DEFAULT_PAGE_HINTS = (
    "careers", "jobs", "join", "news", "media", "press", "about", "tender", "procurement",
    "وظائف", "التوظيف", "اخبار", "الاخبار", "المركز الاعلامي", "من نحن", "مناقصات",
)  # fmt: skip
_SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}
_BLOCK_TAGS = {
    "p",
    "div",
    "li",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "section",
    "article",
}


@dataclass(frozen=True)
class PageText:
    url: str
    text: str
    retrieved_at: datetime


@dataclass(frozen=True)
class SignalHit:
    signal_id: str
    label: str
    tier: int
    quote: str
    url: str
    retrieved_at: datetime
    years: tuple[int, ...]
    stale: bool

    def as_value(self) -> dict[str, Any]:
        return {
            "signal": self.signal_id,
            "label": self.label,
            "quote": self.quote,
            "page_url": self.url,
            "years_mentioned": list(self.years),
            "stale": self.stale,
        }


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip = 0
        self._href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._link_text = []

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a" and self._href:
            self.links.append((self._href, " ".join(self._link_text).strip()))
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        self.parts.append(data)
        if self._href is not None:
            self._link_text.append(data.strip())

    def text(self) -> str:
        joined = "".join(self.parts)
        lines = (" ".join(line.split()) for line in joined.splitlines())
        return "\n".join(line for line in lines if line)


def page_text(html: str) -> tuple[str, list[tuple[str, str]]]:
    parser = _TextParser()
    parser.feed(html or "")
    return parser.text(), parser.links


def _normalized_with_positions(text: str) -> tuple[str, list[int]]:
    """Lower-case, Arabic-normalised text plus each character's index in the original."""
    out, positions = [], []
    for index, char in enumerate(text):
        if _ARABIC_DIACRITICS.match(char):
            continue
        mapped = normalize(char)
        for piece in mapped:
            out.append(piece)
            positions.append(index)
    return "".join(out), positions


def _quote(text: str, start: int, end: int) -> str:
    left = max(text.rfind(mark, 0, start) for mark in (".", "!", "?", "\n", "؟", "。"))
    right_candidates = [
        i for mark in (".", "!", "?", "\n", "؟") if (i := text.find(mark, end)) != -1
    ]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    left = left + 1 if left >= 0 else 0
    if start - left > QUOTE_CHARS // 2:
        left = start - QUOTE_CHARS // 2
    if right - end > QUOTE_CHARS // 2:
        right = end + QUOTE_CHARS // 2
    return " ".join(text[left:right].split())[:QUOTE_CHARS]


def detect(
    pages: list[PageText], definitions: list[dict[str, Any]], now: datetime
) -> list[SignalHit]:
    """First fresh match per signal (falling back to a stale one), with its quote and URL."""
    hits: list[SignalHit] = []
    prepared = [(page, *_normalized_with_positions(page.text)) for page in pages]
    for definition in definitions:
        patterns = [re.compile(p, re.I) for p in definition.get("en", [])]
        patterns += [re.compile(normalize(p)) for p in definition.get("ar", [])]
        best: SignalHit | None = None
        for page, normalized, positions in prepared:
            for pattern in patterns:
                for match in pattern.finditer(normalized):
                    if match.end() <= match.start():
                        continue
                    start = positions[match.start()]
                    end = positions[match.end() - 1] + 1
                    quote = _quote(page.text, start, end)
                    if len(quote.split()) < MIN_QUOTE_WORDS:
                        continue
                    years = tuple(sorted({int(y) for y in re.findall(r"\b(20\d{2})\b", quote)}))
                    stale = bool(years) and max(years) < now.year - 1
                    hit = SignalHit(
                        definition["id"], definition["label"], int(definition["tier"]), quote,
                        page.url, page.retrieved_at, years, stale,
                    )  # fmt: skip
                    if not stale:
                        best = hit
                        break
                    best = best or hit
                if best is not None and not best.stale:
                    break
            if best is not None and not best.stale:
                break
        if best is not None:
            hits.append(best)
    return hits


def company_domain(session: Session, company_id: str) -> str | None:
    value = session.scalar(
        select(CompanyIdentifier.normalized_value).where(
            CompanyIdentifier.company_id == company_id,
            CompanyIdentifier.kind == "DOMAIN",
            CompanyIdentifier.is_primary.is_(True),
        )
    )
    return (value or "").strip().lower() or None


class BuyingSignalService:
    def __init__(self, session: Session, tenant: TenantContext, public_provider, now=None):
        self.session = session
        self.tenant = tenant
        self.public = public_provider
        self.now = now or datetime.now(UTC)

    # ------------------------------------------------------------------ public API
    def refresh(self, relationship_id: str, product_id: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.RUN_PUBLIC_RESEARCH)
        rel, company, playbook = self._scope(relationship_id, product_id)
        domain = company_domain(self.session, company.id)
        if not domain:
            raise ConflictError("COMPANY_DOMAIN_REQUIRED")
        pages, errors = self.read_site(domain, playbook)
        hits = detect(pages, playbook.signal_definitions(), self.now)
        self._store(company, playbook, hits)
        return {
            "playbook": playbook.ref,
            "pages_read": [page.url for page in pages],
            "page_errors": errors,
            "signals": self.current(company.id),
        }

    def current(self, company_id: str) -> list[dict[str, Any]]:
        """Signals in force for the company, newest first, each with its source URL."""
        facts = self.session.scalars(
            select(CompanyFact)
            .where(
                CompanyFact.company_id == company_id,
                CompanyFact.fact_key.like("signal:%"),
                or_(
                    CompanyFact.organization_id.is_(None),
                    CompanyFact.organization_id == self.tenant.organization_id,
                ),
                or_(CompanyFact.valid_until.is_(None), CompanyFact.valid_until > self.now),
            )
            .order_by(CompanyFact.observed_at.desc())
        )
        seen, out = set(), []
        for fact in facts:
            value = dict(fact.value or {})
            if value.get("signal") in seen:
                continue
            seen.add(value.get("signal"))
            evidence = fact.evidences[0] if fact.evidences else None
            out.append(
                {
                    **value,
                    "fact_id": fact.id,
                    "observed_at": fact.observed_at,
                    "source_url": evidence.reference_url if evidence else value.get("page_url"),
                }
            )
        return out

    # ------------------------------------------------------------------ reading the site
    def read_site(self, domain: str, playbook: Playbook) -> tuple[list[PageText], list[str]]:
        hints = {
            normalize(h) for d in playbook.signal_definitions() for h in d.get("page_hints", [])
        }
        hints |= {normalize(h) for h in DEFAULT_PAGE_HINTS}
        pages, errors = [], []
        allowed = {domain, f"www.{domain}"}
        try:
            url, html, retrieved = self.public._fetch(f"https://{domain}/", allowed_hosts=allowed)
        except ProviderError as error:
            return [], [f"https://{domain}/: {error}"[:200]]
        text, links = page_text(html)
        pages.append(PageText(url, text, retrieved))
        queue: list[str] = []
        for href, label in links:
            candidate = urljoin(url, href or "")
            parts = urlsplit(candidate)
            if parts.scheme not in {"http", "https"} or parts.hostname not in allowed:
                continue
            clean = candidate.split("#")[0]
            if clean in queue or clean.rstrip("/") == url.rstrip("/"):
                continue
            haystack = normalize(f"{label} {parts.path}")
            if any(hint in haystack for hint in hints):
                queue.append(candidate.split("#")[0])
        for candidate in queue[: MAX_PAGES - 1]:
            try:
                page_url, page_html, page_retrieved = self.public._fetch(
                    candidate, allowed_hosts=allowed
                )
            except ProviderError as error:
                errors.append(f"{candidate}: {error}"[:200])
                continue
            if any(p.url.rstrip("/") == page_url.rstrip("/") for p in pages):
                continue
            pages.append(PageText(page_url, page_text(page_html)[0], page_retrieved))
        return pages, errors

    # ------------------------------------------------------------------ storage
    def _store(self, company: Company, playbook: Playbook, hits: list[SignalHit]) -> None:
        checked = {d["id"] for d in playbook.signal_definitions()}
        for fact in self.session.scalars(
            select(CompanyFact).where(
                CompanyFact.company_id == company.id,
                CompanyFact.organization_id == self.tenant.organization_id,
                CompanyFact.fact_key.in_([f"signal:{s}" for s in checked]),
                or_(CompanyFact.valid_until.is_(None), CompanyFact.valid_until > self.now),
            )
        ):
            fact.valid_until = self.now  # superseded by this check
        source = self._source()
        library = {d["id"]: d for d in playbook.signal_definitions()}
        for hit in hits:
            max_age = int(playbook.scoring["signals"].get("stale_after_days", 365))
            fact = CompanyFact(
                company_id=company.id,
                organization_id=self.tenant.organization_id,
                fact_key=f"signal:{hit.signal_id}",
                value=hit.as_value() | {"label": library[hit.signal_id]["label"]},
                classification=DataClassification.PUBLIC_EVIDENCE,
                redistribution_status=RedistributionStatus.INTERNAL_ONLY,
                confidence=60 if hit.stale else 75,
                observed_at=hit.retrieved_at,
                valid_until=self.now + timedelta(days=max_age),
                model_version=MODEL_VERSION,
            )
            fact.evidences.append(
                Evidence(
                    data_source_id=source.id,
                    reference_url=hit.url,
                    reference_text=hit.quote,
                    retrieved_at=hit.retrieved_at,
                )
            )
            self.session.add(fact)
        self.session.flush()

    def _source(self) -> DataSource:
        source = self.session.scalar(
            select(DataSource).where(
                DataSource.provider_key == "PUBLIC_WEB", DataSource.external_reference.is_(None)
            )
        )
        if source is None:
            source = DataSource(provider_key="PUBLIC_WEB", display_name="Public company website")
            self.session.add(source)
            self.session.flush()
        return source

    def _scope(self, relationship_id: str, product_id: str):
        rel = self.session.scalar(
            select(OrganizationCompany).where(
                OrganizationCompany.id == relationship_id,
                OrganizationCompany.organization_id == self.tenant.organization_id,
            )
        )
        product = self.session.scalar(
            select(Product).where(
                Product.id == product_id, Product.organization_id == self.tenant.organization_id
            )
        )
        if rel is None or product is None:
            raise NotFoundError("Company or product not found")
        playbook = playbook_for_product(product.name, product.slug)
        if playbook is None:
            raise ConflictError("PLAYBOOK_NOT_FOUND")
        company = self.session.get(Company, rel.company_id)
        return rel, company, playbook
