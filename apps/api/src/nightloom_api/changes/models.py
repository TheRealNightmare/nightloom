"""ORM model for the change log."""

import uuid
from datetime import datetime
from enum import StrEnum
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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.auth import clock
from nightloom_api.infra.db import Base


def _now() -> datetime:
    return clock.utcnow()


class ChangeKind(StrEnum):
    ENTITY_ADDED = "entity_added"
    RELATIONSHIP_ADDED = "relationship_added"
    PROPERTY_CHANGED = "property_changed"


class GraphChange(Base):
    """One thing an observation added to or changed in a case's graph.

    The graph keeps only the latest state; this is its history. Written in
    the same PostgreSQL transaction as the job's (or the editor's) other
    records, right after the graph write. ``observed_at`` is the
    observation's time (a replay from the result cache keeps the original
    fetch time), ``recorded_at`` when the row was written. Deleted with the
    case, and an entity's rows (with those of its relationships) when the
    entity is deleted.
    """

    __tablename__ = "graph_changes"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('entity_added', 'relationship_added', 'property_changed')",
            name="kind_known",
        ),
        CheckConstraint(
            "(kind = 'relationship_added') = (rel_type IS NOT NULL)", name="relationship_fields"
        ),
        CheckConstraint(
            "(kind = 'property_changed') = (property IS NOT NULL)", name="property_set"
        ),
        Index("ix_graph_changes_case_observed", "case_id", "observed_at", "id"),
        Index("ix_graph_changes_case_entity", "case_id", "entity_key"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    # The entity added or changed; a relationship's source.
    entity_key: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str] = mapped_column(Text)
    # person when the entity (or either end of the relationship) is person-related.
    sensitivity: Mapped[str] = mapped_column(Text)
    rel_type: Mapped[str | None] = mapped_column(Text)
    target_key: Mapped[str | None] = mapped_column(Text, index=True)
    target_type: Mapped[str | None] = mapped_column(Text)
    property: Mapped[str | None] = mapped_column(Text)
    old_value: Mapped[Any] = mapped_column(JSONB, nullable=True)
    new_value: Mapped[Any] = mapped_column(JSONB, nullable=True)
    # Who: a Shuttle (its source name and job) or a person (source "manual").
    source: Mapped[str] = mapped_column(Text)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    def __repr__(self) -> str:
        return f"GraphChange(id={self.id!s}, kind={self.kind})"
