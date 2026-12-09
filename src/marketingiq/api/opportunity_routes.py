"""Opportunity radar: search profiles per product, running them, and the list of finds."""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.application.opportunities import (
    OpportunityService,
    opportunity_output,
    profile_output,
)
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import Product

Status = Literal["NEW", "WATCHING", "PURSUING", "BID_SUBMITTED", "WON", "LOST", "DISMISSED"]


class ProfileRequest(BaseModel):
    product_id: str = Field(max_length=36)
    keywords: list[str] = Field(default_factory=list, max_length=40)
    exclude_keywords: list[str] = Field(default_factory=list, max_length=40)
    countries: list[str] = Field(default_factory=list, max_length=20)
    sources: list[Literal["WORLD_BANK", "AI_WEB", "TENDER_PORTALS"]] = Field(
        default_factory=list, max_length=5
    )
    min_score: int = Field(default=60, ge=0, le=100)
    active: bool = True
    digest: bool = True


class SuggestRequest(BaseModel):
    product_id: str = Field(max_length=36)


class UpdateOpportunityRequest(BaseModel):
    status: Status | None = None
    notes: str | None = Field(default=None, max_length=5000)


class AddCompanyRequest(BaseModel):
    domain: str | None = Field(default=None, max_length=255)


def register_opportunity_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    base = prefix + "/opportunities"

    def names(db: Session, org_id: str) -> dict[str, str]:
        rows = db.execute(
            select(Product.id, Product.name).where(Product.organization_id == org_id)
        )
        return {pid: name for pid, name in rows}

    @app.get(base + "/profiles")
    def list_profiles(context: Tenant, db: DB):
        products = names(db, context.organization_id)
        return [
            profile_output(p, products.get(p.product_id))
            for p in OpportunityService(db, context).list_profiles()
        ]

    @app.put(base + "/profiles")
    def save_profile(body: ProfileRequest, context: Tenant, db: DB):
        values = body.model_dump(exclude={"product_id"})
        profile = OpportunityService(db, context).save_profile(body.product_id, values)
        return profile_output(profile, names(db, context.organization_id).get(profile.product_id))

    @app.delete(base + "/profiles/{profile_id}", status_code=204, response_class=Response)
    def delete_profile(profile_id: str, context: Tenant, db: DB):
        OpportunityService(db, context).delete_profile(profile_id)

    @app.post(base + "/profiles/{profile_id}/run")
    def run_profile(profile_id: str, context: Tenant, db: DB):
        summary = OpportunityService(db, context).run_profile(profile_id)
        return summary

    @app.post(base + "/profiles/{profile_id}/run-global")
    def run_global(profile_id: str, context: Tenant, db: DB):
        return OpportunityService(db, context).run_global(profile_id)

    @app.post(base + "/suggest-keywords")
    def suggest_keywords(body: SuggestRequest, context: Tenant, db: DB):
        result = OpportunityService(db, context).suggest_keywords(body.product_id)
        return result

    @app.get(base)
    def list_opportunities(
        context: Tenant,
        db: DB,
        status: str = "OPEN",
        kind: Literal["TENDER", "SIGNAL"] | None = None,
        product_id: str | None = None,
        q: str | None = None,
        scope: Literal["radar", "global"] | None = None,
        source: str | None = None,
    ):
        rows = OpportunityService(db, context).list(
            status=None if status == "ALL" else status,
            kind=kind,
            product_id=product_id,
            query=q,
            scope=scope,
            source=source,
        )
        return [opportunity_output(row) for row in rows]

    @app.patch(base + "/{opportunity_id}")
    def update_opportunity(
        opportunity_id: str, body: UpdateOpportunityRequest, context: Tenant, db: DB
    ):
        row = OpportunityService(db, context).update(
            opportunity_id, body.model_dump(exclude_unset=True)
        )
        return opportunity_output(row)

    @app.post(base + "/{opportunity_id}/add-to-companies")
    def add_to_companies(opportunity_id: str, body: AddCompanyRequest, context: Tenant, db: DB):
        row = OpportunityService(db, context).add_to_companies(opportunity_id, body.domain)
        return opportunity_output(row)
