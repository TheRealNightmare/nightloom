"""The change log.

Adds ``graph_changes``: what each observation added to a case's graph (an
entity, a relationship) or changed in it (a property's value), written by
the worker and the graph API next to the graph write.

Revision ID: 0015_change_log
Revises: 0014_ct_monitoring
Create Date: 2026-11-30 01:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015_change_log"
down_revision: str | Sequence[str] | None = "0014_ct_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_changes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("entity_key", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("sensitivity", sa.Text(), nullable=False),
        sa.Column("rel_type", sa.Text(), nullable=True),
        sa.Column("target_key", sa.Text(), nullable=True),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("property", sa.Text(), nullable=True),
        sa.Column("old_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('entity_added', 'relationship_added', 'property_changed')",
            name=op.f("ck_graph_changes_kind_known"),
        ),
        sa.CheckConstraint(
            "(kind = 'relationship_added') = (rel_type IS NOT NULL)",
            name=op.f("ck_graph_changes_relationship_fields"),
        ),
        sa.CheckConstraint(
            "(kind = 'property_changed') = (property IS NOT NULL)",
            name=op.f("ck_graph_changes_property_set"),
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["cases.id"],
            name=op.f("fk_graph_changes_case_id_cases"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_graph_changes_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_graph_changes_actor_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_graph_changes")),
    )
    op.create_index(
        "ix_graph_changes_case_observed",
        "graph_changes",
        ["case_id", "observed_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_graph_changes_case_entity", "graph_changes", ["case_id", "entity_key"], unique=False
    )
    op.create_index(
        op.f("ix_graph_changes_target_key"), "graph_changes", ["target_key"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_graph_changes_target_key"), table_name="graph_changes")
    op.drop_index("ix_graph_changes_case_entity", table_name="graph_changes")
    op.drop_index("ix_graph_changes_case_observed", table_name="graph_changes")
    op.drop_table("graph_changes")
