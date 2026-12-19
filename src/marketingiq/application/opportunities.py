"""Opportunity radar: find open tenders and buying signals that match what an organization sells.

One profile per product (keywords in English and Arabic, countries, words to exclude, which
sources to use). Running a profile asks each source, drops items already seen, scores the rest
and keeps those at or above the profile's minimum score. A daily job runs active profiles and
emails organization admins a short digest of new finds.

Tenders are for tracking and bidding: they are never fed to automated outreach, because public
procurement usually forbids contacting the buyer outside the official channel during a tender.
Signals (a new terminal, an expansion) can be added to companies like any other prospect.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.plans import AI, ensure_allowance, within_allowance
from marketingiq.application.prompt_runner import PromptRunError, PromptRunner
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import (
    AuditLog,
    MembershipRole,
    Organization,
    OrganizationMembership,
    Product,
    User,
)
from marketingiq.domain.opportunities import (
    Opportunity,
    OpportunityKind,
    OpportunityProfile,
    OpportunitySource,
    OpportunityStatus,
)
from marketingiq.domain.providers import ProviderError
from marketingiq.infrastructure.opportunity_sources import (
    PROMPT_VERSION,
    AIOpportunitySearch,
    FoundOpportunity,
    SearchOutcome,
    SellerProfile,
    WorldBankNotices,
    keyword_score,
)
from marketingiq.prompts import load_prompt

log = logging.getLogger(__name__)

OPPORTUNITY_AI_ACTION = "opportunity_radar.ai_search"
MAX_KEYWORDS = 30
MAX_COUNTRIES = 15
RUN_EVERY = timedelta(hours=20)
AI_FAILURES = {
    "INSUFFICIENT_BALANCE": "failed: the AI provider account has no credit left. Add credit in "
    "the provider's billing settings; the radar tries again on its next run.",
    "AUTHENTICATION_ERROR": "failed: the AI provider rejected the API key.",
    "RATE_LIMITED": "failed: the AI provider is limiting requests right now; it will try again.",
}
DEFAULT_SOURCES = [
    OpportunitySource.TENDER_PORTALS.value,
    OpportunitySource.WORLD_BANK.value,
    OpportunitySource.AI_WEB.value,
]
OPEN_STATUSES = {
    OpportunityStatus.NEW.value,
    OpportunityStatus.WATCHING.value,
    OpportunityStatus.PURSUING.value,
    OpportunityStatus.BID_SUBMITTED.value,
}


@dataclass
class Sources:
    world_bank: Any
    ai: Any


def default_sources() -> Sources:
    return Sources(WorldBankNotices(), AIOpportunitySearch())


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _words(values: Any, limit: int, length: int = 80) -> list[str]:
    out: list[str] = []
    for value in values or []:
        if not isinstance(value, str):
            continue
        word = " ".join(value.split())[:length]
        if word and word.lower() not in {w.lower() for w in out}:
            out.append(word)
    return out[:limit]


class OpportunityService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        *,
        sources: Sources | None = None,
        runner: PromptRunner | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self._sources = sources
        self._runner = runner
        self.clock = clock
        self._ai_skip_reason = ""

    @property
    def org_id(self) -> str:
        return self.tenant.organization_id

    @property
    def sources(self) -> Sources:
        if self._sources is None:
            self._sources = default_sources()
        return self._sources

    # ------------------------------------------------------------------ profiles

    def list_profiles(self) -> list[OpportunityProfile]:
        require_permission(self.tenant, Permission.READ)
        return list(
            self.session.scalars(
                select(OpportunityProfile)
                .where(OpportunityProfile.organization_id == self.org_id)
                .order_by(OpportunityProfile.created_at)
            )
        )

    def save_profile(self, product_id: str, values: dict[str, Any]) -> OpportunityProfile:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        product = self._product(product_id)
        profile = self.session.scalar(
            select(OpportunityProfile).where(
                OpportunityProfile.organization_id == self.org_id,
                OpportunityProfile.product_id == product.id,
            )
        )
        if profile is None:
            profile = OpportunityProfile(
                organization_id=self.org_id,
                product_id=product.id,
                keywords=[],
                exclude_keywords=[],
                countries=[],
                sources=list(DEFAULT_SOURCES),
            )
            self.session.add(profile)
        if "keywords" in values:
            profile.keywords = _words(values["keywords"], MAX_KEYWORDS)
        if "exclude_keywords" in values:
            profile.exclude_keywords = _words(values["exclude_keywords"], MAX_KEYWORDS)
        if "countries" in values:
            profile.countries = [c.upper() for c in _words(values["countries"], MAX_COUNTRIES, 2)]
        if "sources" in values:
            allowed = {s.value for s in OpportunitySource}
            profile.sources = [s for s in _words(values["sources"], 5) if s in allowed]
        if values.get("min_score") is not None:
            profile.min_score = max(0, min(100, int(values["min_score"])))
        for flag in ("active", "digest"):
            if values.get(flag) is not None:
                setattr(profile, flag, bool(values[flag]))
        if not profile.keywords:
            raise ConflictError("OPPORTUNITY_KEYWORDS_REQUIRED")
        if not profile.sources:
            raise ConflictError("OPPORTUNITY_SOURCES_REQUIRED")
        self.session.flush()
        return profile

    def delete_profile(self, profile_id: str) -> None:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        self.session.delete(self._profile(profile_id))
        self.session.flush()

    def suggest_keywords(self, product_id: str) -> dict[str, list[str]]:
        """Search words for a product, written by AI from its description (not saved)."""
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        product = self._product(product_id)
        runner = self._runner or PromptRunner.from_env()
        if not runner.configured:
            raise ConflictError("AI_NOT_CONFIGURED")
        ensure_allowance(self.session, self.org_id, AI)
        try:
            result = runner.run(
                load_prompt("opportunity-keywords"),
                {
                    "product": product.name,
                    "description": (product.description or "")[:2000],
                    "value_proposition": (product.value_proposition or "")[:1000],
                },
                max_tokens=700,
            )
        except PromptRunError as error:
            raise ConflictError(f"AI_{error.code}") from None
        self._log_ai(
            product.id,
            {
                "context": "keywords",
                "searches": 0,
                "prompt": result.prompt_ref,
                "input_tokens": result.input_tokens or 0,
                "output_tokens": result.output_tokens or 0,
            },
        )
        return {
            "keywords": _words(result.data.get("keywords"), MAX_KEYWORDS),
            "exclude_keywords": _words(result.data.get("exclude_keywords"), 10),
        }

    # ------------------------------------------------------------------ running

    def run_profile(self, profile_id: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.RUN_PUBLIC_RESEARCH)
        profile = self._profile(profile_id)
        product = self._product(profile.product_id)
        now = self.clock()
        notes: list[str] = []
        found: list[FoundOpportunity] = []

        if OpportunitySource.WORLD_BANK.value in profile.sources:
            outcome = self.sources.world_bank.search(profile.keywords, profile.countries, now)
            found.extend(outcome.items)
            notes.extend(outcome.notes)

        for source, portals in (
            (OpportunitySource.TENDER_PORTALS.value, True),
            (OpportunitySource.AI_WEB.value, False),
        ):
            if source not in profile.sources:
                continue
            outcome = self._ai_search(profile, product, now, portals=portals)
            label = "Tender portals" if portals else "AI web search"
            if outcome is not None:
                found.extend(outcome.items)
                notes.extend(f"{label}: {n.split(': ', 1)[-1]}" for n in outcome.notes)
            else:
                notes.append(f"{label}: {self._ai_skip_reason}")

        added: list[Opportunity] = []
        skipped_low = 0
        for item in found:
            score, reason = self._score(item, profile)
            if score < profile.min_score:
                skipped_low += 1
                continue
            stored = self._store(item, profile, score, reason)
            if stored is not None:
                added.append(stored)
        summary = {
            "found": len(found),
            "added": len(added),
            "below_min_score": skipped_low,
            "notes": notes[:10],
            "ran_at": now.isoformat(),
        }
        profile.last_run_at = now
        profile.last_run_summary = summary
        self.session.flush()
        return summary

    def _ai_search(
        self, profile: OpportunityProfile, product: Product, now: datetime, *, portals: bool
    ) -> SearchOutcome | None:
        ai = self.sources.ai
        if not ai.configured:
            self._ai_skip_reason = "skipped: no AI provider is set up."
            return None
        if not within_allowance(self.session, self.org_id, AI, now):
            self._ai_skip_reason = "skipped: this month's AI allowance is used up."
            return None
        # Count the search before it starts, so a failed search still uses allowance.
        entry = self._log_ai(
            profile.id, {"context": "radar-portals" if portals else "radar", "status": "started"}
        )
        seller = SellerProfile(
            product_name=product.name,
            offer=" ".join(
                part for part in (product.value_proposition, product.description) if part
            ),
            keywords=tuple(profile.keywords),
            exclude_keywords=tuple(profile.exclude_keywords),
            countries=tuple(profile.countries),
        )
        try:
            outcome = ai.search(seller, now, portals=portals)
        except ProviderError as error:
            category = getattr(error, "category", "ERROR")
            entry.metadata_json = {**entry.metadata_json, "status": "failed", "error": category}
            self._ai_skip_reason = AI_FAILURES.get(
                category, f"failed ({category}); it will try again."
            )
            return None
        entry.metadata_json = {
            **entry.metadata_json,
            "status": "done",
            "prompt": PROMPT_VERSION,
            "searches": outcome.searches,
            "input_tokens": outcome.input_tokens,
            "output_tokens": outcome.output_tokens,
            "found": len(outcome.items),
        }
        return outcome

    def _score(self, item: FoundOpportunity, profile: OpportunityProfile) -> tuple[int, str]:
        text = " ".join(p for p in (item.title, item.summary or "", item.buyer_name or "") if p)
        lowered = text.lower()
        # Exclusion words always win, even over the AI's estimate.
        if any(w.strip() and w.strip().lower() in lowered for w in profile.exclude_keywords):
            return 0, "Matches an excluded word."
        if item.fit_score is not None:
            return item.fit_score, item.fit_reason or "Suggested by AI web search."
        score, hits = keyword_score(text, profile.keywords, ())
        if not hits:
            return 0, "No search word found in the notice."
        return score, "Mentions: " + ", ".join(hits[:5])

    def _store(
        self, item: FoundOpportunity, profile: OpportunityProfile, score: int, reason: str
    ) -> Opportunity | None:
        key = item.dedupe_key
        exists = self.session.scalar(
            select(Opportunity.id).where(
                Opportunity.organization_id == self.org_id, Opportunity.dedupe_key == key
            )
        )
        if exists:
            return None
        row = Opportunity(
            organization_id=self.org_id,
            profile_id=profile.id,
            product_id=profile.product_id,
            source=item.source,
            kind=item.kind,
            dedupe_key=key,
            external_id=item.external_id,
            title=item.title[:500],
            buyer_name=item.buyer_name,
            buyer_domain=item.buyer_domain,
            country=item.country,
            url=item.url,
            published_at=item.published_at,
            deadline_at=item.deadline_at,
            value_text=item.value_text,
            summary=item.summary,
            fit_score=score,
            fit_reason=reason[:600],
            status=OpportunityStatus.NEW.value,
        )
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError:
            return None
        return row

    # ------------------------------------------------------------------ worldwide tenders

    def run_global(self, profile_id: str, global_sources: Any = None) -> dict[str, Any]:
        """Worldwide tenders from free official sources for one product, at most once a day."""
        from marketingiq.infrastructure.global_tenders import (
            default_global_sources,
            run_sources,
        )

        require_permission(self.tenant, Permission.RUN_PUBLIC_RESEARCH)
        profile = self._profile(profile_id)
        now = self.clock()
        last = _aware(profile.global_last_run_at)
        if last is not None and now - last < RUN_EVERY:
            raise ConflictError("GLOBAL_TENDERS_ALREADY_FETCHED_TODAY")
        found, notes = run_sources(
            global_sources or default_global_sources(), profile.keywords, now
        )
        added = low = 0
        seen: set[str] = set()
        for item in found:
            if item.dedupe_key in seen:
                continue
            seen.add(item.dedupe_key)
            score, reason = self._score(item, profile)
            if score == 0 and item.source == "TED" and reason.startswith("No search word"):
                # TED matched the words in the full notice, often in another language.
                score, reason = 60, "A search word appears in the full notice (TED full text)."
            if score < profile.min_score:
                low += 1
                continue
            if self._store(item, profile, score, reason) is not None:
                added += 1
        summary = {
            "found": len(seen),
            "added": added,
            "below_min_score": low,
            "notes": notes[:10],
            "ran_at": now.isoformat(),
        }
        profile.global_last_run_at = now
        profile.global_last_run_summary = summary
        self.session.flush()
        return summary

    # ------------------------------------------------------------------ the list

    def list(
        self,
        *,
        status: str | None = None,
        kind: str | None = None,
        product_id: str | None = None,
        query: str | None = None,
        limit: int = 200,
        scope: str | None = None,
        source: str | None = None,
    ) -> list[Opportunity]:
        """``scope`` "global" lists worldwide tenders, "radar" everything else."""
        from marketingiq.infrastructure.global_tenders import GLOBAL_SOURCES

        require_permission(self.tenant, Permission.READ)
        stmt = select(Opportunity).where(Opportunity.organization_id == self.org_id)
        if scope == "global":
            stmt = stmt.where(Opportunity.source.in_(GLOBAL_SOURCES))
        elif scope == "radar":
            stmt = stmt.where(Opportunity.source.not_in(GLOBAL_SOURCES))
        if source:
            stmt = stmt.where(Opportunity.source == source)
        if status == "OPEN":
            stmt = stmt.where(Opportunity.status.in_(OPEN_STATUSES))
        elif status:
            stmt = stmt.where(Opportunity.status == status)
        if kind:
            stmt = stmt.where(Opportunity.kind == kind)
        if product_id:
            stmt = stmt.where(Opportunity.product_id == product_id)
        if query and query.strip():
            like = f"%{query.strip()[:80]}%"
            stmt = stmt.where(
                or_(
                    Opportunity.title.ilike(like),
                    Opportunity.buyer_name.ilike(like),
                    Opportunity.summary.ilike(like),
                )
            )
        stmt = stmt.order_by(Opportunity.fit_score.desc(), Opportunity.created_at.desc())
        return list(self.session.scalars(stmt.limit(max(1, min(500, limit)))))

    def update(self, opportunity_id: str, values: dict[str, Any]) -> Opportunity:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        row = self._opportunity(opportunity_id)
        if "status" in values and values["status"] is not None:
            if values["status"] not in {s.value for s in OpportunityStatus}:
                raise ConflictError("OPPORTUNITY_STATUS_INVALID")
            row.status = values["status"]
        if "notes" in values:
            row.notes = (values["notes"] or "").strip()[:5000] or None
        self.session.flush()
        return row

    def add_to_companies(self, opportunity_id: str, domain: str | None = None) -> Opportunity:
        """Add the buyer behind a signal to the organization's companies."""
        from marketingiq.application.companies import CompanyService

        require_permission(self.tenant, Permission.WRITE_CATALOG)
        row = self._opportunity(opportunity_id)
        if row.kind == OpportunityKind.TENDER.value:
            raise ConflictError("OPPORTUNITY_TENDER_NOT_FOR_OUTREACH")
        chosen = (domain or row.buyer_domain or "").strip().lower()
        if not chosen:
            raise ConflictError("OPPORTUNITY_DOMAIN_REQUIRED")
        company = CompanyService(self.session, self.tenant).attach_company(
            domain=chosen,
            canonical_name=row.buyer_name or chosen,
            private_notes=f"From opportunity radar: {row.title[:300]}"
            + (f"\n{row.url}" if row.url else ""),
        )
        row.organization_company_id = company.id
        row.buyer_domain = chosen
        if row.status == OpportunityStatus.NEW.value:
            row.status = OpportunityStatus.PURSUING.value
        self.session.flush()
        return row

    def companies_for_agent(
        self, opportunity_ids: list[str], domains: dict[str, str] | None = None
    ) -> tuple[str, list[dict[str, Any]]]:
        """Buying signals made ready for a campaign-agent run: (product_id, companies).

        Each signal's buyer is added to companies if it isn't yet. All signals must be for the
        same product, because one run drafts for one product.
        """
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        rows = [self._opportunity(oid) for oid in dict.fromkeys(opportunity_ids)]
        if not rows:
            raise ConflictError("OPPORTUNITY_NONE_SELECTED")
        products = {row.product_id for row in rows}
        if len(products) != 1 or None in products:
            raise ConflictError("OPPORTUNITY_MIXED_PRODUCTS")
        companies = []
        for row in rows:
            if row.kind == OpportunityKind.TENDER.value:
                raise ConflictError("OPPORTUNITY_TENDER_NOT_FOR_OUTREACH")
            if not row.organization_company_id:
                self.add_to_companies(row.id, (domains or {}).get(row.id))
            elif row.status == OpportunityStatus.NEW.value:
                row.status = OpportunityStatus.PURSUING.value
            companies.append(
                {
                    "relationship_id": row.organization_company_id,
                    "company": row.buyer_name or row.buyer_domain,
                    "domain": row.buyer_domain,
                    "found_because": f"Opportunity radar: {row.title}"
                    + (f" ({row.fit_reason})" if row.fit_reason else ""),
                    "source_urls": [row.url] if row.url else [],
                }
            )
        self.session.flush()
        return products.pop(), companies

    # ------------------------------------------------------------------ helpers

    def _log_ai(self, entity_id: str, metadata: dict[str, Any]) -> AuditLog:
        entry = AuditLog(
            organization_id=self.org_id,
            actor_user_id=self.tenant.actor_user_id or None,
            action=OPPORTUNITY_AI_ACTION,
            entity_type="opportunity_profile",
            entity_id=entity_id,
            metadata_json=metadata,
            created_at=self.clock(),
        )
        self.session.add(entry)
        self.session.flush()
        return entry

    def _product(self, product_id: str) -> Product:
        from marketingiq.application.access import ensure_product_allowed

        ensure_product_allowed(self.tenant, product_id)
        product = self.session.scalar(
            select(Product).where(Product.id == product_id, Product.organization_id == self.org_id)
        )
        if product is None:
            raise NotFoundError("Product not found")
        return product

    def _profile(self, profile_id: str) -> OpportunityProfile:
        profile = self.session.scalar(
            select(OpportunityProfile).where(
                OpportunityProfile.id == profile_id,
                OpportunityProfile.organization_id == self.org_id,
            )
        )
        if profile is None:
            raise NotFoundError("Opportunity profile not found")
        return profile

    def _opportunity(self, opportunity_id: str) -> Opportunity:
        row = self.session.scalar(
            select(Opportunity).where(
                Opportunity.id == opportunity_id, Opportunity.organization_id == self.org_id
            )
        )
        if row is None:
            raise NotFoundError("Opportunity not found")
        return row


def profile_output(profile: OpportunityProfile, product_name: str | None = None) -> dict[str, Any]:
    return {
        "id": profile.id,
        "product_id": profile.product_id,
        "product_name": product_name,
        "keywords": profile.keywords or [],
        "exclude_keywords": profile.exclude_keywords or [],
        "countries": profile.countries or [],
        "sources": profile.sources or [],
        "min_score": profile.min_score,
        "active": profile.active,
        "digest": profile.digest,
        "last_run_at": profile.last_run_at,
        "last_run_summary": profile.last_run_summary,
        "global_last_run_at": profile.global_last_run_at,
        "global_last_run_summary": profile.global_last_run_summary,
    }


def opportunity_output(row: Opportunity) -> dict[str, Any]:
    return {
        "id": row.id,
        "profile_id": row.profile_id,
        "product_id": row.product_id,
        "source": row.source,
        "kind": row.kind,
        "title": row.title,
        "buyer_name": row.buyer_name,
        "buyer_domain": row.buyer_domain,
        "country": row.country,
        "url": row.url,
        "published_at": row.published_at,
        "deadline_at": row.deadline_at,
        "value_text": row.value_text,
        "summary": row.summary,
        "fit_score": row.fit_score,
        "fit_reason": row.fit_reason,
        "status": row.status,
        "notes": row.notes,
        "organization_company_id": row.organization_company_id,
        "created_at": row.created_at,
    }


# ---------------------------------------------------------------------- daily job


def run_due_profiles(
    session: Session,
    *,
    sources: Sources | None = None,
    now: datetime | None = None,
    send_email: Callable[[str, str, str], bool] | None = None,
) -> dict[str, int]:
    """Run every active profile not run in the last 20 hours, then email each org's digest."""
    moment = now or _now()
    shared = sources or default_sources()
    totals = {"profiles": 0, "added": 0, "digests": 0, "failed": 0}
    profiles = list(
        session.scalars(
            select(OpportunityProfile)
            .join(Organization, Organization.id == OpportunityProfile.organization_id)
            .where(OpportunityProfile.active.is_(True), Organization.status == "ACTIVE")
        )
    )
    touched: set[str] = set()
    for profile in profiles:
        last = _aware(profile.last_run_at)
        if last is not None and moment - last < RUN_EVERY:
            continue
        tenant = TenantContext(profile.organization_id, "", MembershipRole.ORGANIZATION_ADMIN)
        service = OpportunityService(session, tenant, sources=shared, clock=lambda: moment)
        try:
            summary = service.run_profile(profile.id)
            session.commit()
        except Exception:  # one organization's failure must not stop the others
            session.rollback()
            log.exception("Opportunity radar failed for profile %s", profile.id)
            totals["failed"] += 1
            continue
        totals["profiles"] += 1
        totals["added"] += int(summary.get("added") or 0)
        touched.add(profile.organization_id)
    for org_id in sorted(touched):
        if send_digest(session, org_id, moment, send_email):
            totals["digests"] += 1
        session.commit()
    return totals


def run_global_tenders(
    session: Session,
    *,
    global_sources: Any = None,
    now: datetime | None = None,
    send_email: Callable[[str, str, str], bool] | None = None,
) -> dict[str, int]:
    """Once a day: worldwide tenders for every active profile (sources fetched once and
    shared), then each organization's digest."""
    from marketingiq.infrastructure.global_tenders import default_global_sources

    moment = now or _now()
    shared = global_sources or default_global_sources()
    totals = {"profiles": 0, "added": 0, "digests": 0, "failed": 0}
    profiles = list(
        session.scalars(
            select(OpportunityProfile)
            .join(Organization, Organization.id == OpportunityProfile.organization_id)
            .where(OpportunityProfile.active.is_(True), Organization.status == "ACTIVE")
        )
    )
    touched: set[str] = set()
    for profile in profiles:
        last = _aware(profile.global_last_run_at)
        if last is not None and moment - last < RUN_EVERY:
            continue
        tenant = TenantContext(profile.organization_id, "", MembershipRole.ORGANIZATION_ADMIN)
        service = OpportunityService(session, tenant, clock=lambda: moment)
        try:
            summary = service.run_global(profile.id, shared)
            session.commit()
        except Exception:  # one organization's failure must not stop the others
            session.rollback()
            log.exception("Global tenders failed for profile %s", profile.id)
            totals["failed"] += 1
            continue
        totals["profiles"] += 1
        totals["added"] += int(summary.get("added") or 0)
        touched.add(profile.organization_id)
    for org_id in sorted(touched):
        if send_digest(session, org_id, moment, send_email):
            totals["digests"] += 1
        session.commit()
    return totals


REMIND_BEFORE = timedelta(days=7)


def send_digest(
    session: Session,
    organization_id: str,
    now: datetime,
    send_email: Callable[[str, str, str], bool] | None = None,
) -> bool:
    """Email the organization's admins the new opportunities not yet announced, and a one-time
    reminder for tenders they kept that close within a week."""
    digest_profiles = {
        p.id
        for p in session.scalars(
            select(OpportunityProfile).where(
                OpportunityProfile.organization_id == organization_id,
                OpportunityProfile.digest.is_(True),
            )
        )
    }
    rows = list(
        session.scalars(
            select(Opportunity)
            .where(
                Opportunity.organization_id == organization_id,
                Opportunity.notified_at.is_(None),
                Opportunity.status == OpportunityStatus.NEW.value,
            )
            .order_by(Opportunity.fit_score.desc())
        )
    )
    rows = [r for r in rows if r.profile_id in digest_profiles]
    closing = [
        r
        for r in session.scalars(
            select(Opportunity)
            .where(
                Opportunity.organization_id == organization_id,
                Opportunity.kind == OpportunityKind.TENDER.value,
                Opportunity.status.in_(
                    [
                        OpportunityStatus.NEW.value,
                        OpportunityStatus.WATCHING.value,
                        OpportunityStatus.PURSUING.value,
                    ]
                ),
                Opportunity.notified_at.is_not(None),
                Opportunity.reminded_at.is_(None),
                Opportunity.deadline_at.is_not(None),
            )
            .order_by(Opportunity.deadline_at)
        )
        if r.profile_id in digest_profiles
        and now <= (_aware(r.deadline_at) or now) <= now + REMIND_BEFORE
    ]
    if not rows and not closing:
        return False
    recipients = list(
        session.scalars(
            select(User.email)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.role == MembershipRole.ORGANIZATION_ADMIN,
                User.is_active.is_(True),
            )
        )
    )
    if not recipients:
        return False
    if send_email is None:
        from marketingiq.application.system_email import send_account_email

        send_email = send_account_email
    if closing:
        _whatsapp_tender_alert(session, organization_id, closing, now)
    subject, body = digest_text(rows, closing, now)
    sent = False
    for address in recipients:
        sent = bool(send_email(address, subject, body)) or sent
    if sent:
        for row in rows:
            row.notified_at = now
        for row in closing:
            row.reminded_at = now
        session.flush()
    return sent


def _whatsapp_tender_alert(
    session: Session, organization_id: str, closing: list[Opportunity], now: datetime
) -> None:
    """Also WhatsApp the admin about tenders closing this week, when alerts are set up."""
    import os

    secret = os.environ.get("AUTH_SECRET", "")
    if not secret:
        return
    try:
        from marketingiq.application.calendar_tokens import TokenCipher
        from marketingiq.application.whatsapp import send_alert

        first = closing[0]
        text = f"{len(closing)} tender{'' if len(closing) == 1 else 's'} closing within a week. "
        text += f"First: {first.title[:150]}, deadline {first.deadline_at:%d %b}."
        send_alert(session, organization_id, "tenders", text, TokenCipher(secret), now)
    except Exception:  # an alert must never stop the email digest
        log.exception("WhatsApp tender alert failed for %s", organization_id)


def digest_text(
    rows: list[Opportunity], closing: list[Opportunity] | None = None, now: datetime | None = None
) -> tuple[str, str]:
    from marketingiq.branding import load_brand

    brand = load_brand()
    closing = closing or []
    moment = now or _now()
    from marketingiq.infrastructure.global_tenders import GLOBAL_SOURCES

    worldwide = [r for r in rows if r.source in GLOBAL_SOURCES]
    tenders = [
        r for r in rows if r.kind == OpportunityKind.TENDER.value and r.source not in GLOBAL_SOURCES
    ]
    signals = [r for r in rows if r.kind != OpportunityKind.TENDER.value]
    if rows:
        subject = f"{len(rows)} new opportunit{'y' if len(rows) == 1 else 'ies'} found"
        if closing:
            subject += f", {len(closing)} closing soon"
    else:
        subject = f"{len(closing)} tender{'' if len(closing) == 1 else 's'} closing this week"
    lines: list[str] = []
    if closing:
        lines += ["Closing within a week", ""]
        for row in closing[:15]:
            left = max(0, ((_aware(row.deadline_at) or moment) - moment).days)
            when = "today" if left == 0 else f"{left} day{'' if left == 1 else 's'} left"
            lines.append(f"- {row.title} (deadline {row.deadline_at:%d %b %Y}, {when})")
            if row.url:
                lines.append(f"  {row.url}")
        lines.append("")
    if rows:
        lines += [
            f"The opportunity radar found {len(rows)} new item(s) that match your products.",
            "",
        ]
    for title, group in (
        ("Open tenders", tenders),
        ("Buying signals", signals),
        ("Worldwide tenders", worldwide),
    ):
        if not group:
            continue
        lines += [title, ""]
        for row in group[:15]:
            deadline = f", deadline {row.deadline_at:%d %b %Y}" if row.deadline_at else ""
            where = f" ({row.country})" if row.country else ""
            lines.append(f"- [{row.fit_score}] {row.title}{where}{deadline}")
            if row.url:
                lines.append(f"  {row.url}")
        if len(group) > 15:
            lines.append(f"  ...and {len(group) - 15} more")
        lines.append("")
    lines.append(f"Open Opportunities in {brand.name} to watch, pursue or dismiss them.")
    return subject, "\n".join(lines)
