"""Opportunity profiles: when worldwide tenders were last fetched, and what was found.

Revision ID: 20261209_37
Revises: 20261208_36
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261209_37"
down_revision: str | None = "20261208_36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("opportunity_profiles")}


def upgrade() -> None:
    existing = _columns()
    if "global_last_run_at" not in existing:
        op.add_column(
            "opportunity_profiles",
            sa.Column("global_last_run_at", sa.DateTime(timezone=True), nullable=True),
        )
    if "global_last_run_summary" not in existing:
        op.add_column(
            "opportunity_profiles", sa.Column("global_last_run_summary", sa.JSON(), nullable=True)
        )


def downgrade() -> None:
    existing = _columns()
    for name in ("global_last_run_summary", "global_last_run_at"):
        if name in existing:
            op.drop_column("opportunity_profiles", name)
