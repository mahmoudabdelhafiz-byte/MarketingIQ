"""Per-member access: sections, sending, products and a monthly credit limit, on
memberships and on invitations (applied when the invitation is accepted).

Revision ID: 20261220_40
Revises: 20261217_39
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261220_40"
down_revision: str | None = "20261217_39"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _new_columns() -> list[tuple[str, sa.Column]]:
    return [
        ("organization_memberships", sa.Column("access", sa.JSON(), nullable=True)),
        ("organization_invites", sa.Column("access", sa.JSON(), nullable=True)),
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
