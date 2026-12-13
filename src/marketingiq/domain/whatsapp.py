"""WhatsApp through Kapso (official WhatsApp Cloud API): each organization's own number,
conversations with people who wrote first or agreed to be contacted, and alerts to admins.

WhatsApp does not allow first contact with people who have not agreed to hear from the
business; ReachFits never starts a WhatsApp conversation from discovery or the campaign agent.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from marketingiq.domain.models import Base, TimestampMixin, new_id


class WhatsAppDirection(enum.StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class WhatsAppConnection(Base, TimestampMixin):
    __tablename__ = "whatsapp_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", name="uq_whatsapp_connections_org"),
        UniqueConstraint("webhook_token", name="uq_whatsapp_connections_token"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    phone_number_id: Mapped[str] = mapped_column(String(64), nullable=False)
    display_number: Mapped[str | None] = mapped_column(String(32))
    # Kapso calls /webhooks/whatsapp/<webhook_token>, signed with the (encrypted) secret.
    webhook_token: Mapped[str] = mapped_column(String(64), nullable=False)
    webhook_secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    webhook_registered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Approved templates: to start a chat with someone who agreed, and for admin alerts.
    intro_template: Mapped[str | None] = mapped_column(String(120))
    alerts_template: Mapped[str | None] = mapped_column(String(120))
    template_language: Mapped[str] = mapped_column(String(10), nullable=False, default="en")
    alerts_phone: Mapped[str | None] = mapped_column(String(20))
    alerts_sent: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))


class WhatsAppConversation(Base, TimestampMixin):
    __tablename__ = "whatsapp_conversations"
    __table_args__ = (
        UniqueConstraint("organization_id", "wa_phone", name="uq_whatsapp_conversations_phone"),
        Index("ix_whatsapp_conversations_recent", "organization_id", "last_message_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    wa_phone: Mapped[str] = mapped_column(String(20), nullable=False)  # digits, country code
    contact_name: Mapped[str | None] = mapped_column(String(200))
    organization_company_id: Mapped[str | None] = mapped_column(String(36))
    product_id: Mapped[str | None] = mapped_column(String(36))
    inbound_reply_id: Mapped[str | None] = mapped_column(String(36))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # WhatsApp allows free-form replies for 24 hours after the person's last message.
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_preview: Mapped[str | None] = mapped_column(String(200))
    unread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class WhatsAppMessage(Base, TimestampMixin):
    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        UniqueConstraint("organization_id", "wamid", name="uq_whatsapp_messages_wamid"),
        Index("ix_whatsapp_messages_conversation", "conversation_id", "sent_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("whatsapp_conversations.id"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    wamid: Mapped[str | None] = mapped_column(String(200))
    message_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    template_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="sent")
    error: Mapped[str | None] = mapped_column(String(300))
    sent_by_user_id: Mapped[str | None] = mapped_column(String(36))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
