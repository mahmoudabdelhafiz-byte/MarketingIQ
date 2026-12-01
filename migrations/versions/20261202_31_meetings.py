"""Meetings: calendar connections (Google / Microsoft 365), booking settings and meetings.

Revision ID: 20261202_31
Revises: 20261201_30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261202_31"
down_revision: str | None = "20261201_30"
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


def _owner_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
        ),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
    ]


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    options = _table_options()
    if "calendar_connections" not in existing:
        op.create_table(
            "calendar_connections",
            *_owner_columns(),
            sa.Column("provider", sa.String(16), nullable=False),
            sa.Column("account_email", sa.String(320)),
            sa.Column("access_token", sa.Text(), nullable=False),
            sa.Column("refresh_token", sa.Text()),
            sa.Column("expires_at", sa.DateTime(timezone=True)),
            sa.Column("scopes", sa.String(1000)),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("last_error", sa.String(200)),
            sa.Column("last_used_at", sa.DateTime(timezone=True)),
            *_timestamps(),
            sa.UniqueConstraint(
                "organization_id", "user_id", name="uq_calendar_connections_owner"
            ),
            **options,
        )
    if "booking_settings" not in existing:
        op.create_table(
            "booking_settings",
            *_owner_columns(),
            sa.Column("slug", sa.String(60), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("host_name", sa.String(120), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("description", sa.String(1000)),
            sa.Column("duration_minutes", sa.Integer(), nullable=False),
            sa.Column("buffer_minutes", sa.Integer(), nullable=False),
            sa.Column("min_notice_hours", sa.Integer(), nullable=False),
            sa.Column("horizon_days", sa.Integer(), nullable=False),
            sa.Column("max_per_day", sa.Integer(), nullable=False),
            sa.Column("timezone", sa.String(64), nullable=False),
            sa.Column("weekdays", sa.JSON(), nullable=False),
            sa.Column("day_start", sa.String(5), nullable=False),
            sa.Column("day_end", sa.String(5), nullable=False),
            sa.Column("conference", sa.String(16), nullable=False),
            sa.Column("location_url", sa.String(500)),
            *_timestamps(),
            sa.UniqueConstraint("organization_id", "user_id", name="uq_booking_settings_owner"),
            sa.UniqueConstraint("slug", name="uq_booking_settings_slug"),
            **options,
        )
    if "meetings" not in existing:
        op.create_table(
            "meetings",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id",
                sa.String(36),
                sa.ForeignKey("organizations.id"),
                nullable=False,
            ),
            sa.Column("host_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("organization_company_id", sa.String(36)),
            sa.Column("send_attempt_id", sa.String(36)),
            sa.Column("inbound_reply_id", sa.String(36)),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("guest_name", sa.String(160), nullable=False),
            sa.Column("guest_email", sa.String(320), nullable=False),
            sa.Column("guest_company", sa.String(160)),
            sa.Column("guest_note", sa.Text()),
            sa.Column("guest_timezone", sa.String(64)),
            sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("source", sa.String(24), nullable=False),
            sa.Column("provider", sa.String(16)),
            sa.Column("provider_event_id", sa.String(255)),
            sa.Column("join_url", sa.String(1000)),
            sa.Column("outcome", sa.String(16)),
            sa.Column("outcome_note", sa.String(2000)),
            sa.Column("details", sa.JSON()),
            sa.Column("cancelled_at", sa.DateTime(timezone=True)),
            sa.Column("completed_at", sa.DateTime(timezone=True)),
            *_timestamps(),
            **options,
        )
        op.create_index("ix_meetings_org_start", "meetings", ["organization_id", "start_at"])
        op.create_index("ix_meetings_host_start", "meetings", ["host_user_id", "start_at"])


def downgrade() -> None:
    op.drop_table("meetings")
    op.drop_table("booking_settings")
    op.drop_table("calendar_connections")
