"""Campaign agent: start a run from an instruction, advance it, approve or reject drafts."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.campaign_agent import (
    CREDITS_PER_COMPANY,
    AgentDependencies,
    CampaignAgentService,
)
from marketingiq.application.outbound import OutboundSenderRegistry
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.agent import AgentRun


class InterpretRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)


class StartRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)
    product_id: str | None = Field(default=None, max_length=36)
    count: int | None = Field(default=None, ge=1, le=10)
    countries: list[str] | None = Field(default=None, max_length=6)
    # Omitted: 13 credits per company asked for (a full people search each), up to 1000.
    credit_budget: int | None = Field(default=None, ge=0, le=1000)
    # Rotate the first email between test variants (V1 is your usual style).
    test_variants: bool = True


class FromOpportunitiesRequest(BaseModel):
    opportunity_ids: list[str] = Field(min_length=1, max_length=50)
    # Buyer website per opportunity id, for signals whose website wasn't found.
    domains: dict[str, str] | None = None
    credit_budget: int | None = Field(default=None, ge=0, le=1000)


class ApproveRequest(BaseModel):
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, max_length=20000)
    lawful_basis: Literal["CONSENT", "EXISTING_RELATIONSHIP", "LEGAL_REVIEWED"] | None = None
    lawful_basis_source: str | None = Field(default=None, max_length=500)
    signature_id: str | None = Field(default=None, max_length=36)
    # Product images/videos to show; omit for the product defaults, [] for none.
    media_ids: list[str] | None = Field(default=None, max_length=3)


class RedraftRequest(BaseModel):
    language: Literal["en", "ar"]


class RejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def run_output(run: AgentRun, *, full: bool = True) -> dict[str, Any]:
    items = run.items or []
    counts: dict[str, int] = {}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    output = {
        "id": run.id,
        "instruction": run.instruction,
        "product_id": run.product_id,
        "target_count": run.target_count,
        "countries": run.countries,
        "credit_budget": run.credit_budget,
        "test_variants": run.test_variants,
        "credits_used": run.credits_used,
        "credits_per_company": CREDITS_PER_COMPANY,
        "status": run.status.value if hasattr(run.status, "value") else run.status,
        "counts": counts,
        "error": run.error,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
    }
    if full:
        output["items"] = items
        output["events"] = list(reversed(run.events or []))[:100]
    return output


def register_agent_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    base = prefix + "/agent"

    def deps(request: Request) -> AgentDependencies:
        state = request.app.state
        override = getattr(state, "agent_dependencies", None)
        if override is not None:
            return override
        from marketingiq.infrastructure.campaign_ai_provider import build_campaign_ai_provider

        return AgentDependencies(
            provider_registry=state.provider_registry,
            discovery_provider=state.discovery_provider,
            extra_discovery_providers=getattr(state, "extra_discovery_providers", {}),
            campaign_ai_provider_factory=build_campaign_ai_provider,
            sender_registry=getattr(state, "outbound_sender_registry", None)
            or OutboundSenderRegistry([]),
            unsubscribe_links=getattr(state, "unsubscribe_links", None),
        )

    def service(request: Request, context: Tenant, db: DB) -> CampaignAgentService:
        clock = getattr(request.app.state, "agent_clock", None)
        now = clock() if clock else datetime.now(UTC)
        return CampaignAgentService(db, context, deps(request), now=now)

    Agent = Annotated[CampaignAgentService, Depends(service)]

    @app.post(base + "/interpret")
    def interpret(body: InterpretRequest, svc: Agent):
        return svc.interpret(body.instruction)

    @app.get(base + "/runs")
    def runs(svc: Agent):
        return [run_output(run, full=False) for run in svc.list()]

    @app.post(base + "/runs", status_code=201)
    def start(body: StartRequest, svc: Agent):
        run = svc.start(
            body.instruction,
            product_id=body.product_id,
            count=body.count,
            countries=body.countries,
            credit_budget=body.credit_budget,
            test_variants=body.test_variants,
        )
        return run_output(run)

    @app.get(base + "/variant-results")
    def variant_results_view(context: Tenant, db: DB, days: int = 180):
        from marketingiq.application.authorization import Permission, require_permission
        from marketingiq.application.variant_results import variant_results

        require_permission(context, Permission.READ)
        return variant_results(db, context.organization_id, days=max(7, min(days, 730)))

    @app.post(base + "/runs/from-opportunities", status_code=201)
    def start_from_opportunities(
        body: FromOpportunitiesRequest, svc: Agent, context: Tenant, db: DB
    ):
        from marketingiq.application.opportunities import OpportunityService

        product_id, companies = OpportunityService(db, context).companies_for_agent(
            body.opportunity_ids, body.domains
        )
        run = svc.start_with_companies(
            product_id, companies, credit_budget=body.credit_budget
        )
        return run_output(run)

    @app.get(base + "/runs/{run_id}")
    def get_run(run_id: str, svc: Agent):
        return run_output(svc.get(run_id))

    @app.post(base + "/runs/{run_id}/advance")
    def advance(run_id: str, svc: Agent, db: DB):
        run = svc.advance(run_id)
        db.flush()
        output = run_output(run)
        output["sends"] = svc.process_due_sends()
        if output["sends"]["sent"] or output["sends"]["failed"]:
            output = run_output(svc.get(run_id)) | {"sends": output["sends"]}
        return output

    @app.post(base + "/runs/{run_id}/items/{relationship_id}/approve")
    def approve(run_id: str, relationship_id: str, body: ApproveRequest, svc: Agent):
        svc.approve(
            run_id,
            relationship_id,
            subject=body.subject,
            body=body.body,
            lawful_basis=body.lawful_basis,
            lawful_basis_source=body.lawful_basis_source,
            signature_id=body.signature_id,
            media_ids=body.media_ids,
        )
        sends = svc.process_due_sends()
        return run_output(svc.get(run_id)) | {"sends": sends}

    @app.post(base + "/runs/{run_id}/items/{relationship_id}/redraft")
    def redraft(run_id: str, relationship_id: str, body: RedraftRequest, svc: Agent):
        return run_output(svc.redraft(run_id, relationship_id, body.language))

    @app.post(base + "/runs/{run_id}/items/{relationship_id}/reject")
    def reject(run_id: str, relationship_id: str, body: RejectRequest, svc: Agent):
        return run_output(svc.reject(run_id, relationship_id, body.reason))

    @app.post(base + "/runs/{run_id}/items/{relationship_id}/cancel-send")
    def cancel_send(run_id: str, relationship_id: str, svc: Agent):
        return run_output(svc.cancel_send(run_id, relationship_id))

    @app.post(base + "/runs/{run_id}/resume")
    def resume(run_id: str, svc: Agent):
        return run_output(svc.resume(run_id))

    @app.post(base + "/runs/{run_id}/cancel")
    def cancel(run_id: str, svc: Agent):
        return run_output(svc.cancel(run_id))
