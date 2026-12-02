"""Product images and video links for emails, and the public image address mail apps load."""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from marketingiq.application.media import (
    MAX_IMAGE_BYTES,
    ProductMediaService,
    media_output,
    public_image,
)
from marketingiq.application.tenant import TenantContext


class AddMediaRequest(BaseModel):
    kind: Literal["IMAGE", "VIDEO"]
    title: str | None = Field(default=None, max_length=160)
    # IMAGE: the file as base64 (or a data: URL). VIDEO: not used.
    data: str | None = Field(default=None, max_length=(MAX_IMAGE_BYTES * 4) // 3 + 200)
    # VIDEO: the video address. IMAGE: optional page the picture opens.
    link_url: str | None = Field(default=None, max_length=1000)
    include_by_default: bool = False


class UpdateMediaRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    link_url: str | None = Field(default=None, max_length=1000)
    include_by_default: bool | None = None
    position: int | None = Field(default=None, ge=0, le=100)


def register_media_routes(
    app: FastAPI,
    prefix: str,
    tenant_dependency: Callable[..., TenantContext],
    session_dependency: Callable[..., Session],
) -> None:
    Tenant = Annotated[TenantContext, Depends(tenant_dependency)]
    DB = Annotated[Session, Depends(session_dependency)]
    base = prefix + "/products/{product_id}/media"

    @app.get(base)
    def list_media(product_id: str, context: Tenant, db: DB):
        return [media_output(item) for item in ProductMediaService(db, context).list(product_id)]

    @app.post(base, status_code=201)
    def add_media(product_id: str, body: AddMediaRequest, context: Tenant, db: DB):
        svc = ProductMediaService(db, context)
        if body.kind == "IMAGE":
            item = svc.add_image(
                product_id,
                body.data or "",
                title=body.title,
                link_url=body.link_url,
                include_by_default=body.include_by_default,
            )
        else:
            item = svc.add_video(
                product_id,
                body.link_url or "",
                title=body.title,
                include_by_default=body.include_by_default,
            )
        return media_output(item)

    @app.patch(base + "/{media_id}")
    def update_media(
        product_id: str, media_id: str, body: UpdateMediaRequest, context: Tenant, db: DB
    ):
        values = body.model_dump(exclude_unset=True)
        item = ProductMediaService(db, context).update(product_id, media_id, values)
        return media_output(item)

    @app.delete(base + "/{media_id}", status_code=204, response_class=Response)
    def delete_media(product_id: str, media_id: str, context: Tenant, db: DB):
        ProductMediaService(db, context).delete(product_id, media_id)
        return Response(status_code=204)

    @app.get("/media/{media_id}", include_in_schema=False)
    def serve_image(media_id: str, db: DB):
        image = public_image(db, media_id[:36])
        if image is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
        return Response(
            content=image.content,
            media_type=image.content_type,
            headers={
                "Cache-Control": "public, max-age=86400",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'",
                "Cross-Origin-Resource-Policy": "cross-origin",
            },
        )
