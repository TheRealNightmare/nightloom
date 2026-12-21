"""Uploading a STIX bundle, reviewing it, and adding the chosen entities.

:func:`upload` reads the bundle (see :mod:`nightloom_api.imports.stix`) and
keeps what it found, private to the member; nothing reaches the graph.
:func:`apply` adds the entities the member ticked, and the relationships
between them, in one graph transaction: each through the same normalization
and checks as one typed in by hand, recorded with the source ``import:stix``,
the rating the bundle carried (Nightloom's own exports keep theirs; anything
else is F6, "cannot be judged") and a note naming the file. Only what was
read from the upload can be added: the request names keys, never values.
"""

import asyncio
import hashlib
import uuid
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.auth import clock
from nightloom_api.cases.access import CaseAccess
from nightloom_api.changes import service as changes
from nightloom_api.custody.files import clean_filename
from nightloom_api.graph.repository import (
    EndpointNotFoundError,
    GraphOperations,
    PersonEntitiesDisabledError,
    RelationshipNotAllowedError,
)
from nightloom_api.imports import stix
from nightloom_api.imports.models import StixImport
from nightloom_core.entities import EntityType, Sensitivity, build_entity
from nightloom_core.normalize import NormalizationError
from nightloom_core.provenance import STIX_IMPORT_SOURCE, Observation
from nightloom_core.relationships import RelationType

# Uploads kept per member and case (the oldest go first).
KEEP = 10


class StixImportError(Exception):
    """A refusal with an HTTP status and a message safe to show."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


async def upload(db: AsyncSession, access: CaseAccess, data: bytes, filename: str) -> StixImport:
    """Read a bundle and keep what it holds for review (the caller commits)."""
    name = clean_filename(filename or "bundle.json")
    parsed = await asyncio.to_thread(
        stix.parse_bundle, data, name=name, allow_person=access.case.allow_person_entities
    )
    row = StixImport(
        case_id=access.case.id,
        user_id=access.user.id,
        name=name,
        sha256=hashlib.sha256(data).hexdigest(),
        entities=[e.as_json() for e in parsed.entities],
        relationships=[r.as_json() for r in parsed.relationships],
        summary={
            "skipped": dict(sorted(parsed.skipped.items())),
            "unreadable": parsed.unreadable,
            "person_skipped": parsed.person_skipped,
            "redacted": parsed.redacted,
            "truncated": parsed.truncated,
        },
    )
    db.add(row)
    await db.flush()
    older = list(
        await db.scalars(
            select(StixImport.id)
            .where(StixImport.case_id == access.case.id, StixImport.user_id == access.user.id)
            .order_by(StixImport.created_at.desc(), StixImport.id.desc())
            .offset(KEEP)
        )
    )
    if older:
        await db.execute(delete(StixImport).where(StixImport.id.in_(older)))
    return row


async def get(db: AsyncSession, access: CaseAccess, import_id: uuid.UUID) -> StixImport:
    """The member's own upload in this case (404 for anyone else's)."""
    row = await db.get(StixImport, import_id)
    if row is None or row.case_id != access.case.id or row.user_id != access.user.id:
        raise StixImportError(404, "No such import.")
    return row


@dataclass
class Applied:
    entities: int
    relationships: int
    person: int
    skipped: int


def _observation(item: dict[str, object], note: object) -> Observation:
    admiralty = str(item.get("admiralty") or "F6")
    confidence = item.get("confidence")
    return Observation(
        source=STIX_IMPORT_SOURCE,
        observed_at=clock.utcnow(),
        confidence=float(confidence) if isinstance(confidence, int | float) else 0.5,
        admiralty_reliability=admiralty[0],  # type: ignore[arg-type]
        admiralty_credibility=int(admiralty[1]),
        note=str(note) if note else None,
    )


def chosen_items(row: StixImport, keys: list[str]) -> list[dict[str, object]]:
    """The entities named by ``keys``, in the upload's order (422 for a key it does not hold)."""
    wanted = set(keys)
    items = [item for item in row.entities if item["key"] in wanted]
    if len(items) != len(wanted):
        raise StixImportError(422, "Some of the chosen entities are not in this import.")
    if not items:
        raise StixImportError(422, "Choose at least one entity to add.")
    return items


async def apply(
    db: AsyncSession,
    ops: GraphOperations,
    access: CaseAccess,
    row: StixImport,
    items: list[dict[str, object]],
) -> Applied:
    """Add ``items`` and the relationships between them (the caller audits and commits)."""
    case_id = access.case.id
    actor_id = access.actor.user_id
    added: set[str] = set()
    person = skipped = 0
    for item in items:
        try:
            properties = item.get("properties") or None
            entity = build_entity(
                EntityType(str(item["type"])),
                str(item["value"]),
                properties if isinstance(properties, dict) else None,
            )
        except (NormalizationError, ValidationError, ValueError):
            skipped += 1
            continue
        observation = _observation(item, item.get("note"))
        record = await ops.upsert_entity(case_id, entity, observation)
        changes.add(db, changes.entity_changes(case_id, record, observation, actor_id=actor_id))
        added.add(entity.key)
        person += entity.sensitivity == Sensitivity.PERSON
    relationships = 0
    for link in row.relationships:
        if link["source_key"] not in added or link["target_key"] not in added:
            continue
        observation = _observation(link, link.get("note"))
        try:
            linked = await ops.upsert_relationship(
                case_id,
                RelationType(link["type"]),
                link["source_key"],
                link["target_key"],
                observation,
                allow_person_entities=access.case.allow_person_entities,
            )
        except (EndpointNotFoundError, RelationshipNotAllowedError, PersonEntitiesDisabledError):
            skipped += 1
            continue
        changes.add(
            db, changes.relationship_changes(case_id, linked, observation, actor_id=actor_id)
        )
        relationships += 1
    row.applied_at = clock.utcnow()
    row.entities_added = len(added)
    row.relationships_added = relationships
    return Applied(len(added), relationships, person, skipped)


__all__ = ["KEEP", "Applied", "StixImportError", "apply", "chosen_items", "get", "upload"]
