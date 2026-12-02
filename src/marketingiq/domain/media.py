"""Product images and video links that can be shown in prospect emails.

Images are uploaded and kept in the database, then served from a public, unguessable address so
mail apps can load them. Videos are links (YouTube, Vimeo, a page with a demo); emails show a
preview picture or a button that opens the video, because mail apps cannot play video.
"""

from __future__ import annotations

import enum

from sqlalchemy import Boolean, ForeignKey, Index, Integer, LargeBinary, String
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain.models import Base, TimestampMixin, new_id

# Up to 16 MB in MySQL/MariaDB (a plain BLOB stops at 64 KB).
ImageBytes = LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql", "mariadb")


class MediaKind(enum.StrEnum):
    IMAGE = "IMAGE"
    VIDEO = "VIDEO"


class ProductMedia(Base, TimestampMixin):
    __tablename__ = "product_media"
    __table_args__ = (Index("ix_product_media_product", "product_id", "position"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("products.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    # Video: the video address. Image: optional page the picture opens when clicked.
    link_url: Mapped[str | None] = mapped_column(String(1000))
    content: Mapped[bytes | None] = mapped_column(ImageBytes)
    content_type: Mapped[str | None] = mapped_column(String(40))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    include_by_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
