"""Change log responses."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from nightloom_api.changes.models import ChangeKind, GraphChange


class ChangeOut(BaseModel):
    id: int
    kind: ChangeKind
    observed_at: datetime
    recorded_at: datetime
    # The entity added or changed, or the relationship's source.
    entity_key: str
    entity_type: str
    sensitivity: str
    # A relationship: its type and target.
    relationship_type: str | None
    target_key: str | None
    target_type: str | None
    # A property change: which one, and its value before (null if it had none) and after.
    property: str | None
    old_value: Any
    new_value: Any
    # A Shuttle's source name and job, or "manual" and who added it.
    source: str
    job_id: uuid.UUID | None
    actor_id: uuid.UUID | None

    @classmethod
    def build(cls, row: GraphChange) -> "ChangeOut":
        return cls(
            id=row.id,
            kind=ChangeKind(row.kind),
            observed_at=row.observed_at,
            recorded_at=row.recorded_at,
            entity_key=row.entity_key,
            entity_type=row.entity_type,
            sensitivity=row.sensitivity,
            relationship_type=row.rel_type,
            target_key=row.target_key,
            target_type=row.target_type,
            property=row.property,
            old_value=row.old_value,
            new_value=row.new_value,
            source=row.source,
            job_id=row.job_id,
            actor_id=row.actor_id,
        )


class ChangeCounts(BaseModel):
    entity_added: int
    relationship_added: int
    property_changed: int


class ChangeList(BaseModel):
    items: list[ChangeOut]
    # Pass as `cursor` for the next (older) page; null on the last page.
    next_cursor: str | None
    # How many changes of each kind the whole window holds.
    counts: ChangeCounts
