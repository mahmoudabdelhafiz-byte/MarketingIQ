"""Marketing employee: profile and schedule, daily reports and chat messages.

Revision ID: 20261221_41
Revises: 20261220_40
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261221_41"
down_revision: str | None = "20261220_40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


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


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    existing = _tables()
    options = _table_options()
    if "marketing_employees" not in existing:
        op.create_table(
            "marketing_employees",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column("acting_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("timezone", sa.String(64), nullable=False),
            sa.Column("work_days", sa.JSON(), nullable=False),
            sa.Column("shift_hour", sa.Integer(), nullable=False),
            sa.Column("daily_target", sa.Integer(), nullable=False),
            sa.Column("daily_credit_budget", sa.Integer(), nullable=False),
            sa.Column("product_ids", sa.JSON(), nullable=False),
            sa.Column("countries", sa.JSON(), nullable=False),
            sa.Column("next_product_index", sa.Integer(), nullable=False),
            sa.Column("last_shift_date", sa.String(10), nullable=True),
            sa.Column("current_run_id", sa.String(36), nullable=True),
            sa.Column("lessons", sa.JSON(), nullable=False),
            sa.Column("learned_from", sa.JSON(), nullable=False),
            sa.Column("office_key_hash", sa.String(64), nullable=True),
            *_timestamps(),
            sa.UniqueConstraint("organization_id", name="uq_marketing_employee_org"),
            **options,
        )
        op.create_index(
            "ix_marketing_employees_office_key_hash", "marketing_employees", ["office_key_hash"]
        )
    if "employee_reports" not in existing:
        op.create_table(
            "employee_reports",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column(
                "employee_id",
                sa.String(36),
                sa.ForeignKey("marketing_employees.id"),
                nullable=False,
            ),
            sa.Column("date", sa.String(10), nullable=False),
            sa.Column("summary_lines", sa.JSON(), nullable=False),
            sa.Column("plan", sa.JSON(), nullable=False),
            sa.Column("needs_you", sa.JSON(), nullable=False),
            sa.Column("agent_run_id", sa.String(36), nullable=True),
            *_timestamps(),
            **options,
        )
        op.create_index(
            "ix_employee_reports_org_date", "employee_reports", ["organization_id", "date"]
        )
    if "employee_messages" not in existing:
        op.create_table(
            "employee_messages",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column(
                "employee_id",
                sa.String(36),
                sa.ForeignKey("marketing_employees.id"),
                nullable=False,
            ),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("asker", sa.String(120), nullable=True),
            sa.Column("text", sa.Text(), nullable=False),
            *_timestamps(),
            **options,
        )
        op.create_index(
            "ix_employee_messages_org_created",
            "employee_messages",
            ["organization_id", "created_at"],
        )


def downgrade() -> None:
    existing = _tables()
    for table in ("employee_messages", "employee_reports", "marketing_employees"):
        if table in existing:
            op.drop_table(table)
