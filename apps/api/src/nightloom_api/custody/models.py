"""Evidence items and their chain of custody.

An :class:`EvidenceItem` is one file a case keeps as evidence: a file a
member uploaded, or a screenshot a Shuttle captured. The file itself is in
object storage, named by its SHA-256 (:mod:`nightloom_api.evidence`). Removing
an item deletes the file but keeps the row (``removed_at``), so the custody
log can still say what it was.

Every event in an item's life (captured, uploaded, accessed, attached,
verified, removed) is a :class:`CustodyEvent`: one append-only, hash-chained
log per case, like the audit log. A trigger refuses updates, and deletes
while the case exists; deleting the case deletes its log with it.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.infra.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class EvidenceItem(Base):
    __tablename__ = "evidence_items"
    __table_args__ = (
        CheckConstraint("kind IN ('upload', 'screenshot')", name="kind"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        # One live item per file and case: the same file uploaded twice is the same evidence.
        Index(
            "uq_evidence_items_case_id_sha256",
            "case_id",
            "sha256",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index("ix_evidence_items_case_id_entity_key", "case_id", "entity_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    # The object's name in storage: <sha256>.<extension>.
    name: Mapped[str] = mapped_column(Text)
    # The name it was uploaded with (uploads only), cleaned.
    filename: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    # Bytes; unknown for screenshots registered before 0.7 (null).
    size: Mapped[int | None] = mapped_column(BigInteger)
    description: Mapped[str | None] = mapped_column(Text)
    # The entity it is evidence for, if any (a key in the case's graph).
    entity_key: Mapped[str | None] = mapped_column(Text)
    added_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # The job that captured it (screenshots).
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class CustodyEvent(Base):
    __tablename__ = "custody_events"
    __table_args__ = (
        CheckConstraint("hash ~ '^[0-9a-f]{64}$'", name="hash"),
        Index("ix_custody_events_case_id_id", "case_id", "id"),
        Index("ix_custody_events_evidence_id", "evidence_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evidence_items.id", ondelete="CASCADE")
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    action: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Who, as it read at the time: a member's name, or "system:shuttle:<name>".
    actor_label: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    prev_hash: Mapped[str] = mapped_column(Text)
    hash: Mapped[str] = mapped_column(Text)
