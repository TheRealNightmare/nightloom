"""Users' AI providers, and the per-case "local models only" switch.

Adds ``ai_providers`` (each user's own model providers, with their API keys
encrypted) and ``cases.ai_local_only``.

Revision ID: 0018_ai_providers
Revises: 0017_ct_keyword_watches
Create Date: 2026-12-12 01:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018_ai_providers"
down_revision: str | Sequence[str] | None = "0017_ct_keyword_watches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_providers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("preset", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("api", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("local", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("key_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("key_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("key_hint", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("test_status", sa.Text(), server_default="untested", nullable=False),
        sa.Column("tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("test_message", sa.Text(), nullable=True),
        sa.Column(
            "models", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("api IN ('openai', 'anthropic')", name=op.f("ck_ai_providers_api")),
        sa.CheckConstraint(
            "test_status IN ('untested', 'testing', 'ok', 'failed')",
            name=op.f("ck_ai_providers_test_status"),
        ),
        sa.CheckConstraint(
            "(key_ciphertext IS NULL) = (key_nonce IS NULL)",
            name=op.f("ck_ai_providers_key_parts"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ai_providers_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_providers")),
    )
    op.create_index("ix_ai_providers_user_id_created_at", "ai_providers", ["user_id", "created_at"])
    op.create_index(
        "uq_ai_providers_one_default",
        "ai_providers",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.add_column(
        "cases",
        sa.Column("ai_local_only", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("cases", "ai_local_only")
    op.drop_index("uq_ai_providers_one_default", table_name="ai_providers")
    op.drop_index("ix_ai_providers_user_id_created_at", table_name="ai_providers")
    op.drop_table("ai_providers")
