"""Marketing employee: settings, shift, report, lessons and chat for the team, plus a small
key-protected API that Unifyri Office uses to show the employee's status and chat with it."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission
from marketingiq.application.campaign_agent import AgentDependencies, member_tenant
from marketingiq.application.marketing_employee import (
    MarketingEmployeeService,
    employee_for_office_key,
)
from marketingiq.application.outbound import OutboundSenderRegistry
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.employee import EmployeeReport, MarketingEmployee

_UNSET = object()


class EmployeeSettings(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    timezone: str | None = Field(default=None, max_length=64)
    work_days: list[int] | None = Field(default=None, max_length=7)
    shift_hour: int | None = Field(default=None, ge=0, le=23)
    daily_target: int | None = Field(default=None, ge=1, le=20)
    daily_credit_budget: int | None = Field(default=None, ge=0, le=300)
    product_ids: list[str] | None = Field(default=None, max_length=10)
    countries: list[str] | None = Field(default=None, max_length=6)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class OfficeChatRequest(ChatRequest):
    asker: str | None = Field(default=None, max_length=120)


class LessonRequest(BaseModel):
    text: str = Field(min_length=1, max_length=300)


def employee_output(employee: MarketingEmployee) -> dict[str, Any]:
    return {
        "id": employee.id,
        "name": employee.name,
        "title": employee.title,
        "enabled": employee.enabled,
        "timezone": employee.timezone,
        "work_days": employee.work_days,
        "shift_hour": employee.shift_hour,
        "daily_target": employee.daily_target,
        "daily_credit_budget": employee.daily_credit_budget,
        "product_ids": employee.product_ids,
        "countries": employee.countries,
        "last_shift_date": employee.last_shift_date,
        "lessons": employee.lessons,
        "office_connected": bool(employee.office_key_hash),
    }


def report_output(report: EmployeeReport) -> dict[str, Any]:
    return {
        "id": report.id,
        "date": report.date,
        "summary": report.summary_lines,
        "plan": report.plan,
        "needs_you": report.needs_you,
        "agent_run_id": report.agent_run_id,
    }


def agent_dependencies(request: Request) -> AgentDependencies:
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


def employee_ai(request: Request) -> Any:
    """The cheapest configured model (the decision-maker setting), or None without AI."""
    override = getattr(request.app.state, "employee_ai", _UNSET)
    if override is not _UNSET:
        return override
    from marketingiq.infrastructure.ai_config import AIFeature, resolve_ai_settings
    from marketingiq.infrastructure.llm_clients import build_llm_client

    settings = resolve_ai_settings(AIFeature.DECISION_MAKER)
    if not settings.configured or settings.provider is None:
        return None
    return build_llm_client(settings)


def register_employee_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    base = prefix + "/employee"

    def clock(request: Request) -> datetime:
        override = getattr(request.app.state, "agent_clock", None)
        return override() if override else datetime.now(UTC)

    def service(request: Request, context: Tenant, db: DB) -> MarketingEmployeeService:
        return MarketingEmployeeService(
            db, context, agent_dependencies(request), now=clock(request), ai=employee_ai(request)
        )

    Svc = Annotated[MarketingEmployeeService, Depends(service)]

    def full(svc: MarketingEmployeeService) -> dict[str, Any]:
        employee = svc.get()
        if employee is None:
            return {"employee": None}
        return {
            "employee": employee_output(employee),
            "status": svc.status(),
            "reports": [report_output(r) for r in svc.reports(7)],
            "messages": svc.messages(),
        }

    @app.get(base)
    def get_employee(svc: Svc):
        return full(svc)

    @app.put(base)
    def save_employee(body: EmployeeSettings, svc: Svc, db: DB):
        svc.setup(**body.model_dump())
        db.commit()
        return full(svc)

    @app.post(base + "/shift")
    def run_shift(svc: Svc, db: DB, force: bool = False):
        result = svc.run_shift(force=force)
        db.commit()
        return {"result": result, **full(svc)}

    @app.post(base + "/chat")
    def chat(body: ChatRequest, svc: Svc, db: DB):
        answer = svc.chat(body.message)
        db.commit()
        return answer

    @app.post(base + "/lessons")
    def add_lesson(body: LessonRequest, svc: Svc, db: DB):
        svc.add_lesson(body.text)
        db.commit()
        return full(svc)

    @app.delete(base + "/lessons/{index}")
    def remove_lesson(index: int, svc: Svc, db: DB):
        svc.remove_lesson(index)
        db.commit()
        return full(svc)

    @app.post(base + "/office-key")
    def office_key(svc: Svc, db: DB):
        key = svc.issue_office_key()
        db.commit()
        return {"key": key}

    # ---------------------------------------------------------------- Unifyri Office
    office = "/api/v1/employee/office"

    def office_service(
        request: Request, db: DB, x_api_key: Annotated[str | None, Header()] = None
    ) -> MarketingEmployeeService:
        employee = employee_for_office_key(db, x_api_key)
        if employee is None:
            raise HTTPException(status_code=401, detail="Invalid office key")
        tenant = member_tenant(
            db, employee.organization_id, employee.acting_user_id, {Permission.READ}
        )
        if tenant is None:
            raise HTTPException(status_code=403, detail="The employee's manager can no longer act")
        return MarketingEmployeeService(
            db, tenant, agent_dependencies(request), now=clock(request), ai=employee_ai(request)
        )

    Office = Annotated[MarketingEmployeeService, Depends(office_service)]

    @app.get(office + "/status")
    def office_status(svc: Office):
        return svc.status()

    @app.post(office + "/chat")
    def office_chat(body: OfficeChatRequest, svc: Office, db: DB):
        answer = svc.chat(body.message, asker=body.asker)
        db.commit()
        return {**answer, "status": svc.status()}
