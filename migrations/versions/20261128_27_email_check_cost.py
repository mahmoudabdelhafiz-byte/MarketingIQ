"""Price per email check (Reoon / ZeroBounce mailbox verification) in cost settings.

Revision ID: 20261128_27
Revises: 20261121_26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261128_27"
down_revision: str | None = "20261121_26"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organization_cost_settings",
        sa.Column("email_check_cost", sa.Numeric(12, 4), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("organization_cost_settings", "email_check_cost")
