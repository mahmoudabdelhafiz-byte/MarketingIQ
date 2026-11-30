"""Outreach sequence steps (drafts for approval) and contact consent records.

Revision ID: 20261130_28
Revises: 20261128_27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261130_28"
down_revision: str | None = "20261128_27"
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
    if "outreach_sequence_steps" not in existing:
        op.create_table(
            "outreach_sequence_steps",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column(
                "organization_company_id",
                sa.String(36),
                sa.ForeignKey("organization_companies.id"),
                nullable=False,
            ),
            sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False),
            sa.Column(
                "contact_id", sa.String(36), sa.ForeignKey("contact_candidates.id"), nullable=False
            ),
            sa.Column("playbook", sa.String(80), nullable=False),
            sa.Column("step", sa.Integer(), nullable=False),
            sa.Column("channel", sa.String(30), nullable=False),
            sa.Column("purpose", sa.String(500), nullable=False),
            sa.Column("planned_for", sa.Date(), nullable=False),
            sa.Column("calendar_note", sa.String(255)),
            sa.Column("language", sa.String(10), nullable=False),
            sa.Column("subject", sa.String(255)),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column(
                "status",
                sa.Enum(
                    "DRAFT", "BLOCKED", "APPROVED", "DONE", "SKIPPED",
                    name="outreach_sequence_step_status", native_enum=False,
                    create_constraint=True,
                ),
                nullable=False,
            ),  # fmt: skip
            sa.Column("blocked_reason", sa.String(255)),
            sa.Column("draft_source", sa.String(30), nullable=False),
            sa.Column("prompt_ref", sa.String(100)),
            sa.Column("evidence", sa.JSON()),
            sa.Column(
                "created_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("decided_by_user_id", sa.String(36), sa.ForeignKey("users.id")),
            sa.Column("decided_at", sa.DateTime(timezone=True)),
            **options,
        )
        op.create_index(
            "ix_outreach_sequence_steps_organization_id",
            "outreach_sequence_steps",
            ["organization_id"],
        )
        op.create_index(
            "ix_sequence_steps_scope",
            "outreach_sequence_steps",
            ["organization_company_id", "product_id", "contact_id"],
        )
    if "contact_consents" not in existing:
        op.create_table(
            "contact_consents",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False
            ),
            sa.Column(
                "contact_id", sa.String(36), sa.ForeignKey("contact_candidates.id"), nullable=False
            ),
            sa.Column("channel", sa.String(20), nullable=False),
            sa.Column(
                "basis",
                sa.Enum(
                    "CONSENT", "EXISTING_RELATIONSHIP", "LEGAL_REVIEWED",
                    name="contact_consent_basis", native_enum=False, create_constraint=True,
                ),
                nullable=False,
            ),  # fmt: skip
            sa.Column("source", sa.String(500), nullable=False),
            sa.Column("obtained_on", sa.Date()),
            sa.Column(
                "recorded_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
            ),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
            sa.Column("withdrawn_reason", sa.String(255)),
            **options,
        )
        op.create_index(
            "ix_contact_consents_organization_id", "contact_consents", ["organization_id"]
        )
        op.create_index("ix_contact_consents_contact_id", "contact_consents", ["contact_id"])


def downgrade() -> None:
    op.drop_table("contact_consents")
    op.drop_table("outreach_sequence_steps")
