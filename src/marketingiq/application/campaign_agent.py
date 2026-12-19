"""Campaign agent: "contact 5 companies for CardIQ" → finished drafts waiting for approval.

The agent only chains existing MarketingIQ services and keeps their safeguards:

1. Discover companies that fit the product's playbook (AI web search or the configured source),
   each with the URLs it came from.
2. Per company: public research → ICP fit → qualification → decision makers and verified
   emails (paid credits only while the run's budget allows) → buying signals → lead score.
3. Draft the first email for the best-placed decision maker (grounded AI draft; never sent).
4. Stop. A person approves, edits or rejects each draft. Saudi and Egyptian recipients need a
   lawful basis entered at approval (PDPL). Approved emails are queued for the recipient's
   next working hour and sent by ``process_due_sends`` (cron or the agent page).

Work is done in small units (``advance``), so each web request or cron tick stays short.
Nothing is invented: companies without evidence, fit or a verified decision maker are skipped
with the reason.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.application.access import cap_credit_budget
from marketingiq.application.ai_campaigns import GroundedAICampaignService
from marketingiq.application.authorization import (
    Permission,
    has_permission,
    require_permission,
)
from marketingiq.application.buying_signals import BuyingSignalService
from marketingiq.application.campaigns import CampaignDraftService
from marketingiq.application.decision_makers import targeting_block_reason
from marketingiq.application.discovery import CompanyDiscoveryService, normalize_criteria
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.follow_ups import FollowUpService
from marketingiq.application.languages import default_draft_language
from marketingiq.application.lead_scoring import LeadScoringService
from marketingiq.application.local_calendar import next_send_time
from marketingiq.application.orchestration import (
    ACTIONABLE_QUALIFICATION_STATUSES,
    AutomationOrchestrationService,
    OrchestrationStep,
)
from marketingiq.application.outbound import OutboundSenderRegistry, OutboundSendService
from marketingiq.application.playbooks import Playbook, playbook_for_product
from marketingiq.application.research import ProviderRegistry
from marketingiq.application.sequences import consent_countries, strict_consent_countries
from marketingiq.application.signatures import resolve_signature
from marketingiq.application.tenant import TenantContext
from marketingiq.application.unsubscribe import UnsubscribeLinks
from marketingiq.domain.agent import (
    AgentItemStatus,
    AgentRun,
    AgentRunStatus,
    ScheduledSend,
    ScheduledSendStatus,
)
from marketingiq.domain.campaign_ai import CampaignAIGenerationAttempt
from marketingiq.domain.campaigns import CampaignDraft
from marketingiq.domain.decision_makers import ContactStatus, ReviewStatus
from marketingiq.domain.models import (
    AuditLog,
    ContactCandidate,
    ContactEmail,
    EmailVerificationStatus,
    LeadQualification,
    OrganizationCompany,
    OrganizationMembership,
    Product,
    ProductStatus,
    ProviderUsage,
    User,
)
from marketingiq.domain.providers import ProviderError

MAX_TARGET = 50
MAX_CREDIT_BUDGET = 1000
# One Hunter domain search plus the decision-maker email budget (decision_makers.py).
CREDITS_PER_COMPANY = 13
MAX_DISCOVERY_ROUNDS = 3  # per 10 companies asked for (see discovery_rounds_for)
EXTRA_CANDIDATES = 2  # some companies end without a reachable decision maker
MAX_EVENTS = 200
FREE_PROVIDERS = {"PUBLIC_WEB", "PUBLIC_WEB_DRY_RUN"}
ROLE_ORDER = {"economic_buyer": 0, "champion": 1, "evaluator": 2, "user": 3, None: 4}
OPEN_ITEM_STATUSES = {AgentItemStatus.QUEUED, AgentItemStatus.RESEARCHED}
DONE_ITEM_STATUSES = {AgentItemStatus.DRAFT_READY, AgentItemStatus.APPROVED, AgentItemStatus.SENT}
COUNTRY_WORDS = {
    "SA": ("saudi", "ksa", "riyadh", "jeddah", "dammam", "السعودية", "الرياض", "جدة"),
    "AE": ("uae", "emirates", "dubai", "abu dhabi", "الإمارات", "الامارات", "دبي", "ابوظبي"),
    "EG": ("egypt", "cairo", "alexandria", "مصر", "القاهرة", "الإسكندرية"),
    "QA": ("qatar", "doha", "قطر"),
    "KW": ("kuwait", "الكويت"),
    "OM": ("oman", "muscat", "عمان"),
    "BH": ("bahrain", "البحرين"),
}
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}  # fmt: skip


@dataclass
class AgentDependencies:
    provider_registry: ProviderRegistry
    discovery_provider: Any
    extra_discovery_providers: Mapping[str, Any]
    campaign_ai_provider_factory: Callable[[], Any]
    sender_registry: OutboundSenderRegistry
    unsubscribe_links: UnsubscribeLinks | None = None
    preferred_discovery_source: str | None = "AI_WEB_SEARCH"


def parse_instruction(text: str, products: list[Product]) -> dict[str, Any]:
    """Read count, product and countries from a plain instruction (English or Arabic)."""

    raw = (text or "").strip()
    lower = raw.lower()
    count = None
    digits = re.search(r"\b(\d{1,2})\b", lower)
    if digits:
        count = int(digits.group(1))
    else:
        for word, value in NUMBER_WORDS.items():
            if re.search(rf"\b{word}\b", lower):
                count = value
                break
    product = None
    best = 0
    for candidate in products:
        names = {candidate.name.lower(), candidate.slug.lower().replace("-", " ")}
        playbook = playbook_for_product(candidate.name, candidate.slug)
        if playbook:
            names |= {n.lower() for n in playbook.data["product_names"]}
        for name in names:
            compact = name.replace(" ", "")
            if name and (name in lower or compact in lower.replace(" ", "")):
                if len(name) > best:
                    product, best = candidate, len(name)
    countries = [code for code, words in COUNTRY_WORDS.items() if any(w in lower for w in words)]
    return {
        "count": count,
        "product_id": product.id if product else None,
        "product_name": product.name if product else None,
        "countries": countries,
    }


class CampaignAgentService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        deps: AgentDependencies,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.deps = deps
        self.now = now or datetime.now(UTC)

    # ------------------------------------------------------------------ runs
    def interpret(self, instruction: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        return parse_instruction(instruction, self._active_products())

    def start(
        self,
        instruction: str,
        *,
        product_id: str | None = None,
        count: int | None = None,
        countries: list[str] | None = None,
        credit_budget: int | None = None,
        test_variants: bool = True,
    ) -> AgentRun:
        for permission in (
            Permission.IMPORT_COMPANIES,
            Permission.RUN_PUBLIC_RESEARCH,
            Permission.GENERATE_CAMPAIGN_DRAFT,
        ):
            require_permission(self.tenant, permission)
        parsed = parse_instruction(instruction, self._active_products())
        product_id = product_id or parsed["product_id"]
        if not product_id:
            raise ConflictError("AGENT_PRODUCT_REQUIRED")
        product = self._product(product_id)
        if not (product.value_proposition or "").strip():
            raise ConflictError("CAMPAIGN_DRAFT_VALUE_PROPOSITION_REQUIRED")
        target = count or parsed["count"] or 5
        if not 1 <= target <= MAX_TARGET:
            raise ConflictError("AGENT_COUNT_OUT_OF_RANGE")
        if credit_budget is None:
            # Enough for every company to use the full people search, within the maximum.
            credit_budget = min(target * CREDITS_PER_COMPANY, MAX_CREDIT_BUDGET)
        if credit_budget:
            require_permission(self.tenant, Permission.SPEND_PROVIDER_CREDITS)
        if not 0 <= credit_budget <= MAX_CREDIT_BUDGET:
            raise ConflictError("AGENT_BUDGET_OUT_OF_RANGE")
        credit_budget = cap_credit_budget(self.session, self.tenant, credit_budget, self.now)
        chosen = [c.upper() for c in (countries or parsed["countries"] or [])][:6]
        run = AgentRun(
            organization_id=self.tenant.organization_id,
            created_by_user_id=self.tenant.actor_user_id,
            product_id=product.id,
            instruction=(instruction or "").strip()[:2000] or f"Contact {target} companies",
            target_count=target,
            countries=chosen,
            credit_budget=credit_budget,
            credits_used=0,
            discovery_rounds=0,
            status=AgentRunStatus.RUNNING,
            items=[],
            events=[],
            test_variants=test_variants,
        )
        self.session.add(run)
        self.session.flush()
        where = ", ".join(chosen) if chosen else "the playbook's countries"
        self._event(
            run,
            "start",
            f"Find {target} companies for {product.name} in {where}; "
            f"up to {credit_budget} paid credits.",
        )
        self._audit("agent.run.started", run, {"target": target, "budget": credit_budget})
        return run

    def start_with_companies(
        self,
        product_id: str,
        companies: list[dict[str, Any]],
        *,
        instruction: str | None = None,
        credit_budget: int | None = None,
        test_variants: bool = True,
    ) -> AgentRun:
        """A run on companies chosen in advance (for example buying signals from the radar).

        The agent skips its own company search and goes straight to research, decision makers
        and drafts. Each company dict needs relationship_id, company and domain; found_because
        and source_urls show why it was picked.
        """
        for permission in (
            Permission.IMPORT_COMPANIES,
            Permission.RUN_PUBLIC_RESEARCH,
            Permission.GENERATE_CAMPAIGN_DRAFT,
        ):
            require_permission(self.tenant, permission)
        product = self._product(product_id)
        if not (product.value_proposition or "").strip():
            raise ConflictError("CAMPAIGN_DRAFT_VALUE_PROPOSITION_REQUIRED")
        unique: dict[str, dict[str, Any]] = {}
        for company in companies:
            unique.setdefault(company["relationship_id"], company)
        target = len(unique)
        if not 1 <= target <= MAX_TARGET:
            raise ConflictError("AGENT_COUNT_OUT_OF_RANGE")
        if credit_budget is None:
            credit_budget = min(target * CREDITS_PER_COMPANY, MAX_CREDIT_BUDGET)
        if credit_budget:
            require_permission(self.tenant, Permission.SPEND_PROVIDER_CREDITS)
        if not 0 <= credit_budget <= MAX_CREDIT_BUDGET:
            raise ConflictError("AGENT_BUDGET_OUT_OF_RANGE")
        credit_budget = cap_credit_budget(self.session, self.tenant, credit_budget, self.now)
        items = [
            {
                "relationship_id": rel_id,
                "company": c.get("company") or c.get("domain"),
                "domain": c.get("domain"),
                "found_because": (c.get("found_because") or "")[:500],
                # Background the user gave about the company (e.g. its terminal profile).
                "context": (c.get("context") or "")[:600] or None,
                "source_urls": [u for u in (c.get("source_urls") or []) if u][:5],
                "status": AgentItemStatus.QUEUED,
                "note": None,
            }
            for rel_id, c in unique.items()
        ]
        run = AgentRun(
            organization_id=self.tenant.organization_id,
            created_by_user_id=self.tenant.actor_user_id,
            product_id=product.id,
            instruction=(instruction or "").strip()[:2000]
            or f"Contact {target} companies picked by the opportunity radar",
            target_count=target,
            countries=[],
            credit_budget=credit_budget,
            credits_used=0,
            # Companies are given, so the agent never runs its own search.
            discovery_rounds=discovery_rounds_for(target),
            status=AgentRunStatus.RUNNING,
            items=items,
            events=[],
            test_variants=test_variants,
        )
        self.session.add(run)
        self.session.flush()
        self._event(
            run,
            "start",
            f"Work on {target} chosen compan{'y' if target == 1 else 'ies'} for {product.name}; "
            f"up to {credit_budget} paid credits.",
        )
        self._audit(
            "agent.run.started", run, {"target": target, "budget": credit_budget, "given": True}
        )
        return run

    def list(self, limit: int = 20) -> list[AgentRun]:
        require_permission(self.tenant, Permission.READ)
        return list(
            self.session.scalars(
                select(AgentRun)
                .where(AgentRun.organization_id == self.tenant.organization_id)
                .order_by(AgentRun.created_at.desc())
                .limit(max(1, min(limit, 100)))
            )
        )

    def get(self, run_id: str, *, lock: bool = False) -> AgentRun:
        require_permission(self.tenant, Permission.READ)
        query = select(AgentRun).where(
            AgentRun.id == run_id, AgentRun.organization_id == self.tenant.organization_id
        )
        if lock:
            query = query.with_for_update()
        run = self.session.scalar(query)
        if run is None:
            raise NotFoundError("Agent run not found")
        return run

    def resume(self, run_id: str) -> AgentRun:
        """Continue a stopped run from where it left off (finished work is kept)."""
        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        run = self.get(run_id, lock=True)
        if run.status != AgentRunStatus.FAILED:
            raise ConflictError("AGENT_RUN_NOT_STOPPED")
        run.status = AgentRunStatus.RUNNING
        run.error = None
        run.finished_at = None
        run.locked_until = None
        # Give the company search fresh attempts.
        run.events = [e for e in (run.events or []) if e.get("kind") != "discover-retry"]
        self._event(run, "resume", "Resumed; continuing where it stopped.")
        self._audit("agent.run.resumed", run, {})
        return run

    def cancel(self, run_id: str) -> AgentRun:
        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        run = self.get(run_id, lock=True)
        if run.status in {AgentRunStatus.COMPLETED, AgentRunStatus.CANCELLED}:
            return run
        cancelled = 0
        for send in self._sends(run.id, ScheduledSendStatus.SCHEDULED):
            send.status = ScheduledSendStatus.CANCELLED
            cancelled += 1
        items = [dict(i) for i in run.items]
        for item in items:
            if item["status"] == AgentItemStatus.APPROVED:
                item["status"] = AgentItemStatus.REJECTED
                item["note"] = "Run cancelled before sending."
            elif item["status"] in OPEN_ITEM_STATUSES:
                item["status"] = AgentItemStatus.SKIPPED
                item["note"] = "Run cancelled."
        run.items = items
        run.status = AgentRunStatus.CANCELLED
        run.finished_at = self.now
        self._event(run, "cancel", f"Cancelled; {cancelled} scheduled email(s) will not be sent.")
        self._audit("agent.run.cancelled", run, {"cancelled_sends": cancelled})
        return run

    # ------------------------------------------------------------------ work
    def advance(self, run_id: str) -> AgentRun:
        """Do one unit of work (discover, research one company, or draft one email)."""

        run = self.get(run_id, lock=True)
        if run.status != AgentRunStatus.RUNNING:
            return run
        tenant = self._run_tenant(run)
        if tenant is None:
            return self._fail(run, "The person who started this run can no longer run it.")
        self.tenant = tenant
        self._current: str | None = None
        try:
            with self.session.begin_nested():
                self._advance(run)
        except Exception as error:  # the unit is undone; keep the run inspectable
            self.session.refresh(run)
            code = error_code(error)
            item = next((i for i in run.items if i["relationship_id"] == self._current), None)
            if item is None:  # discovery itself failed
                interrupted = sum(1 for e in run.events if e.get("kind") == "discover-retry")
                if _transient(error, code) and interrupted < MAX_DISCOVERY_RETRIES:
                    self._event(
                        run,
                        "discover-retry",
                        f"The company search was interrupted ({code}); trying again shortly.",
                    )
                    return run
                return self._fail(run, f"Stopped: {code}")
            self._skip(run, item, f"Error while working on it ({code}).")
        return run

    def _advance(self, run: AgentRun) -> None:
        playbook, product = self._playbook(run)
        done = sum(1 for i in run.items if i["status"] in DONE_ITEM_STATUSES)
        if done >= run.target_count:
            return self._finish_work(run)
        item = next((i for i in run.items if i["status"] in OPEN_ITEM_STATUSES), None)
        if item is None:
            if run.discovery_rounds >= discovery_rounds_for(run.target_count):
                self._event(
                    run,
                    "discover",
                    f"Stopped looking after {run.discovery_rounds} searches; "
                    f"{done} of {run.target_count} companies have a draft.",
                )
                return self._finish_work(run)
            return self._discover(run, product, playbook, run.target_count - done)
        self._current = item["relationship_id"]
        if item["status"] == AgentItemStatus.QUEUED:
            return self._research(run, item, product)
        return self._draft(run, item, product, playbook)

    def _discover(self, run: AgentRun, product: Product, playbook: Playbook | None, need: int):
        run.discovery_rounds += 1
        service = CompanyDiscoveryService(
            self.session,
            self.tenant,
            self.deps.discovery_provider,
            self.deps.provider_registry,
            now=self.now,
            extra_providers=self.deps.extra_discovery_providers,
        )
        suggested = service.suggest_criteria(product.id)
        countries = (
            run.countries
            or (playbook.icp["countries"] if playbook else [])
            or suggested["countries"]
        )
        segments = playbook.icp["segments"] if playbook else []
        keywords = [k for s in segments for k in s["keywords"] if k.isascii()][:10]
        query = (
            f"Companies that would buy {product.name}: "
            + "; ".join(s["label"] for s in segments[:4])
            if segments
            else f"Companies that would buy {product.name}: {product.value_proposition or ''}"
        )
        criteria = normalize_criteria(
            query=query[:500],
            countries=countries,
            keywords=keywords or suggested["keywords"],
            headcounts=suggested["headcounts"],
        )
        preview = self._preview(run, service, criteria)
        known = {i["domain"] for i in run.items}
        fresh = [
            c for c in preview["companies"] if not c["already_in_list"] and c["domain"] not in known
        ][: need + EXTRA_CANDIDATES]
        if not fresh:
            self._event(
                run,
                "discover",
                f"Search {run.discovery_rounds} found no new companies"
                + (f" ({'; '.join(preview['notes'])})" if preview.get("notes") else "")
                + ".",
            )
            if run.discovery_rounds >= discovery_rounds_for(run.target_count):
                self._finish_work(run)
            return
        added = service.add([{"domain": c["domain"], "name": c["name"]} for c in fresh])
        by_domain = {c["domain"]: c for c in fresh}
        items = list(run.items)
        for rel in added["added"]:
            source_item = by_domain.get(rel.get("domain")) or {}
            items.append(
                {
                    "relationship_id": rel["id"],
                    "company": rel.get("canonical_name") or rel.get("domain"),
                    "domain": rel.get("domain"),
                    "found_because": (source_item.get("rationale") or "")[:500],
                    "source_urls": list(source_item.get("source_urls") or [])[:5],
                    "status": AgentItemStatus.QUEUED,
                    "note": None,
                }
            )
        run.items = items
        self._event(
            run,
            "discover",
            f"Found {len(added['added'])} new companies via {preview['provider_key']}"
            + (f"; {added['already_known']} already in your list" if added["already_known"] else "")
            + ".",
        )

    def _research(self, run: AgentRun, item: dict, product: Product) -> None:
        rel_id = item["relationship_id"]
        started = self.now
        orchestration = AutomationOrchestrationService(
            self.session, self.tenant, self.deps.provider_registry
        )
        # Company facts (industry, size, country) decide qualification; the paid company
        # lookup costs about one credit, so it runs whenever any budget is left.
        enrich = run.credit_budget - run.credits_used >= 1
        if enrich:
            orchestration.execute_step(
                rel_id,
                product.id,
                OrchestrationStep.RESEARCH_PUBLIC,
                allow_provider_credits=True,
            )
        spent = self._credits_since(rel_id, started)
        # People search and email checks can use up to CREDITS_PER_COMPANY.
        allow = run.credit_budget - run.credits_used - spent >= CREDITS_PER_COMPANY
        result = orchestration.run_until_gate(
            rel_id, product.id, allow_provider_credits=allow, max_steps=4
        )
        spent = self._credits_since(rel_id, started)
        run.credits_used += spent
        note = (
            f"Research done ({humanize_stop(result.get('stop_reason'))}); "
            f"{spent} paid credit(s) used."
        )
        if not enrich:
            note += " Paid lookups skipped: the run's credit budget is used up."
        elif not allow:
            note += (
                f" Paid people search skipped: it needs up to {CREDITS_PER_COMPANY} credits and "
                "the budget left is smaller; free sources were used."
            )
        self._update_item(run, rel_id, status=AgentItemStatus.RESEARCHED, note=note)
        self._event(run, "research", f"{item['company']}: {note}")

    def _draft(self, run: AgentRun, item: dict, product: Product, playbook) -> None:
        rel_id = item["relationship_id"]
        qualification = self._latest_qualification(rel_id, product.id)
        if qualification is None or qualification.status not in ACTIONABLE_QUALIFICATION_STATUSES:
            return self._skip(run, item, qualification_reason(qualification, product.name))
        signals: list[dict] = []
        try:
            public = self.deps.provider_registry.get("PUBLIC_WEB")
            signals = BuyingSignalService(self.session, self.tenant, public, self.now).refresh(
                rel_id, product.id
            )["signals"]
        except Exception:  # a blocked website must not stop the run
            signals = []
        score = LeadScoringService(self.session, self.tenant, self.now).score(rel_id, product.id)
        if score["disqualified"]:
            return self._skip(run, item, score["disqualified"])
        contacts = self._ready_contacts(rel_id, qualification, playbook)
        if not contacts:
            return self._skip(
                run, item, "No decision maker with a verified, sendable email was found."
            )
        ai = GroundedAICampaignService(
            self.session, self.tenant, self.deps.campaign_ai_provider_factory(), now=self.now
        )
        draft, contact, last_error = None, None, None
        country = score.get("country")
        language = draft_language_for(country)
        variant = self._next_variant(run, product, signals)
        for candidate in contacts[:3]:
            try:
                with self.session.begin_nested():
                    draft = ai.generate(
                        rel_id,
                        qualification.id,
                        candidate.id,
                        language=language,
                        variant=variant,
                        account_context=item.get("context"),
                    )
                contact = candidate
                break
            except ConflictError as error:
                last_error = error.code
        if draft is None:
            return self._skip(run, item, f"Could not draft an email ({last_error}).")
        state = CampaignDraftService(self.session, self.tenant, now=self.now).effective_state_for(
            draft
        )
        self._update_item(
            run,
            rel_id,
            status=AgentItemStatus.DRAFT_READY,
            note=None,
            draft_id=draft.id,
            contact_id=contact.id,
            contact_name=contact.full_name,
            contact_title=contact.job_title,
            committee_role=playbook.committee_role(contact.job_title) if playbook else None,
            email=self._email(contact.id),
            subject=state["subject"],
            body=state["body"],
            language=language,
            qualification_id=qualification.id,
            **self._draft_origin(draft.id),
            score=score["score"],
            tier=score["tier"],
            country=country,
            needs_lawful_basis=bool(
                country
                and (country in consent_countries() or country in strict_consent_countries())
            ),
            prior_consent_required=bool(country and country in strict_consent_countries()),
            variant=draft.variant,
            ai_tells=(draft.personalization_snapshot or {}).get("ai_tells") or [],
            signals=[
                {"label": s.get("label"), "quote": s.get("quote"), "url": s.get("source_url")}
                for s in signals
                if not s.get("stale")
            ][:3],
        )
        self._event(
            run,
            "draft",
            f"{item['company']}: email drafted for {contact.full_name or 'a decision maker'}"
            f" ({contact.job_title or 'title unknown'}); score {score['score']}, "
            f"tier {score['tier']}. Waiting for your approval.",
        )

    def _finish_work(self, run: AgentRun) -> None:
        waiting = any(i["status"] == AgentItemStatus.DRAFT_READY for i in run.items)
        ready = sum(1 for i in run.items if i["status"] in DONE_ITEM_STATUSES)
        run.status = AgentRunStatus.WAITING_APPROVAL if waiting else AgentRunStatus.COMPLETED
        if not waiting:
            run.finished_at = self.now
        self._event(
            run,
            "done",
            f"Research finished: {ready} draft(s) for {run.target_count} requested; "
            f"{run.credits_used} of {run.credit_budget} paid credits used."
            + (" Review the drafts below." if waiting else ""),
        )
        self._audit("agent.run.work_finished", run, {"drafts": ready})

    # ------------------------------------------------------------------ decisions
    def approve(
        self,
        run_id: str,
        relationship_id: str,
        *,
        subject: str | None = None,
        body: str | None = None,
        lawful_basis: str | None = None,
        lawful_basis_source: str | None = None,
        signature_id: str | None = None,
        media_ids: list[str] | None = None,
    ) -> AgentRun:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        require_permission(self.tenant, Permission.SEND_OUTBOUND_EMAIL)
        run = self.get(run_id, lock=True)
        item = self._item(run, relationship_id)
        if item["status"] != AgentItemStatus.DRAFT_READY:
            raise ConflictError("AGENT_ITEM_NOT_WAITING")
        basis = (lawful_basis or "").strip() or None
        source = (lawful_basis_source or "").strip() or None
        if item.get("needs_lawful_basis") and not (basis and source):
            raise ConflictError("AGENT_LAWFUL_BASIS_REQUIRED")
        if item.get("prior_consent_required") and basis != "CONSENT":
            # Germany and Italy require the person's prior consent even for B2B cold email.
            raise ConflictError("AGENT_PRIOR_CONSENT_REQUIRED")
        if basis and basis not in {"CONSENT", "EXISTING_RELATIONSHIP", "LEGAL_REVIEWED"}:
            raise ConflictError("AGENT_LAWFUL_BASIS_INVALID")
        if signature_id:
            resolve_signature(
                self.session, self.tenant.organization_id, self.tenant.actor_user_id, signature_id
            )
        if media_ids:
            from marketingiq.application.media import email_media

            draft_row = self.session.get(CampaignDraft, item["draft_id"])
            email_media(self.session, self.tenant.organization_id, draft_row.product_id, media_ids)
        drafts = CampaignDraftService(self.session, self.tenant, now=self.now)
        new_subject = (subject or "").strip() or item.get("subject")
        new_body = (body or "").strip() or item.get("body")
        if new_subject != item.get("subject") or new_body != item.get("body"):
            drafts.edit(
                relationship_id,
                item["draft_id"],
                subject=new_subject,
                body=new_body,
                reason="Edited in the campaign agent",
            )
        drafts.approve(relationship_id, item["draft_id"], "Approved in the campaign agent")
        send_at = next_send_time(self.now, item.get("country"))
        send = ScheduledSend(
            organization_id=self.tenant.organization_id,
            agent_run_id=run.id,
            organization_company_id=relationship_id,
            draft_id=item["draft_id"],
            approved_by_user_id=self.tenant.actor_user_id,
            send_at=send_at,
            country=item.get("country"),
            lawful_basis=basis,
            lawful_basis_source=source[:500] if source else None,
            signature_id=signature_id or None,
            media_ids=list(media_ids) if media_ids is not None else None,
            status=ScheduledSendStatus.SCHEDULED,
        )
        self.session.add(send)
        self.session.flush()
        self._update_item(
            run,
            relationship_id,
            status=AgentItemStatus.APPROVED,
            subject=new_subject,
            body=new_body,
            send_at=send_at.isoformat(),
            scheduled_send_id=send.id,
        )
        self._event(
            run,
            "approve",
            f"{item['company']}: approved; sends {send_at.isoformat(timespec='minutes')} UTC "
            "(recipient's working hours).",
        )
        self._after_decision(run)
        self._audit("agent.draft.approved", run, {"relationship_id": relationship_id})
        return run

    def redraft(self, run_id: str, relationship_id: str, language: str) -> AgentRun:
        """Write the email again (for example in English instead of Arabic)."""

        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        if language not in {"en", "ar"}:
            raise ConflictError("AGENT_LANGUAGE_UNSUPPORTED")
        run = self.get(run_id, lock=True)
        item = self._item(run, relationship_id)
        if item["status"] != AgentItemStatus.DRAFT_READY:
            raise ConflictError("AGENT_ITEM_NOT_WAITING")
        ai = GroundedAICampaignService(
            self.session, self.tenant, self.deps.campaign_ai_provider_factory(), now=self.now
        )
        qualification_id = item.get("qualification_id")
        if not qualification_id:  # drafts made before this field existed
            latest = self._latest_qualification(relationship_id, run.product_id)
            if latest is None:
                raise ConflictError("AGENT_ITEM_NOT_WAITING")
            qualification_id = latest.id
        draft = ai.generate(
            relationship_id, qualification_id, item["contact_id"], language=language
        )
        drafts = CampaignDraftService(self.session, self.tenant, now=self.now)
        drafts.reject(relationship_id, item["draft_id"], "Replaced by a new draft in the agent")
        state = drafts.effective_state_for(draft)
        self._update_item(
            run,
            relationship_id,
            draft_id=draft.id,
            subject=state["subject"],
            body=state["body"],
            language=language,
            **self._draft_origin(draft.id),
        )
        name = "English" if language == "en" else "Arabic"
        self._event(run, "draft", f"{item['company']}: email rewritten in {name}.")
        return run

    def _next_variant(self, run: AgentRun, product: Product, signals: list[dict]) -> str:
        """Rotate first-email variants within a run: V1 (your usual style) first, then V2
        (needs a fresh signal), V3 (needs a proof point) and V4. Off: always V1."""
        if not run.test_variants:
            return "V1"
        from marketingiq.application.campaigns import product_proof_points

        eligible = ["V1"]
        if signals:
            eligible.append("V2")
        if product_proof_points(product):
            eligible.append("V3")
        eligible.append("V4")
        drafted = sum(1 for i in run.items or [] if i.get("variant"))
        return eligible[drafted % len(eligible)]

    def _draft_origin(self, draft_id: str) -> dict[str, Any]:
        """Whether the AI wrote the draft or the template was used, and why."""

        attempt = self.session.scalar(
            select(CampaignAIGenerationAttempt)
            .where(CampaignAIGenerationAttempt.draft_id == draft_id)
            .order_by(CampaignAIGenerationAttempt.requested_at.desc())
        )
        if attempt is None:
            return {"draft_source": "TEMPLATE", "draft_note": "Written from the template."}
        if attempt.fallback_used:
            return {
                "draft_source": "TEMPLATE",
                "draft_note": (
                    "The AI draft was not usable "
                    f"({attempt.error_category or attempt.response_status}); "
                    "this is the template version. Rewrite it or edit before approving."
                ),
            }
        return {"draft_source": "AI", "draft_note": f"Written by AI ({attempt.model})."}

    def reject(self, run_id: str, relationship_id: str, reason: str | None = None) -> AgentRun:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        run = self.get(run_id, lock=True)
        item = self._item(run, relationship_id)
        if item["status"] != AgentItemStatus.DRAFT_READY:
            raise ConflictError("AGENT_ITEM_NOT_WAITING")
        text = (reason or "").strip()[:500] or "Rejected in the campaign agent"
        CampaignDraftService(self.session, self.tenant, now=self.now).reject(
            relationship_id, item["draft_id"], text
        )
        self._update_item(run, relationship_id, status=AgentItemStatus.REJECTED, note=text)
        self._event(run, "reject", f"{item['company']}: rejected ({text}).")
        self._after_decision(run)
        return run

    def cancel_send(self, run_id: str, relationship_id: str) -> AgentRun:
        require_permission(self.tenant, Permission.SEND_OUTBOUND_EMAIL)
        run = self.get(run_id, lock=True)
        item = self._item(run, relationship_id)
        send = self.session.get(ScheduledSend, item.get("scheduled_send_id") or "")
        if item["status"] != AgentItemStatus.APPROVED or send is None:
            raise ConflictError("AGENT_SEND_NOT_SCHEDULED")
        if send.status != ScheduledSendStatus.SCHEDULED:
            raise ConflictError("AGENT_SEND_ALREADY_PROCESSED")
        send.status = ScheduledSendStatus.CANCELLED
        self._update_item(
            run, relationship_id, status=AgentItemStatus.REJECTED, note="Send cancelled."
        )
        self._event(run, "cancel_send", f"{item['company']}: scheduled email cancelled.")
        self._after_decision(run)
        return run

    def _after_decision(self, run: AgentRun) -> None:
        if run.status == AgentRunStatus.RUNNING:
            return
        if not any(i["status"] == AgentItemStatus.DRAFT_READY for i in run.items):
            run.status = AgentRunStatus.COMPLETED
            run.finished_at = self.now

    # ------------------------------------------------------------------ sending
    def process_due_sends(self, limit: int = 10) -> dict[str, int]:
        """Send approved emails whose time has come (this organization only)."""

        return send_due(
            self.session,
            self.deps.sender_registry,
            self.deps.unsubscribe_links,
            self.now,
            organization_id=self.tenant.organization_id,
            limit=limit,
        )

    # ------------------------------------------------------------------ helpers
    def _active_products(self) -> list[Product]:
        from marketingiq.application.access import allowed_product_ids

        allowed = allowed_product_ids(self.tenant)
        return [
            p
            for p in self.session.scalars(
                select(Product).where(
                    Product.organization_id == self.tenant.organization_id,
                    Product.status == ProductStatus.ACTIVE,
                )
            )
            if allowed is None or p.id in allowed
        ]

    def _product(self, product_id: str) -> Product:
        from marketingiq.application.access import ensure_product_allowed

        ensure_product_allowed(self.tenant, product_id)
        product = self.session.scalar(
            select(Product).where(
                Product.id == product_id, Product.organization_id == self.tenant.organization_id
            )
        )
        if product is None:
            raise NotFoundError("Product not found")
        return product

    def _playbook(self, run: AgentRun) -> tuple[Playbook | None, Product]:
        product = self._product(run.product_id)
        return playbook_for_product(product.name, product.slug), product

    def _preview(self, run: AgentRun, service: CompanyDiscoveryService, criteria) -> dict:
        """AI web search first; if it fails, the default source (Hunter Discover) instead."""

        source = self._discovery_source(service)
        try:
            with self.session.begin_nested():
                return service.preview(criteria, provider_key=source)
        except ProviderError as error:
            if source is None:
                raise
            reason = error_code(error)
        self._event(
            run,
            "discover",
            f"AI web search failed ({reason}); searching with Hunter Discover instead.",
        )
        return service.preview(criteria, provider_key=None)

    def _discovery_source(self, service: CompanyDiscoveryService) -> str | None:
        preferred = self.deps.preferred_discovery_source
        for source in service.sources():
            if source.get("key") == preferred and source.get("configured"):
                return preferred
        return None

    def _latest_qualification(self, rel_id: str, product_id: str) -> LeadQualification | None:
        return self.session.scalar(
            select(LeadQualification)
            .where(
                LeadQualification.organization_id == self.tenant.organization_id,
                LeadQualification.organization_company_id == rel_id,
                LeadQualification.product_id == product_id,
            )
            .order_by(LeadQualification.qualified_at.desc(), LeadQualification.id.desc())
        )

    def _ready_contacts(self, rel_id: str, qualification, playbook) -> list[ContactCandidate]:
        rows = self.session.scalars(
            select(ContactCandidate).where(
                ContactCandidate.organization_id == self.tenant.organization_id,
                ContactCandidate.organization_company_id == rel_id,
                ContactCandidate.qualification_id == qualification.id,
            )
        )
        ready = [
            c
            for c in rows
            if getattr(c, "contact_status", None) == ContactStatus.READY_FOR_DRAFT
            and c.review_status != ReviewStatus.EXCLUDED
            and targeting_block_reason(c) is None
            and self._email(c.id)
        ]

        def rank(contact: ContactCandidate):
            role = playbook.committee_role(contact.job_title) if playbook else None
            return (ROLE_ORDER.get(role, 4), -(contact.confidence or 0))

        return sorted(ready, key=rank)

    def _email(self, contact_id: str) -> str | None:
        return self.session.scalar(
            select(ContactEmail.email)
            .where(
                ContactEmail.contact_id == contact_id,
                ContactEmail.verification_status == EmailVerificationStatus.VALID,
            )
            .order_by(ContactEmail.verification_score.desc())
        )

    def _credits_since(self, rel_id: str, since: datetime) -> int:
        rel = self.session.get(OrganizationCompany, rel_id)
        if rel is None:
            return 0
        rows = self.session.scalars(
            select(ProviderUsage).where(
                ProviderUsage.organization_id == self.tenant.organization_id,
                ProviderUsage.company_id == rel.company_id,
                ProviderUsage.requested_at >= since,
            )
        )
        total = 0
        for usage in rows:
            if usage.provider_key in FREE_PROVIDERS or usage.cache_hit:
                continue
            if usage.credits_used is not None:
                total += max(0, int(usage.credits_used))
            elif usage.success:
                total += 1
        return total

    def _item(self, run: AgentRun, relationship_id: str) -> dict:
        for item in run.items:
            if item["relationship_id"] == relationship_id:
                return item
        raise NotFoundError("Company is not part of this run")

    def _update_item(self, run: AgentRun, relationship_id: str, **changes) -> None:
        items = []
        for item in run.items:
            copy = dict(item)
            if copy["relationship_id"] == relationship_id:
                copy.update(
                    {k: (v.value if hasattr(v, "value") else v) for k, v in changes.items()}
                )
            items.append(copy)
        run.items = items  # reassign so the JSON column is saved

    def _skip(self, run: AgentRun, item: dict, reason: str) -> None:
        self._update_item(run, item["relationship_id"], status=AgentItemStatus.SKIPPED, note=reason)
        self._event(run, "skip", f"{item['company']}: skipped — {reason}")

    def _event(self, run: AgentRun, kind: str, message: str) -> None:
        events = list(run.events or [])
        events.append({"at": self.now.isoformat(timespec="seconds"), "kind": kind, "text": message})
        run.events = events[-MAX_EVENTS:]

    def _fail(self, run: AgentRun, message: str) -> AgentRun:
        run.status = AgentRunStatus.FAILED
        run.error = message[:500]
        run.finished_at = self.now
        self._event(run, "error", message)
        return run

    def _sends(self, run_id: str, status: ScheduledSendStatus) -> list[ScheduledSend]:
        return list(
            self.session.scalars(
                select(ScheduledSend).where(
                    ScheduledSend.agent_run_id == run_id, ScheduledSend.status == status
                )
            )
        )

    def _run_tenant(self, run: AgentRun) -> TenantContext | None:
        return member_tenant(
            self.session,
            run.organization_id,
            run.created_by_user_id,
            {
                Permission.IMPORT_COMPANIES,
                Permission.RUN_PUBLIC_RESEARCH,
                Permission.GENERATE_CAMPAIGN_DRAFT,
            }
            | ({Permission.SPEND_PROVIDER_CREDITS} if run.credit_budget else set()),
        )

    def _audit(self, action: str, run: AgentRun, metadata: dict) -> None:
        self.session.add(
            AuditLog(
                organization_id=run.organization_id,
                actor_user_id=self.tenant.actor_user_id,
                action=action,
                entity_type="agent_run",
                entity_id=run.id,
                metadata_json=metadata,
            )
        )


MAX_DISCOVERY_RETRIES = 3
def discovery_rounds_for(target: int) -> int:
    """Company searches allowed in one run: three for every ten companies asked for."""
    return MAX_DISCOVERY_ROUNDS * max(1, -(-target // 10))


WAIT_CODES = {"DAILY_SENDING_LIMIT_REACHED", "MAILBOXES_PAUSED"}
TRANSIENT_CODES = {"NETWORK_ERROR", "RATE_LIMITED", "PROVIDER_UNAVAILABLE", "TIMEOUT"}


def _transient(error: Exception, code: str) -> bool:
    """Errors worth retrying later: dropped connections, rate limits, provider outages."""
    import httpx

    if isinstance(error, httpx.TransportError):
        return True
    return code in TRANSIENT_CODES or code.split(":")[0] in TRANSIENT_CODES


def error_code(error: Exception) -> str:
    """The most specific short code an error carries (code, provider category, or class)."""

    for attribute in ("code", "category"):
        value = getattr(error, attribute, None)
        if isinstance(value, str) and value:
            return value
    text = str(error).strip()
    if text and len(text) <= 80:
        return f"{type(error).__name__}: {text}"
    return type(error).__name__


FACT_LABELS = {
    "industry": "industry",
    "employee_count": "company size",
    "employees": "company size",
    "country": "country",
    "headquarters_country": "country",
}


def draft_language_for(country: str | None) -> str:
    """English by default (DEFAULT_DRAFT_LANGUAGE); with "auto", Arabic for Saudi Arabia and
    Egypt. Any draft can be rewritten in the other language before approval."""

    choice = default_draft_language()
    if choice != "auto":
        return choice
    return "ar" if (country or "").upper() in {"SA", "EG"} else "en"


def qualification_reason(qualification, product_name: str) -> str:
    """Why a company was not drafted, in plain words."""

    if qualification is None:
        return "Could not be qualified (research did not finish)."
    status = getattr(qualification.status, "value", qualification.status)
    if status == "NEEDS_MORE_RESEARCH":
        missing = []
        for gap in qualification.research_gaps or []:
            key = gap.get("fact_key")
            label = FACT_LABELS.get(key, key.replace("_", " ") if key else None)
            if label and label not in missing:
                missing.append(label)
        detail = f" ({', '.join(missing[:4])} not verified)" if missing else ""
        return (
            f"Not enough verified data to qualify for {product_name}{detail}. "
            "Not judged a bad fit; add the facts on the company page to retry."
        )
    if status == "NOT_QUALIFIED":
        return f"Does not fit the {product_name} profile."
    if status == "NURTURE":
        return f"Weak fit for {product_name} for now (nurture)."
    return f"Not ready for outreach ({status.replace('_', ' ').lower()})."


def humanize_stop(reason: str | None) -> str:
    return (reason or "done").replace("_", " ").lower()


def member_tenant(
    session: Session, organization_id: str, user_id: str, required: set[Permission]
) -> TenantContext | None:
    user = session.get(User, user_id)
    membership = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
        )
    )
    if user is None or not user.is_active or membership is None:
        return None
    tenant = TenantContext(organization_id, user_id, membership.role, membership.access)
    if not all(has_permission(tenant, permission) for permission in required):
        return None
    return tenant


def send_due(
    session: Session,
    sender_registry: OutboundSenderRegistry,
    unsubscribe_links: UnsubscribeLinks | None,
    now: datetime,
    *,
    organization_id: str | None = None,
    limit: int = 10,
) -> dict[str, int]:
    """Send scheduled, approved emails that are due. Used by cron and by the agent page."""

    counts = {"sent": 0, "failed": 0}
    query = select(ScheduledSend).where(
        ScheduledSend.status == ScheduledSendStatus.SCHEDULED, ScheduledSend.send_at <= now
    )
    if organization_id:
        query = query.where(ScheduledSend.organization_id == organization_id)
    due = list(
        session.scalars(query.order_by(ScheduledSend.send_at).limit(max(1, min(limit, 100))))
    )
    for send in due:
        tenant = member_tenant(
            session,
            send.organization_id,
            send.approved_by_user_id,
            {Permission.SEND_OUTBOUND_EMAIL},
        )
        error, attempt = None, None
        if tenant is None:
            error = "APPROVER_CANNOT_SEND"
        else:
            try:
                with session.begin_nested():
                    attempt = OutboundSendService(
                        session,
                        tenant,
                        sender_registry,
                        now=now,
                        unsubscribe_links=unsubscribe_links,
                    ).send(
                        send.organization_company_id,
                        send.draft_id,
                        provider_key="SMTP",
                        idempotency_key=f"agent-send-{send.id}",
                        lawful_basis=send.lawful_basis,
                        lawful_basis_source=send.lawful_basis_source,
                        signature_id=send.signature_id,
                        media_ids=send.media_ids,
                    )
            except Exception as exc:  # recorded on the scheduled send and the run
                error = getattr(exc, "code", None) or type(exc).__name__
        if error in WAIT_CODES:
            # Every mailbox is at today's limit (or paused): try again next working window.
            send.send_at = next_send_time(now + timedelta(hours=14), send.country)
            send.error = error
            counts["postponed"] = counts.get("postponed", 0) + 1
            continue
        sent = attempt is not None and getattr(attempt.status, "value", attempt.status) == "SENT"
        if attempt is not None and not sent:
            error = getattr(attempt, "error_category", None) or "SEND_FAILED"
        if sent:
            send.status, send.sent_at, send.attempt_id = ScheduledSendStatus.SENT, now, attempt.id
            counts["sent"] += 1
            try:
                with session.begin_nested():
                    FollowUpService(
                        session, tenant, sender_registry, unsubscribe_links=unsubscribe_links
                    ).schedule(send.organization_company_id, attempt.id, auto_send=False)
            except Exception:  # follow-ups are optional; the first email went out
                pass
        else:
            send.status, send.error = ScheduledSendStatus.FAILED, (error or "SEND_FAILED")[:500]
            counts["failed"] += 1
        _mark_run_item(session, send, now)
    session.flush()
    return counts


def _mark_run_item(session: Session, send: ScheduledSend, now: datetime) -> None:
    if not send.agent_run_id:
        return
    run = session.get(AgentRun, send.agent_run_id)
    if run is None:
        return
    items, company = [], None
    for item in run.items:
        copy = dict(item)
        if copy.get("scheduled_send_id") == send.id:
            company = copy.get("company")
            if send.status == ScheduledSendStatus.SENT:
                copy["status"] = AgentItemStatus.SENT.value
                copy["sent_at"] = now.isoformat(timespec="minutes")
            else:
                copy["note"] = f"Send failed: {send.error}"
        items.append(copy)
    run.items = items
    events = list(run.events or [])
    text = (
        f"{company}: email sent."
        if send.status == ScheduledSendStatus.SENT
        else f"{company}: send failed ({send.error})."
    )
    events.append({"at": now.isoformat(timespec="seconds"), "kind": "send", "text": text})
    run.events = events[-MAX_EVENTS:]
