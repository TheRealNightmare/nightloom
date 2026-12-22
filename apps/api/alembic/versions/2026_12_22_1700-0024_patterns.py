"""Patterns: users' saved playbooks, and pattern runs.

Revision ID: 0024_patterns
Revises: 0023_stix_imports
Create Date: 2026-12-22 17:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_patterns"
down_revision: str | Sequence[str] | None = "0023_stix_imports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "patterns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("shared", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "jsonb_array_length(steps) BETWEEN 1 AND 5", name=op.f("ck_patterns_step_count")
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_patterns_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patterns")),
    )
    op.create_index(
        "uq_patterns_owner_id_lower_name",
        "patterns",
        ["owner_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_index(
        "ix_patterns_shared", "patterns", ["shared"], postgresql_where=sa.text("shared")
    )
    op.add_column(
        "scan_runs",
        sa.Column(
            "pattern_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "scan_runs",
        sa.Column("step", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("jobs", sa.Column("run_step", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "run_step")
    op.drop_column("scan_runs", "step")
    op.drop_column("scan_runs", "pattern_steps")
    op.drop_index("ix_patterns_shared", table_name="patterns")
    op.drop_index("uq_patterns_owner_id_lower_name", table_name="patterns")
    op.drop_table("patterns")
