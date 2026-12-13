"""WhatsApp through Kapso: per-organization connection, conversations and messages.

Revision ID: 20261214_38
Revises: 20261209_37
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_38"
down_revision: str | None = "20261209_37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _table_options() -> dict[str, str]:
    """Match the charset/collation of the referenced tables, or MySQL rejects the foreign keys."""
    bind = op.get_bind()
    if bind.dialect.name not in {"mysql", "mariadb"}:
        return {}
    collation = bind.execute(
        sa.text(
            "SELECT table_collation FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = 'organizations'"
        )
    ).scalar()
    if not collation:
        return {}
    return {"mysql_charset": collation.split("_", 1)[0], "mysql_collate": collation}


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    ]


def _org() -> sa.Column:
    return sa.Column(
        "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
    )


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    options = _table_options()
    if "whatsapp_connections" not in tables:
        op.create_table(
            "whatsapp_connections",
            sa.Column("id", sa.String(36), primary_key=True),
            _org(),
            sa.Column("api_key_encrypted", sa.Text(), nullable=False),
            sa.Column("phone_number_id", sa.String(64), nullable=False),
            sa.Column("display_number", sa.String(32)),
            sa.Column("webhook_token", sa.String(64), nullable=False),
            sa.Column("webhook_secret_encrypted", sa.Text(), nullable=False),
            sa.Column(
                "webhook_registered", sa.Boolean(), nullable=False, server_default=sa.text("0")
            ),
            sa.Column("intro_template", sa.String(120)),
            sa.Column("alerts_template", sa.String(120)),
            sa.Column("template_language", sa.String(10), nullable=False, server_default="en"),
            sa.Column("alerts_phone", sa.String(20)),
            sa.Column("alerts_sent", sa.JSON()),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("last_inbound_at", sa.DateTime(timezone=True)),
            sa.Column("last_error", sa.String(300)),
            *_stamps(),
            sa.UniqueConstraint("organization_id", name="uq_whatsapp_connections_org"),
            sa.UniqueConstraint("webhook_token", name="uq_whatsapp_connections_token"),
            **options,
        )
    if "whatsapp_conversations" not in tables:
        op.create_table(
            "whatsapp_conversations",
            sa.Column("id", sa.String(36), primary_key=True),
            _org(),
            sa.Column("wa_phone", sa.String(20), nullable=False),
            sa.Column("contact_name", sa.String(200)),
            sa.Column("organization_company_id", sa.String(36)),
            sa.Column("product_id", sa.String(36)),
            sa.Column("inbound_reply_id", sa.String(36)),
            sa.Column("last_message_at", sa.DateTime(timezone=True)),
            sa.Column("last_inbound_at", sa.DateTime(timezone=True)),
            sa.Column("last_preview", sa.String(200)),
            sa.Column("unread", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            *_stamps(),
            sa.UniqueConstraint(
                "organization_id", "wa_phone", name="uq_whatsapp_conversations_phone"
            ),
            **options,
        )
        op.create_index(
            "ix_whatsapp_conversations_recent",
            "whatsapp_conversations",
            ["organization_id", "last_message_at"],
        )
    if "whatsapp_messages" not in tables:
        op.create_table(
            "whatsapp_messages",
            sa.Column("id", sa.String(36), primary_key=True),
            _org(),
            sa.Column(
                "conversation_id",
                sa.String(36),
                sa.ForeignKey("whatsapp_conversations.id"),
                nullable=False,
            ),
            sa.Column("direction", sa.String(8), nullable=False),
            sa.Column("wamid", sa.String(200)),
            sa.Column("message_type", sa.String(20), nullable=False, server_default="text"),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("template_name", sa.String(120)),
            sa.Column("status", sa.String(16), nullable=False, server_default="sent"),
            sa.Column("error", sa.String(300)),
            sa.Column("sent_by_user_id", sa.String(36)),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
            *_stamps(),
            sa.UniqueConstraint("organization_id", "wamid", name="uq_whatsapp_messages_wamid"),
            **options,
        )
        op.create_index(
            "ix_whatsapp_messages_conversation",
            "whatsapp_messages",
            ["conversation_id", "sent_at"],
        )


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "whatsapp_messages" in tables:
        op.drop_index("ix_whatsapp_messages_conversation", table_name="whatsapp_messages")
        op.drop_table("whatsapp_messages")
    if "whatsapp_conversations" in tables:
        op.drop_index("ix_whatsapp_conversations_recent", table_name="whatsapp_conversations")
        op.drop_table("whatsapp_conversations")
    if "whatsapp_connections" in tables:
        op.drop_table("whatsapp_connections")
