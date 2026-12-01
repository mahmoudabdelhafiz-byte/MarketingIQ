"""Seller assists built on the playbooks and versioned prompts.

- Discovery-call brief: what is already known (with sources), why-now hypotheses tied to real
  signals, questions in call order, stakeholders and open risks. Works without AI (template
  from the playbook's discovery questions); with AI it uses ``discovery-call-brief``.
- Proposal outline from the seller's own discovery notes (``proposal-outline``; AI only).
- LinkedIn post drafts for a product (``linkedin-post``; AI only), never posted automatically.
- llms.txt for the organisation's website, built only from the products' own descriptions.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.languages import (
    default_draft_language,
    language_name,
    resolve_language,
)
from marketingiq.application.lead_scoring import LeadScoringService
from marketingiq.application.plans import AI, ensure_allowance
from marketingiq.application.playbooks import playbook_for_product
from marketingiq.application.prompt_runner import PromptRunError, PromptRunner
from marketingiq.application.sequences import PLAYBOOK_AI_ACTION
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import AuditLog, Organization, Product, ProductStatus
from marketingiq.prompts import load_prompt

MAX_NOTES = 6000


class SalesAssistService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        runner: PromptRunner | None = None,
        now: datetime | None = None,
    ):
        self.session = session
        self.tenant = tenant
        self.runner = runner or PromptRunner(None)
        self.now = now or datetime.now(UTC)
        self.scoring = LeadScoringService(session, tenant, self.now)

    # ------------------------------------------------------------------ discovery brief
    def discovery_brief(
        self, relationship_id: str, product_id: str, language: str | None = None
    ) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        rel, company, product, playbook = self.scoring.scope(relationship_id, product_id)
        score = self.scoring.score(relationship_id, product_id)
        lang = resolve_language(language or default_draft_language(), score["country"])
        known = []
        for part in score["parts"]:
            for criterion in part["criteria"]:
                if criterion["result"] in {"MATCH", "PARTIAL_MATCH"}:
                    for item in criterion["evidence"][:1]:
                        known.append(
                            {
                                "text": f"{criterion['name']}: {item.get('label')}",
                                "source": item.get("url") or "ReachFits record",
                            }
                        )
        signals = [s for s in score["signals"] if not s.get("stale")]
        committee = next(p for p in score["parts"] if p["part"] == "Stakeholders")["committee"]
        stakeholders = [
            {"role": role, "people": [person["label"] for person in people]}
            for role, people in committee.items()
        ]
        missing_roles = [
            group["role"] for group in playbook.icp["committee"] if group["role"] not in committee
        ]
        base = {
            "playbook": playbook.ref,
            "company": company.canonical_name,
            "product": product.name,
            "score": score["score"],
            "tier": score["tier"],
            "researched_context": known,
            "signals": [
                {"label": s.get("label"), "quote": s.get("quote"), "url": s.get("source_url")}
                for s in signals
            ],
            "stakeholders": stakeholders,
            "stakeholder_roles_not_found": missing_roles,
        }
        if self.runner.configured:
            payload = {
                "language_name": language_name(lang),
                "company_name": company.canonical_name,
                "product_name": product.name,
                "product_value_proposition": product.value_proposition,
                "segment_angle": (score["segment"] or {}).get("angle"),
                "known_facts": known,
                "buying_signals": base["signals"],
                "stakeholders": stakeholders,
                "playbook_questions": playbook.data.get("discovery_questions", []),
            }
            try:
                result = self._run("discovery-call-brief", payload, product.id)
                return base | {
                    "brief": result.data,
                    "draft_source": "AI",
                    "prompt_ref": result.prompt_ref,
                }
            except PromptRunError:
                pass
        why_now = [f"Hypothesis: {s['label']} ({s['url']})" for s in base["signals"][:3]]
        brief = {
            "researched_context": [f"{k['text']} — {k['source']}" for k in known],
            "why_now_hypotheses": why_now,
            "questions": playbook.data.get("discovery_questions", []),
            "stakeholders": stakeholders,
            "upfront_contract": (
                "I'd like to ask a few questions to understand your situation and see whether "
                "there is a fit; please ask me anything too. At the end we agree on a next step, "
                "or agree that it is not a fit — both are fine outcomes."
            ),
            "risks": [f"Not yet identified: {role.replace('_', ' ')}" for role in missing_roles]
            + ["Confirm budget owner, decision process, timeline and current supplier."],
        }
        return base | {"brief": brief, "draft_source": "TEMPLATE", "prompt_ref": None}

    # ------------------------------------------------------------------ proposal outline
    def proposal_outline(
        self, relationship_id: str, product_id: str, discovery_notes: str, language: str | None
    ) -> dict[str, Any]:
        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        notes = (discovery_notes or "").strip()
        if len(notes) < 40:
            raise ConflictError("DISCOVERY_NOTES_REQUIRED")
        rel, company, product, playbook = self.scoring.scope(relationship_id, product_id)
        country, _ = self.scoring.company_country(company)
        lang = resolve_language(language or default_draft_language(), country)
        payload = {
            "language_name": language_name(lang),
            "company_name": company.canonical_name,
            "product_name": product.name,
            "knowledge_base": product.knowledge_base or product.value_proposition,
            "discovery_notes": notes[:MAX_NOTES],
        }
        result = self._run_or_conflict("proposal-outline", payload, product.id)
        return {"playbook": playbook.ref, "outline": result.data, "prompt_ref": result.prompt_ref}

    # ------------------------------------------------------------------ LinkedIn post
    def linkedin_post(self, product_id: str, topic: str | None, language: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        product = self._product(product_id)
        playbook = playbook_for_product(product.name, product.slug)
        payload = {
            "language_name": language_name(language if language in {"ar", "en"} else "en"),
            "product_name": product.name,
            "knowledge_base": product.knowledge_base or product.value_proposition,
            "topic": (topic or "").strip()[:300]
            or (playbook.data["icp"]["segments"][0]["label"] if playbook else product.name),
        }
        result = self._run_or_conflict("linkedin-post", payload, product.id)
        return {"post": result.data, "prompt_ref": result.prompt_ref}

    # ------------------------------------------------------------------ llms.txt
    def llms_txt(self, site_url: str | None = None) -> str:
        """llms.txt (community convention) listing the organisation's active products."""
        require_permission(self.tenant, Permission.READ)
        org = self.session.get(Organization, self.tenant.organization_id)
        products = self.session.scalars(
            select(Product)
            .where(
                Product.organization_id == self.tenant.organization_id,
                Product.status == ProductStatus.ACTIVE,
            )
            .order_by(Product.name)
        )
        lines = [f"# {org.name if org else 'Products'}", ""]
        if site_url:
            lines += [f"> Website: {site_url}", ""]
        lines += ["## Products", ""]
        for product in products:
            summary = " ".join((product.value_proposition or product.description or "").split())
            if not summary:
                continue
            lines.append(f"- {product.name}: {summary[:300]}")
        lines += [
            "",
            "## Notes",
            "",
            "- Descriptions are taken from each product's own description in ReachFits.",
            f"- Generated {self.now.date().isoformat()}; review before publishing at /llms.txt.",
        ]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------ helpers
    def _product(self, product_id: str) -> Product:
        product = self.session.scalar(
            select(Product).where(
                Product.id == product_id, Product.organization_id == self.tenant.organization_id
            )
        )
        if product is None:
            raise NotFoundError("Product not found")
        return product

    def _run_or_conflict(self, prompt_id: str, payload: dict, entity_id: str):
        if not self.runner.configured:
            raise ConflictError("AI_NOT_CONFIGURED")
        try:
            return self._run(prompt_id, payload, entity_id)
        except PromptRunError as error:
            raise ConflictError(f"AI_{error.code}") from None

    def _run(self, prompt_id: str, payload: dict, entity_id: str):
        ensure_allowance(self.session, self.tenant.organization_id, AI)
        result = self.runner.run(load_prompt(prompt_id), payload, max_tokens=1400)
        self.session.add(
            AuditLog(
                organization_id=self.tenant.organization_id,
                actor_user_id=self.tenant.actor_user_id,
                action=PLAYBOOK_AI_ACTION,
                entity_type=prompt_id,
                entity_id=entity_id,
                metadata_json={
                    "source": "AI",
                    "prompt": result.prompt_ref,
                    "model": result.model,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                },
            )
        )
        self.session.flush()
        return result
