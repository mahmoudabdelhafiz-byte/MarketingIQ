"""Email signatures (with the sender identity for drafts); signature on scheduled sends.

Revision ID: 20261201_30
Revises: 20261201_29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261201_30"
down_revision: str | None = "20261201_29"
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


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    if "email_signatures" not in existing:
        op.create_table(
            "email_signatures",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("label", sa.String(80), nullable=False),
            sa.Column("sender_name", sa.String(120), nullable=False),
            sa.Column("sender_title", sa.String(120)),
            sa.Column("sender_company", sa.String(160)),
            sa.Column("html", sa.Text(), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("is_default", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            **_table_options(),
        )
        op.create_index(
            "ix_email_signatures_owner", "email_signatures", ["organization_id", "user_id"]
        )
    columns = {c["name"] for c in inspector.get_columns("scheduled_sends")}
    if "signature_id" not in columns:
        op.add_column("scheduled_sends", sa.Column("signature_id", sa.String(36)))


def downgrade() -> None:
    op.drop_column("scheduled_sends", "signature_id")
    op.drop_table("email_signatures")
