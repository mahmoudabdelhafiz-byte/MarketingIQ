"""WhatsApp (Kapso): connection settings, conversations, and the signed webhook."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.errors import AuthorizationError
from marketingiq.application.tenant import TenantContext
from marketingiq.application.whatsapp import WhatsAppService, handle_webhook


class ConnectionBody(BaseModel):
    api_key: str | None = Field(default=None, max_length=300)
    phone_number_id: str | None = Field(default=None, max_length=64)
    display_number: str | None = Field(default=None, max_length=32)
    intro_template: str | None = Field(default=None, max_length=120)
    alerts_template: str | None = Field(default=None, max_length=120)
    template_language: str | None = Field(default="en", max_length=10)
    alerts_phone: str | None = Field(default=None, max_length=32)
    active: bool | None = None


class SendBody(BaseModel):
    body: str = Field(min_length=1, max_length=4096)


class StartBody(BaseModel):
    phone: str = Field(min_length=6, max_length=32)
    contact_name: str | None = Field(default=None, max_length=200)
    inbound_reply_id: str | None = Field(default=None, max_length=36)
    organization_company_id: str | None = Field(default=None, max_length=36)
    consent_confirmed: bool = False


class UpdateBody(BaseModel):
    contact_name: str | None = Field(default=None, max_length=200)
    organization_company_id: str | None = Field(default=None, max_length=36)
    product_id: str | None = Field(default=None, max_length=36)
    archived: bool | None = None


def register_whatsapp_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    base = prefix + "/whatsapp"

    def service(context: TenantContext, db: Session) -> WhatsAppService:
        return WhatsAppService(
            db,
            context,
            TokenCipher(app.state.auth_secret),
            public_base_url=app.state.public_base_url,
        )

    @app.get(base)
    def describe(context: Tenant, db: DB):
        return service(context, db).describe()

    @app.put(base)
    def save(body: ConnectionBody, context: Tenant, db: DB):
        return service(context, db).save(body.model_dump())

    @app.delete(base, status_code=204, response_class=Response)
    def disconnect(context: Tenant, db: DB):
        service(context, db).disconnect()

    @app.get(base + "/conversations")
    def conversations(context: Tenant, db: DB, archived: bool = False):
        return service(context, db).conversations(include_archived=archived)

    @app.post(base + "/conversations", status_code=201)
    def start(body: StartBody, context: Tenant, db: DB):
        return service(context, db).start(
            body.phone,
            body.contact_name,
            inbound_reply_id=body.inbound_reply_id,
            organization_company_id=body.organization_company_id,
            consent_confirmed=body.consent_confirmed,
        )

    @app.get(base + "/conversations/{conversation_id}")
    def conversation(conversation_id: str, context: Tenant, db: DB):
        return service(context, db).conversation(conversation_id)

    @app.patch(base + "/conversations/{conversation_id}")
    def update(conversation_id: str, body: UpdateBody, context: Tenant, db: DB):
        return service(context, db).update(conversation_id, body.model_dump(exclude_unset=True))

    @app.post(base + "/conversations/{conversation_id}/send")
    def send(conversation_id: str, body: SendBody, context: Tenant, db: DB):
        return service(context, db).send(conversation_id, body.body)

    @app.post(base + "/conversations/{conversation_id}/suggest")
    def suggest(conversation_id: str, context: Tenant, db: DB):
        return service(context, db).suggest(conversation_id)

    @app.post("/webhooks/whatsapp/{token}", include_in_schema=False)
    async def webhook(token: str, request: Request, db: DB):
        raw = await request.body()
        if len(raw) > 1_000_000:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Too large")
        try:
            handle_webhook(
                db,
                token,
                raw,
                request.headers.get("x-webhook-signature"),
                request.headers.get("x-webhook-event"),
                TokenCipher(app.state.auth_secret),
            )
        except AuthorizationError:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature") from None
        return {"ok": True}
