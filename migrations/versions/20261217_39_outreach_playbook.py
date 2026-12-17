"""Outreach playbook: product proof points, organization postal address, first-email test
variants (per draft and per agent run).

Revision ID: 20261217_39
Revises: 20261214_38
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261217_39"
down_revision: str | None = "20261214_38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def _new_columns() -> list[tuple[str, sa.Column]]:
    return [
        ("products", sa.Column("proof_points", sa.JSON(), nullable=True)),
        ("organizations", sa.Column("postal_address", sa.String(300), nullable=True)),
        ("campaign_drafts", sa.Column("variant", sa.String(4), nullable=True)),
        (
            "agent_runs",
            sa.Column("test_variants", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        ),
    ]


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column in _new_columns():
        if column.name not in _columns(table):
            op.add_column(table, column)


def downgrade() -> None:
    for table, column in reversed(_new_columns()):
        if column.name in _columns(table):
            op.drop_column(table, column.name)
