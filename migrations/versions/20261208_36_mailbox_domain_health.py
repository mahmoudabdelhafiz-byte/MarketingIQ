"""Mailboxes: sending-domain health check (SPF, DKIM, DMARC, MX) and the DKIM selector.
Opportunities: when a closing-soon reminder was sent.

Revision ID: 20261208_36
Revises: 20261206_35
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_36"
down_revision: str | None = "20261206_35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("dkim_selector", sa.String(63)),
    ("domain_health", sa.JSON()),
    ("domain_checked_at", sa.DateTime(timezone=True)),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _columns("organization_mailboxes")
    for name, kind in COLUMNS:
        if name not in existing:
            op.add_column("organization_mailboxes", sa.Column(name, kind, nullable=True))
    if "reminded_at" not in _columns("opportunities"):
        op.add_column(
            "opportunities", sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    if "reminded_at" in _columns("opportunities"):
        op.drop_column("opportunities", "reminded_at")
    existing = _columns("organization_mailboxes")
    for name, _ in reversed(COLUMNS):
        if name in existing:
            op.drop_column("organization_mailboxes", name)
