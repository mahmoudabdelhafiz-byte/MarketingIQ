"""Product images and videos for prospect emails.

Each product keeps up to ten items. When an email is sent the sender picks which ones to show
(at most three); without a choice, the items marked "include by default" are used. Images must
be PNG, JPEG, GIF or WebP up to 1.5 MB; the file contents are checked, not just the name.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.media import MediaKind, ProductMedia
from marketingiq.domain.models import Product
from marketingiq.domain.outbound import EmailMedia

MAX_IMAGE_BYTES = 1_500_000
MAX_PER_PRODUCT = 10
MAX_PER_EMAIL = 3
PUBLIC_URL_ENV = "MARKETINGIQ_PUBLIC_URL"


def sniff_image(data: bytes) -> str | None:
    """The image type from the file's first bytes (never trust the file name)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _https(url: str | None, code: str) -> str | None:
    value = (url or "").strip()
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or len(value) > 1000 or " " in value:
        raise ConflictError(code)
    return value


def youtube_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    candidate = None
    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if parsed.path == "/watch":
            candidate = (parse_qs(parsed.query).get("v") or [None])[0]
        else:
            parts = parsed.path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] in ("embed", "shorts", "live", "v"):
                candidate = parts[1]
    if candidate and re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
        return candidate
    return None


def video_thumbnail(url: str) -> str | None:
    video = youtube_id(url)
    return f"https://img.youtube.com/vi/{video}/hqdefault.jpg" if video else None


def public_base_url() -> str:
    return (os.environ.get(PUBLIC_URL_ENV) or "").strip().rstrip("/")


def image_url(item: ProductMedia, base_url: str | None = None) -> str | None:
    base = (base_url if base_url is not None else public_base_url()).rstrip("/")
    return f"{base}/media/{item.id}" if base and item.kind == MediaKind.IMAGE.value else None


def media_output(item: ProductMedia, base_url: str | None = None) -> dict[str, Any]:
    return {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "link_url": item.link_url,
        "image_url": image_url(item, base_url) if item.kind == MediaKind.IMAGE.value else None,
        "preview_url": (
            f"/media/{item.id}"
            if item.kind == MediaKind.IMAGE.value
            else video_thumbnail(item.link_url or "")
        ),
        "content_type": item.content_type,
        "size_bytes": item.size_bytes,
        "include_by_default": item.include_by_default,
        "position": item.position,
    }


class ProductMediaService:
    def __init__(self, session: Session, tenant: TenantContext) -> None:
        self.session = session
        self.tenant = tenant

    def _product(self, product_id: str) -> Product:
        product = self.session.scalar(
            select(Product).where(
                Product.id == product_id, Product.organization_id == self.tenant.organization_id
            )
        )
        if product is None:
            raise NotFoundError("Product not found")
        return product

    def list(self, product_id: str) -> list[ProductMedia]:
        require_permission(self.tenant, Permission.READ)
        self._product(product_id)
        return list(
            self.session.scalars(
                select(ProductMedia)
                .where(
                    ProductMedia.product_id == product_id,
                    ProductMedia.organization_id == self.tenant.organization_id,
                )
                .order_by(ProductMedia.position, ProductMedia.created_at)
            )
        )

    def _next_position(self, product_id: str) -> int:
        count = self.session.scalar(
            select(func.count(ProductMedia.id)).where(ProductMedia.product_id == product_id)
        )
        if (count or 0) >= MAX_PER_PRODUCT:
            raise ConflictError("MEDIA_LIMIT_REACHED")
        return int(count or 0)

    def _title(self, title: str | None, fallback: str) -> str:
        return " ".join((title or "").split())[:160] or fallback

    def add_image(
        self,
        product_id: str,
        data_base64: str,
        *,
        title: str | None = None,
        link_url: str | None = None,
        include_by_default: bool = False,
    ) -> ProductMedia:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        product = self._product(product_id)
        raw = (data_base64 or "").split(",", 1)[-1]  # accept data: URLs too
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise ConflictError("MEDIA_IMAGE_INVALID") from None
        if len(data) > MAX_IMAGE_BYTES:
            raise ConflictError("MEDIA_IMAGE_TOO_LARGE")
        content_type = sniff_image(data)
        if content_type is None:
            raise ConflictError("MEDIA_IMAGE_INVALID")
        item = ProductMedia(
            organization_id=self.tenant.organization_id,
            product_id=product.id,
            kind=MediaKind.IMAGE.value,
            title=self._title(title, f"{product.name} image"),
            link_url=_https(link_url, "MEDIA_LINK_INVALID"),
            content=data,
            content_type=content_type,
            size_bytes=len(data),
            include_by_default=bool(include_by_default),
            position=self._next_position(product.id),
        )
        self.session.add(item)
        self.session.flush()
        return item

    def add_video(
        self,
        product_id: str,
        url: str,
        *,
        title: str | None = None,
        include_by_default: bool = False,
    ) -> ProductMedia:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        product = self._product(product_id)
        link = _https(url, "MEDIA_VIDEO_LINK_INVALID")
        if link is None:
            raise ConflictError("MEDIA_VIDEO_LINK_INVALID")
        item = ProductMedia(
            organization_id=self.tenant.organization_id,
            product_id=product.id,
            kind=MediaKind.VIDEO.value,
            title=self._title(title, f"Watch: {product.name} in two minutes"),
            link_url=link,
            include_by_default=bool(include_by_default),
            position=self._next_position(product.id),
        )
        self.session.add(item)
        self.session.flush()
        return item

    def _get(self, product_id: str, media_id: str) -> ProductMedia:
        item = self.session.scalar(
            select(ProductMedia).where(
                ProductMedia.id == media_id,
                ProductMedia.product_id == product_id,
                ProductMedia.organization_id == self.tenant.organization_id,
            )
        )
        if item is None:
            raise NotFoundError("Image or video not found")
        return item

    def update(self, product_id: str, media_id: str, values: dict[str, Any]) -> ProductMedia:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        item = self._get(product_id, media_id)
        if "title" in values and values["title"] is not None:
            item.title = self._title(values["title"], item.title)
        if "link_url" in values:
            code = (
                "MEDIA_VIDEO_LINK_INVALID"
                if item.kind == MediaKind.VIDEO.value
                else "MEDIA_LINK_INVALID"
            )
            link = _https(values["link_url"], code)
            if item.kind == MediaKind.VIDEO.value and link is None:
                raise ConflictError("MEDIA_VIDEO_LINK_INVALID")
            item.link_url = link
        if values.get("include_by_default") is not None:
            item.include_by_default = bool(values["include_by_default"])
        if values.get("position") is not None:
            item.position = max(0, int(values["position"]))
        self.session.flush()
        return item

    def delete(self, product_id: str, media_id: str) -> None:
        require_permission(self.tenant, Permission.WRITE_CATALOG)
        self.session.delete(self._get(product_id, media_id))
        self.session.flush()


def email_media(
    session: Session,
    organization_id: str,
    product_id: str,
    media_ids: list[str] | None,
    base_url: str | None = None,
) -> tuple[EmailMedia, ...]:
    """What to show in one email: the chosen items, or the product's defaults when no choice
    was made. An empty list means no images or videos."""
    query = select(ProductMedia).where(
        ProductMedia.organization_id == organization_id,
        ProductMedia.product_id == product_id,
    )
    if media_ids is None:
        query = query.where(ProductMedia.include_by_default.is_(True))
    elif not media_ids:
        return ()
    else:
        query = query.where(ProductMedia.id.in_(list(media_ids)[:MAX_PER_EMAIL]))
    items = list(session.scalars(query.order_by(ProductMedia.position, ProductMedia.created_at)))
    if media_ids is not None and len(items) != len(set(list(media_ids)[:MAX_PER_EMAIL])):
        raise ConflictError("MEDIA_NOT_FOUND")
    result: list[EmailMedia] = []
    for item in items[:MAX_PER_EMAIL]:
        if item.kind == MediaKind.IMAGE.value:
            src = image_url(item, base_url)
            if src is None:
                continue  # no public address configured: an image could not load
            result.append(
                EmailMedia(kind="IMAGE", title=item.title, image_url=src, link_url=item.link_url)
            )
        else:
            result.append(
                EmailMedia(
                    kind="VIDEO",
                    title=item.title,
                    image_url=video_thumbnail(item.link_url or ""),
                    link_url=item.link_url,
                )
            )
    return tuple(result)


@dataclass(frozen=True)
class PublicImage:
    content: bytes
    content_type: str


def public_image(session: Session, media_id: str) -> PublicImage | None:
    item = session.get(ProductMedia, media_id)
    if (
        item is None
        or item.kind != MediaKind.IMAGE.value
        or not item.content
        or item.content_type not in {"image/png", "image/jpeg", "image/gif", "image/webp"}
    ):
        return None
    return PublicImage(item.content, item.content_type)
