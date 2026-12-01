"""SaaS accounts: organization status and plan, verified emails, invitations, own mailboxes.

Existing organizations stay ACTIVE on the Unlimited plan and keep using the server's mailbox;
existing users count as verified.

Revision ID: 20261202_32
Revises: 20261202_31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261202_32"
down_revision: str | None = "20261202_31"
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


ORG_COLUMNS = [
    sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
    sa.Column("plan", sa.String(24), nullable=False, server_default="UNLIMITED"),
    sa.Column("credit_limit", sa.Integer()),
    sa.Column("ai_limit", sa.Integer()),
    sa.Column("seat_limit", sa.Integer()),
    sa.Column("uses_platform_mailbox", sa.Boolean(), nullable=False, server_default=sa.text("1")),
    sa.Column("website", sa.String(300)),
    sa.Column("country_code", sa.String(2)),
    sa.Column("signup_note", sa.String(1000)),
    sa.Column("approved_at", sa.DateTime(timezone=True)),
]
USER_COLUMNS = [
    sa.Column("full_name", sa.String(160)),
    sa.Column("email_verified_at", sa.DateTime(timezone=True)),
]


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    org_columns = {c["name"] for c in inspector.get_columns("organizations")}
    for column in ORG_COLUMNS:
        if column.name not in org_columns:
            op.add_column("organizations", column)
    user_columns = {c["name"] for c in inspector.get_columns("users")}
    added_verified = "email_verified_at" not in user_columns
    for column in USER_COLUMNS:
        if column.name not in user_columns:
            op.add_column("users", column)
    if added_verified:
        op.execute(sa.text("UPDATE users SET email_verified_at = created_at"))

    existing = set(inspector.get_table_names())
    options = _table_options()
    if "organization_invites" not in existing:
        op.create_table(
            "organization_invites",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id",
                sa.String(36),
                sa.ForeignKey("organizations.id"),
                nullable=False,
            ),
            sa.Column("email", sa.String(320), nullable=False),
            sa.Column("role", sa.String(32), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column(
                "invited_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("accepted_at", sa.DateTime(timezone=True)),
            sa.Column("revoked_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("token_hash", name="uq_organization_invites_token"),
            **options,
        )
        op.create_index(
            "ix_organization_invites_org", "organization_invites", ["organization_id"]
        )
    if "organization_mailboxes" not in existing:
        op.create_table(
            "organization_mailboxes",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id",
                sa.String(36),
                sa.ForeignKey("organizations.id"),
                nullable=False,
            ),
            sa.Column("from_name", sa.String(120)),
            sa.Column("from_email", sa.String(320), nullable=False),
            sa.Column("smtp_host", sa.String(255), nullable=False),
            sa.Column("smtp_port", sa.Integer(), nullable=False),
            sa.Column("smtp_security", sa.String(16), nullable=False),
            sa.Column("smtp_username", sa.String(320), nullable=False),
            sa.Column("smtp_password", sa.Text(), nullable=False),
            sa.Column("imap_host", sa.String(255)),
            sa.Column("imap_port", sa.Integer()),
            sa.Column("imap_security", sa.String(16)),
            sa.Column("imap_username", sa.String(320)),
            sa.Column("imap_password", sa.Text()),
            sa.Column("imap_folder", sa.String(120)),
            sa.Column("verified_at", sa.DateTime(timezone=True)),
            sa.Column("last_error", sa.String(300)),
            sa.Column("last_checked_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", name="uq_organization_mailboxes_org"),
            **options,
        )


def downgrade() -> None:
    op.drop_table("organization_mailboxes")
    op.drop_table("organization_invites")
    for column in reversed(USER_COLUMNS):
        op.drop_column("users", column.name)
    for column in reversed(ORG_COLUMNS):
        op.drop_column("organizations", column.name)
