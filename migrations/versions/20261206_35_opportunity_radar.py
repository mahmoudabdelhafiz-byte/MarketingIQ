"""Opportunity radar: per-product search profiles and the tenders and buying signals found.

Revision ID: 20261206_35
Revises: 20261203_34
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_35"
down_revision: str | None = "20261203_34"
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


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "opportunity_profiles" not in tables:
        op.create_table(
            "opportunity_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False),
            sa.Column("keywords", sa.JSON(), nullable=False),
            sa.Column("exclude_keywords", sa.JSON(), nullable=False),
            sa.Column("countries", sa.JSON(), nullable=False),
            sa.Column("sources", sa.JSON(), nullable=False),
            sa.Column("min_score", sa.Integer(), nullable=False, server_default="60"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("digest", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("last_run_at", sa.DateTime(timezone=True)),
            sa.Column("last_run_summary", sa.JSON()),
            *_stamps(),
            sa.UniqueConstraint(
                "organization_id", "product_id", name="uq_opportunity_profiles_product"
            ),
            **_table_options(),
        )
    if "opportunities" not in tables:
        op.create_table(
            "opportunities",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column("profile_id", sa.String(36)),
            sa.Column("product_id", sa.String(36)),
            sa.Column("source", sa.String(16), nullable=False),
            sa.Column("kind", sa.String(8), nullable=False),
            sa.Column("dedupe_key", sa.String(64), nullable=False),
            sa.Column("external_id", sa.String(120)),
            sa.Column("title", sa.String(500), nullable=False),
            sa.Column("buyer_name", sa.String(255)),
            sa.Column("buyer_domain", sa.String(255)),
            sa.Column("country", sa.String(80)),
            sa.Column("url", sa.String(2000)),
            sa.Column("published_at", sa.DateTime(timezone=True)),
            sa.Column("deadline_at", sa.DateTime(timezone=True)),
            sa.Column("value_text", sa.String(120)),
            sa.Column("summary", sa.Text()),
            sa.Column("fit_score", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fit_reason", sa.String(600)),
            sa.Column("status", sa.String(16), nullable=False, server_default="NEW"),
            sa.Column("notes", sa.Text()),
            sa.Column("organization_company_id", sa.String(36)),
            sa.Column("notified_at", sa.DateTime(timezone=True)),
            *_stamps(),
            sa.UniqueConstraint("organization_id", "dedupe_key", name="uq_opportunities_dedupe"),
            **_table_options(),
        )
        op.create_index(
            "ix_opportunities_org_status",
            "opportunities",
            ["organization_id", "status", "created_at"],
        )


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "opportunities" in tables:
        op.drop_index("ix_opportunities_org_status", table_name="opportunities")
        op.drop_table("opportunities")
    if "opportunity_profiles" in tables:
        op.drop_table("opportunity_profiles")
