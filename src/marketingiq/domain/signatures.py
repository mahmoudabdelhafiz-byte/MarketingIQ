"""Email signatures and the sender identity used to introduce the sender in drafts."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain.models import Base, TimestampMixin, new_id


class EmailSignature(Base, TimestampMixin):
    __tablename__ = "email_signatures"
    __table_args__ = (Index("ix_email_signatures_owner", "organization_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    # Who is writing: used in the draft's opening ("My name is …, … at …").
    sender_name: Mapped[str] = mapped_column(String(120), nullable=False)
    sender_title: Mapped[str | None] = mapped_column(String(120))
    sender_company: Mapped[str | None] = mapped_column(String(160))
    # The signature itself: cleaned HTML and a plain-text version for text-only mail clients.
    html: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
