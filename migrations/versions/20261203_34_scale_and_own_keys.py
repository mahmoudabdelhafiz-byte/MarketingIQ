"""Several mailboxes per organization (daily limits, warm-up, pause), the mailbox each email
went out from, and subscribers' own data keys.

Existing mailboxes keep sending without warm-up at 40 a day; existing organizations keep using
the platform's data access.

Revision ID: 20261203_34
Revises: 20261202_33
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261203_34"
down_revision: str | None = "20261202_33"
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


MAILBOX_COLUMNS = [
    sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="40"),
    sa.Column("warmup_started_at", sa.DateTime(timezone=True)),
    sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
    sa.Column("paused_reason", sa.String(200)),
    sa.Column("resumed_at", sa.DateTime(timezone=True)),
]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    org_columns = {c["name"] for c in inspector.get_columns("organizations")}
    if "uses_platform_data" not in org_columns:
        op.add_column(
            "organizations",
            sa.Column(
                "uses_platform_data", sa.Boolean(), nullable=False, server_default=sa.text("1")
            ),
        )

    attempt_columns = {c["name"] for c in inspector.get_columns("outbound_send_attempts")}
    if "mailbox_id" not in attempt_columns:
        op.add_column("outbound_send_attempts", sa.Column("mailbox_id", sa.String(36)))
        op.create_index(
            "ix_outbound_send_attempts_mailbox",
            "outbound_send_attempts",
            ["mailbox_id", "requested_at"],
        )

    mailbox_columns = {c["name"] for c in inspector.get_columns("organization_mailboxes")}
    for column in MAILBOX_COLUMNS:
        if column.name not in mailbox_columns:
            op.add_column("organization_mailboxes", column)
    indexes = {i["name"] for i in inspector.get_indexes("organization_mailboxes")}
    if "ix_organization_mailboxes_org" not in indexes:
        # Created first: the foreign key needs an index once the unique one is gone.
        op.create_index(
            "ix_organization_mailboxes_org", "organization_mailboxes", ["organization_id"]
        )
    uniques = {u["name"] for u in inspector.get_unique_constraints("organization_mailboxes")}
    if "uq_organization_mailboxes_org" in uniques or "uq_organization_mailboxes_org" in indexes:
        with op.batch_alter_table("organization_mailboxes") as batch:
            batch.drop_constraint("uq_organization_mailboxes_org", type_="unique")

    if "organization_data_keys" not in set(inspector.get_table_names()):
        op.create_table(
            "organization_data_keys",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id",
                sa.String(36),
                sa.ForeignKey("organizations.id"),
                nullable=False,
            ),
            sa.Column("provider", sa.String(16), nullable=False),
            sa.Column("api_key", sa.Text(), nullable=False),
            sa.Column("last_four", sa.String(4)),
            sa.Column("checked_at", sa.DateTime(timezone=True)),
            sa.Column("last_error", sa.String(200)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "provider", name="uq_organization_data_keys"),
            **_table_options(),
        )


def downgrade() -> None:
    op.drop_table("organization_data_keys")
    with op.batch_alter_table("organization_mailboxes") as batch:
        batch.create_unique_constraint("uq_organization_mailboxes_org", ["organization_id"])
    op.drop_index("ix_organization_mailboxes_org", table_name="organization_mailboxes")
    for column in reversed(MAILBOX_COLUMNS):
        op.drop_column("organization_mailboxes", column.name)
    op.drop_index("ix_outbound_send_attempts_mailbox", table_name="outbound_send_attempts")
    op.drop_column("outbound_send_attempts", "mailbox_id")
    op.drop_column("organizations", "uses_platform_data")
