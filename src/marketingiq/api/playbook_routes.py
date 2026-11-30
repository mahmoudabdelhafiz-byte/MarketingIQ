"""Playbooks: lead score with evidence, website buying signals, outreach sequences (drafts for
approval), consent records, discovery brief, proposal outline, LinkedIn post and llms.txt."""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.buying_signals import BuyingSignalService
from marketingiq.application.lead_scoring import LeadScoringService
from marketingiq.application.playbooks import all_playbooks
from marketingiq.application.prompt_runner import PromptRunner
from marketingiq.application.sales_assist import SalesAssistService
from marketingiq.application.sequences import SequenceService
from marketingiq.application.tenant import TenantContext
from marketingiq.prompts import available, load_prompt


class SequencePlanRequest(BaseModel):
    product_id: str = Field(min_length=1, max_length=36)
    contact_id: str = Field(min_length=1, max_length=36)
    language: str | None = Field(default=None, max_length=10)


class StepDecision(BaseModel):
    action: Literal["approve", "done", "skip"]
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, max_length=5000)


class ConsentRequest(BaseModel):
    contact_id: str = Field(min_length=1, max_length=36)
    channel: Literal["EMAIL", "WHATSAPP", "ANY"]
    basis: Literal["CONSENT", "EXISTING_RELATIONSHIP", "LEGAL_REVIEWED"]
    source: str = Field(min_length=3, max_length=500)
    obtained_on: date | None = None


class ConsentWithdrawal(BaseModel):
    reason: str = Field(default="Withdrawn", max_length=255)


class ProposalRequest(BaseModel):
    product_id: str = Field(min_length=1, max_length=36)
    discovery_notes: str = Field(min_length=40, max_length=6000)
    language: str | None = Field(default=None, max_length=10)


class LinkedInPostRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=300)
    language: Literal["en", "ar"] = "en"


def register_playbook_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    company = prefix + "/companies/{relationship_id}"

    def runner(request: Request) -> PromptRunner:
        factory = getattr(request.app.state, "prompt_runner_factory", None)
        return factory() if factory else PromptRunner.from_env()

    @app.get(prefix + "/playbooks")
    def playbooks(context: Tenant):
        return {
            "playbooks": [
                {
                    "key": p.key,
                    "ref": p.ref,
                    "status": p.status,
                    "product_names": p.data["product_names"],
                    "summary": p.data["summary"],
                    "icp": p.icp,
                    "signals": p.signal_definitions(),
                    "scoring": p.scoring,
                    "sequence": p.sequence,
                    "offer": p.data.get("offer"),
                    "discovery_questions": p.data.get("discovery_questions", []),
                    "ai_visibility_prompts": p.data.get("ai_visibility_prompts", []),
                }
                for p in all_playbooks().values()
            ],
            "prompts": {pid: load_prompt(pid).ref for pid in available()},
        }

    @app.get(company + "/playbook")
    def playbook_score(
        relationship_id: str,
        context: Tenant,
        db: DB,
        product_id: Annotated[str, Query(min_length=1, max_length=36)],
    ):
        return LeadScoringService(db, context).score(relationship_id, product_id)

    @app.post(company + "/playbook/signals")
    def refresh_signals(
        relationship_id: str,
        request: Request,
        context: Tenant,
        db: DB,
        product_id: Annotated[str, Query(min_length=1, max_length=36)],
    ):
        public = request.app.state.provider_registry.get("PUBLIC_WEB")
        return BuyingSignalService(db, context, public).refresh(relationship_id, product_id)

    @app.get(company + "/sequence")
    def sequence(
        relationship_id: str,
        context: Tenant,
        db: DB,
        product_id: Annotated[str, Query(min_length=1, max_length=36)],
        contact_id: str | None = None,
    ):
        return SequenceService(db, context).list(relationship_id, product_id, contact_id)

    @app.post(company + "/sequence", status_code=201)
    def plan_sequence(
        relationship_id: str, body: SequencePlanRequest, request: Request, context: Tenant, db: DB
    ):
        svc = SequenceService(db, context, runner(request))
        return svc.plan(relationship_id, body.product_id, body.contact_id, body.language)

    @app.post(company + "/sequence/{step_id}/decision")
    def decide_step(
        relationship_id: str, step_id: str, body: StepDecision, context: Tenant, db: DB
    ):
        return SequenceService(db, context).decide(
            relationship_id, step_id, body.action, body.subject, body.body
        )

    @app.get(company + "/contacts/{contact_id}/consents")
    def consents(relationship_id: str, contact_id: str, context: Tenant, db: DB):
        return SequenceService(db, context).consents(relationship_id, contact_id)

    @app.post(company + "/consents", status_code=201)
    def record_consent(relationship_id: str, body: ConsentRequest, context: Tenant, db: DB):
        return SequenceService(db, context).record_consent(
            relationship_id,
            body.contact_id,
            body.channel,
            body.basis,
            body.source,
            body.obtained_on,
        )

    @app.post(company + "/consents/{consent_id}/withdraw")
    def withdraw_consent(
        relationship_id: str, consent_id: str, body: ConsentWithdrawal, context: Tenant, db: DB
    ):
        return SequenceService(db, context).withdraw_consent(
            relationship_id, consent_id, body.reason
        )

    @app.get(company + "/discovery-brief")
    def discovery_brief(
        relationship_id: str,
        request: Request,
        context: Tenant,
        db: DB,
        product_id: Annotated[str, Query(min_length=1, max_length=36)],
        language: str | None = None,
    ):
        svc = SalesAssistService(db, context, runner(request))
        return svc.discovery_brief(relationship_id, product_id, language)

    @app.post(company + "/proposal-outline")
    def proposal_outline(
        relationship_id: str, body: ProposalRequest, request: Request, context: Tenant, db: DB
    ):
        svc = SalesAssistService(db, context, runner(request))
        return svc.proposal_outline(
            relationship_id, body.product_id, body.discovery_notes, body.language
        )

    @app.post(prefix + "/products/{product_id}/linkedin-post")
    def linkedin_post(
        product_id: str, body: LinkedInPostRequest, request: Request, context: Tenant, db: DB
    ):
        svc = SalesAssistService(db, context, runner(request))
        return svc.linkedin_post(product_id, body.topic, body.language)

    @app.get(prefix + "/llms.txt", response_class=PlainTextResponse)
    def llms_txt(context: Tenant, db: DB, site_url: str | None = None):
        return SalesAssistService(db, context).llms_txt(site_url)
