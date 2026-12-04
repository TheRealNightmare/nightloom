"""Scheduled monitoring.

Adds ``scan_schedules``: a profile run an owner set to repeat daily or
weekly on 1 to 25 entities of a case, started by the worker's sweep.

Revision ID: 0016_scan_schedules
Revises: 0015_change_log
Create Date: 2026-12-04 01:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_scan_schedules"
down_revision: str | Sequence[str] | None = "0015_change_log"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scan_schedules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Text(), nullable=False),
        sa.Column("profile_name", sa.Text(), nullable=False),
        sa.Column("entity_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("every", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_id", sa.Uuid(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_problem", sa.Text(), nullable=True),
        sa.CheckConstraint("every IN ('daily', 'weekly')", name=op.f("ck_scan_schedules_every")),
        sa.CheckConstraint(
            "jsonb_array_length(entity_keys) BETWEEN 1 AND 25",
            name=op.f("ck_scan_schedules_entity_count"),
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["cases.id"],
            name=op.f("fk_scan_schedules_case_id_cases"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_scan_schedules_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["last_run_id"],
            ["scan_runs.id"],
            name=op.f("fk_scan_schedules_last_run_id_scan_runs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scan_schedules")),
    )
    op.create_index(
        "ix_scan_schedules_case_id_created_at",
        "scan_schedules",
        ["case_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_scan_schedules_due",
        "scan_schedules",
        ["next_run_at"],
        unique=False,
        postgresql_where=sa.text("enabled"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_scan_schedules_due", table_name="scan_schedules", postgresql_where=sa.text("enabled")
    )
    op.drop_index("ix_scan_schedules_case_id_created_at", table_name="scan_schedules")
    op.drop_table("scan_schedules")
