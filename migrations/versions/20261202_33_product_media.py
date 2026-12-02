"""Product images and video links for emails; scheduled sends remember the chosen ones.

Revision ID: 20261202_33
Revises: 20261202_32
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "20261202_33"
down_revision: str | None = "20261202_32"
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
    if "product_media" not in set(inspector.get_table_names()):
        op.create_table(
            "product_media",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id",
                sa.String(36),
                sa.ForeignKey("organizations.id"),
                nullable=False,
            ),
            sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False),
            sa.Column("kind", sa.String(8), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("link_url", sa.String(1000)),
            sa.Column(
                "content",
                sa.LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql", "mariadb"),
            ),
            sa.Column("content_type", sa.String(40)),
            sa.Column("size_bytes", sa.Integer()),
            sa.Column("include_by_default", sa.Boolean(), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            **_table_options(),
        )
        op.create_index("ix_product_media_product", "product_media", ["product_id", "position"])
    columns = {c["name"] for c in inspector.get_columns("scheduled_sends")}
    if "media_ids" not in columns:
        op.add_column("scheduled_sends", sa.Column("media_ids", sa.JSON()))


def downgrade() -> None:
    op.drop_column("scheduled_sends", "media_ids")
    op.drop_table("product_media")
