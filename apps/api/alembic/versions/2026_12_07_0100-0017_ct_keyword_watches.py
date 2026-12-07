"""Certificate Transparency keyword watches.

Adds ``kind`` to ``ct_watches`` (``domain``, the hourly crt.sh watch, or
``keyword``, the daily lookalike search) and to ``ct_alerts``; a domain can
now have one watch of each kind in a case.

Revision ID: 0017_ct_keyword_watches
Revises: 0016_scan_schedules
Create Date: 2026-12-07 01:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_ct_keyword_watches"
down_revision: str | Sequence[str] | None = "0016_scan_schedules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ct_watches",
        sa.Column("kind", sa.Text(), server_default=sa.text("'domain'"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_ct_watches_kind"), "ct_watches", "kind IN ('domain', 'keyword')"
    )
    op.drop_constraint("uq_ct_watches_case_domain", "ct_watches", type_="unique")
    op.create_unique_constraint(
        "uq_ct_watches_case_domain_kind", "ct_watches", ["case_id", "domain", "kind"]
    )
    op.add_column(
        "ct_alerts",
        sa.Column("kind", sa.Text(), server_default=sa.text("'domain'"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("ct_alerts", "kind")
    op.execute("DELETE FROM ct_watches WHERE kind <> 'domain'")
    op.drop_constraint("uq_ct_watches_case_domain_kind", "ct_watches", type_="unique")
    op.create_unique_constraint("uq_ct_watches_case_domain", "ct_watches", ["case_id", "domain"])
    op.drop_constraint(op.f("ck_ct_watches_kind"), "ct_watches", type_="check")
    op.drop_column("ct_watches", "kind")
