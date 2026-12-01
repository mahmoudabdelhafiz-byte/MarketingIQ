"""Saved email signatures (each user manages their own)."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.signatures import (
    SignatureService,
    clean_signature,
    signature_output,
)
from marketingiq.application.tenant import TenantContext


class SignatureRequest(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    sender_name: str = Field(min_length=1, max_length=120)
    sender_title: str | None = Field(default=None, max_length=120)
    sender_company: str | None = Field(default=None, max_length=160)
    signature: str = Field(min_length=1, max_length=20000)
    is_default: bool = False


class PreviewRequest(BaseModel):
    signature: str = Field(min_length=1, max_length=20000)


def register_signature_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    base = prefix + "/signatures"

    @app.get(base)
    def signatures(context: Tenant, db: DB):
        return [signature_output(item) for item in SignatureService(db, context).list()]

    @app.post(base + "/preview")
    def preview(body: PreviewRequest, context: Tenant):
        safe_html, text = clean_signature(body.signature)
        return {"html": safe_html, "text": text}

    @app.post(base, status_code=201)
    def create(body: SignatureRequest, context: Tenant, db: DB):
        item = SignatureService(db, context).save(**body.model_dump())
        return signature_output(item)

    @app.put(base + "/{signature_id}")
    def update(signature_id: str, body: SignatureRequest, context: Tenant, db: DB):
        item = SignatureService(db, context).save(signature_id=signature_id, **body.model_dump())
        return signature_output(item)

    @app.post(base + "/{signature_id}/default")
    def make_default(signature_id: str, context: Tenant, db: DB):
        return signature_output(SignatureService(db, context).make_default(signature_id))

    @app.delete(base + "/{signature_id}", status_code=204, response_class=Response)
    def delete(signature_id: str, context: Tenant, db: DB):
        SignatureService(db, context).delete(signature_id)
        return Response(status_code=204)
