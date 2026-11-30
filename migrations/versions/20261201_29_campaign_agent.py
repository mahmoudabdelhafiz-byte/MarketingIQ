"""Campaign agent runs and scheduled sends.

Revision ID: 20261201_29
Revises: 20261130_28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261201_29"
down_revision: str | None = "20261130_28"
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
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    options = _table_options()
    if "agent_runs" not in existing:
        op.create_table(
            "agent_runs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column(
                "created_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
            ),
            sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False),
            sa.Column("instruction", sa.Text(), nullable=False),
            sa.Column("target_count", sa.Integer(), nullable=False),
            sa.Column("countries", sa.JSON(), nullable=False),
            sa.Column("credit_budget", sa.Integer(), nullable=False),
            sa.Column("credits_used", sa.Integer(), nullable=False),
            sa.Column("discovery_rounds", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("items", sa.JSON(), nullable=False),
            sa.Column("events", sa.JSON(), nullable=False),
            sa.Column("error", sa.String(500)),
            sa.Column("locked_until", sa.DateTime(timezone=True)),
            sa.Column("finished_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            **options,
        )
        op.create_index(
            "ix_agent_runs_org_created", "agent_runs", ["organization_id", "created_at"]
        )
    if "scheduled_sends" not in existing:
        op.create_table(
            "scheduled_sends",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column("agent_run_id", sa.String(36), sa.ForeignKey("agent_runs.id")),
            sa.Column(
                "organization_company_id",
                sa.String(36),
                sa.ForeignKey("organization_companies.id"),
                nullable=False,
            ),
            sa.Column(
                "draft_id", sa.String(36), sa.ForeignKey("campaign_drafts.id"), nullable=False
            ),
            sa.Column(
                "approved_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
            ),
            sa.Column("send_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("country", sa.String(2)),
            sa.Column("lawful_basis", sa.String(32)),
            sa.Column("lawful_basis_source", sa.String(500)),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("attempt_id", sa.String(36)),
            sa.Column("error", sa.String(500)),
            sa.Column("sent_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            **options,
        )
        op.create_index("ix_scheduled_sends_due", "scheduled_sends", ["status", "send_at"])


def downgrade() -> None:
    op.drop_table("scheduled_sends")
    op.drop_table("agent_runs")
