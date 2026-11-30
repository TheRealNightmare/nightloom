"""Writing and reading the change log.

The worker (for each finding it merges) and the graph API (for what editors
add by hand) record what an upsert added or changed, in the PostgreSQL
transaction they already hold, right after the graph write. Members read it
back as "what changed between two dates", newest first.
"""

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.changes.models import ChangeKind, GraphChange
from nightloom_api.graph.repository import EntityRecord, RelationshipRecord
from nightloom_core.entities import Sensitivity
from nightloom_core.provenance import Observation

# Most changes a list returns at once.
MAX_PAGE = 200
DEFAULT_PAGE = 50


def _json(value: Any) -> Any:
    """A property value as JSON (datetimes and dates as ISO 8601 text)."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [_json(item) for item in value]
    if isinstance(value, dict):
        return {str(name): _json(item) for name, item in value.items()}
    return value


def entity_changes(
    case_id: uuid.UUID,
    record: EntityRecord,
    observation: Observation,
    *,
    job_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
) -> list[GraphChange]:
    """The rows an entity upsert adds: the entity, or each property it changed."""
    common: dict[str, Any] = {
        "case_id": case_id,
        "observed_at": observation.observed_at,
        "entity_key": record.key,
        "entity_type": record.type.value,
        "sensitivity": record.sensitivity.value,
        "source": observation.source,
        "job_id": job_id,
        "actor_id": actor_id,
    }
    if record.created:
        return [GraphChange(kind=ChangeKind.ENTITY_ADDED.value, **common)]
    return [
        GraphChange(
            kind=ChangeKind.PROPERTY_CHANGED.value,
            property=change.name,
            old_value=_json(change.old),
            new_value=_json(change.new),
            **common,
        )
        for change in record.changes
    ]


def relationship_changes(
    case_id: uuid.UUID,
    record: RelationshipRecord,
    observation: Observation,
    *,
    job_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
) -> list[GraphChange]:
    """The row a relationship upsert adds when it created the relationship."""
    if not record.created or record.source_type is None or record.target_type is None:
        return []
    # Unknown sensitivity counts as personal, like everywhere else.
    ends = (
        record.source_sensitivity or Sensitivity.PERSON,
        record.target_sensitivity or Sensitivity.PERSON,
    )
    if Sensitivity.PERSON in ends:
        sensitivity = Sensitivity.PERSON
    elif Sensitivity.ORGANIZATION in ends:
        sensitivity = Sensitivity.ORGANIZATION
    else:
        sensitivity = Sensitivity.INFRASTRUCTURE
    return [
        GraphChange(
            kind=ChangeKind.RELATIONSHIP_ADDED.value,
            case_id=case_id,
            observed_at=observation.observed_at,
            entity_key=record.source_key,
            entity_type=record.source_type.value,
            sensitivity=sensitivity.value,
            rel_type=record.type.value,
            target_key=record.target_key,
            target_type=record.target_type.value,
            source=observation.source,
            job_id=job_id,
            actor_id=actor_id,
        )
    ]


def add(db: AsyncSession, rows: Sequence[GraphChange]) -> None:
    """Stage rows in the caller's transaction (they commit with it)."""
    db.add_all(rows)


async def forget_entity(db: AsyncSession, case_id: uuid.UUID, key: str) -> None:
    """Delete an entity's history and its relationships' (the entity is gone)."""
    await db.execute(
        delete(GraphChange).where(
            GraphChange.case_id == case_id,
            or_(GraphChange.entity_key == key, GraphChange.target_key == key),
        )
    )


# --- reading ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cursor:
    """Where the next page starts: after this (observed_at, id), going back in time."""

    observed_at: datetime
    id: int

    def encode(self) -> str:
        raw = json.dumps([self.observed_at.isoformat(), self.id]).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, text: str) -> "Cursor":
        """Raises ValueError for anything this did not encode."""
        try:
            raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
            when, row = json.loads(raw)
            observed_at = datetime.fromisoformat(when)
        except (binascii.Error, ValueError, TypeError) as error:
            raise ValueError("Not a valid cursor.") from error
        if observed_at.tzinfo is None or not isinstance(row, int) or isinstance(row, bool):
            raise ValueError("Not a valid cursor.")
        return cls(observed_at=observed_at, id=row)


@dataclass(frozen=True)
class ChangePage:
    items: list[GraphChange]
    next_cursor: Cursor | None
    # How many of each kind the whole window holds (not just this page).
    counts: dict[ChangeKind, int]


def _window(
    case_id: uuid.UUID,
    since: datetime | None,
    until: datetime | None,
    kinds: Sequence[ChangeKind] | None,
    entity_key: str | None,
) -> list[Any]:
    conditions: list[Any] = [GraphChange.case_id == case_id]
    if since is not None:
        conditions.append(GraphChange.observed_at >= since)
    if until is not None:
        conditions.append(GraphChange.observed_at < until)
    if kinds:
        conditions.append(GraphChange.kind.in_([kind.value for kind in kinds]))
    if entity_key is not None:
        conditions.append(
            or_(GraphChange.entity_key == entity_key, GraphChange.target_key == entity_key)
        )
    return conditions


async def list_changes(
    db: AsyncSession,
    case_id: uuid.UUID,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    kinds: Sequence[ChangeKind] | None = None,
    entity_key: str | None = None,
    limit: int = DEFAULT_PAGE,
    cursor: Cursor | None = None,
) -> ChangePage:
    """Changes observed in ``[since, until)``, newest first, a page at a time."""
    limit = max(1, min(limit, MAX_PAGE))
    conditions = _window(case_id, since, until, kinds, entity_key)
    page_conditions = list(conditions)
    if cursor is not None:
        page_conditions.append(
            or_(
                GraphChange.observed_at < cursor.observed_at,
                and_(GraphChange.observed_at == cursor.observed_at, GraphChange.id < cursor.id),
            )
        )
    rows = list(
        (
            await db.execute(
                select(GraphChange)
                .where(*page_conditions)
                .order_by(GraphChange.observed_at.desc(), GraphChange.id.desc())
                .limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    items = rows[:limit]
    last = items[-1] if more and items else None
    counted = await db.execute(
        select(GraphChange.kind, func.count()).where(*conditions).group_by(GraphChange.kind)
    )
    counts = dict.fromkeys(ChangeKind, 0)
    for kind, count in counted.all():
        counts[ChangeKind(kind)] = count
    return ChangePage(
        items=items,
        next_cursor=Cursor(last.observed_at, last.id) if last is not None else None,
        counts=counts,
    )


__all__ = [
    "DEFAULT_PAGE",
    "MAX_PAGE",
    "ChangePage",
    "Cursor",
    "add",
    "entity_changes",
    "forget_entity",
    "list_changes",
    "relationship_changes",
]
