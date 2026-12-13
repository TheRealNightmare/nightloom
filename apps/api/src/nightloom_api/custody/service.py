"""Keeping evidence and recording its chain of custody.

Every change to a case's evidence appends a :class:`CustodyEvent` to the
case's custody log, in the caller's transaction. Each event's ``hash`` is the
SHA-256 of a canonical JSON document of its other columns, ``prev_hash``
included, and ``prev_hash`` is the case's previous event's hash
(:data:`GENESIS_HASH` for its first), as for the audit log
(:mod:`nightloom_api.audit.chain`). Appends to a case's log are serialized
with a transaction-level advisory lock on the case. :func:`verify_chain`
recomputes the chain; :func:`verify_file` re-reads a file and compares its
SHA-256 with the one recorded when it was kept.

Actions: ``captured`` (a Shuttle kept a screenshot), ``uploaded``,
``accessed`` (opened or downloaded; at most one per member and file every 10
minutes), ``attached`` / ``detached`` (to an entity), ``described``,
``verified`` (with whether the file still matches), ``removed`` and
``exported`` (handed over in an evidence bundle, with the bundle's SHA-256).
"""

import datetime as dt
import hashlib
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api import evidence
from nightloom_api.audit.chain import GENESIS_HASH, canonical_json, format_timestamp
from nightloom_api.audit.service import Actor
from nightloom_api.auth import clock
from nightloom_api.custody import files
from nightloom_api.custody.models import CustodyEvent, EvidenceItem
from nightloom_api.infra.storage import Storage

logger = logging.getLogger(__name__)

ACTIONS = (
    "captured",
    "uploaded",
    "accessed",
    "attached",
    "detached",
    "described",
    "verified",
    "removed",
    "exported",
)
# One "accessed" event per member and file in this window: a page that shows a
# screenshot again (or the browser fetching it twice) is not a new access.
ACCESS_WINDOW = dt.timedelta(minutes=10)
MAX_DESCRIPTION_CHARS = 1000

_NEXT_ID = text("SELECT nextval(pg_get_serial_sequence('custody_events', 'id')) AS id")
_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")


class EvidenceError(Exception):
    """A request the API refuses, with its HTTP status and a message to show."""

    def __init__(self, status: int, message: str, *, item: EvidenceItem | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.item = item


# --- the chain ---------------------------------------------------------------------------


def chain_payload(
    *,
    id: int,
    case_id: uuid.UUID,
    evidence_id: uuid.UUID,
    occurred_at: dt.datetime,
    action: str,
    actor_user_id: uuid.UUID | None,
    actor_label: str,
    sha256: str,
    details: Mapping[str, Any],
    prev_hash: str,
) -> dict[str, Any]:
    return {
        "id": id,
        "case_id": str(case_id),
        "evidence_id": str(evidence_id),
        "occurred_at": format_timestamp(occurred_at),
        "action": action,
        "actor_user_id": None if actor_user_id is None else str(actor_user_id),
        "actor_label": actor_label,
        "sha256": sha256,
        "details": dict(details),
        "prev_hash": prev_hash,
    }


def compute_hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload)).hexdigest()


async def append(
    db: AsyncSession,
    item: EvidenceItem,
    action: str,
    actor: Actor,
    details: Mapping[str, Any] | None = None,
) -> CustodyEvent:
    """Append one event to the item's case's custody log (the caller commits)."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown custody action: {action}")
    await db.execute(_LOCK, {"key": f"custody:{item.case_id}"})
    previous = await db.scalar(
        select(CustodyEvent.hash)
        .where(CustodyEvent.case_id == item.case_id)
        .order_by(CustodyEvent.id.desc())
        .limit(1)
    )
    event_id = int((await db.execute(_NEXT_ID)).scalar_one())
    values: dict[str, Any] = {
        "id": event_id,
        "case_id": item.case_id,
        "evidence_id": item.id,
        "occurred_at": clock.utcnow(),
        "action": action,
        "actor_user_id": actor.user_id,
        "actor_label": actor.label or "unknown",
        "sha256": item.sha256,
        "details": dict(details or {}),
        "prev_hash": previous or GENESIS_HASH,
    }
    values["hash"] = compute_hash(chain_payload(**values))
    await db.execute(insert(CustodyEvent).values(**values))
    return CustodyEvent(**values)


@dataclass(frozen=True, slots=True)
class ChainCheck:
    ok: bool
    events: int
    # The first event whose hash or link does not match, if any.
    first_broken_id: int | None = None


async def verify_chain(db: AsyncSession, case_id: uuid.UUID) -> ChainCheck:
    """Recompute the case's custody chain from its first event."""
    rows = await db.stream_scalars(
        select(CustodyEvent).where(CustodyEvent.case_id == case_id).order_by(CustodyEvent.id)
    )
    expected_prev = GENESIS_HASH
    count = 0
    async for row in rows:
        count += 1
        payload = chain_payload(
            id=row.id,
            case_id=row.case_id,
            evidence_id=row.evidence_id,
            occurred_at=row.occurred_at,
            action=row.action,
            actor_user_id=row.actor_user_id,
            actor_label=row.actor_label,
            sha256=row.sha256,
            details=row.details,
            prev_hash=row.prev_hash,
        )
        if row.prev_hash != expected_prev or compute_hash(payload) != row.hash:
            return ChainCheck(False, count, row.id)
        expected_prev = row.hash
    return ChainCheck(True, count)


# --- keeping and changing evidence -------------------------------------------------------


async def live_item(db: AsyncSession, case_id: uuid.UUID, sha256: str) -> EvidenceItem | None:
    return await db.scalar(
        select(EvidenceItem).where(
            EvidenceItem.case_id == case_id,
            EvidenceItem.sha256 == sha256,
            EvidenceItem.removed_at.is_(None),
        )
    )


async def get_item(db: AsyncSession, case_id: uuid.UUID, item_id: uuid.UUID) -> EvidenceItem:
    item = await db.get(EvidenceItem, item_id)
    if item is None or item.case_id != case_id:
        raise EvidenceError(404, "No such evidence in this case.")
    return item


def clean_description(description: str | None) -> str | None:
    if description is None:
        return None
    flat = description.strip()
    return flat[:MAX_DESCRIPTION_CHARS] or None


async def upload(
    db: AsyncSession,
    storage: Storage,
    *,
    case_id: uuid.UUID,
    actor: Actor,
    filename: str,
    data: bytes,
    entity_key: str | None,
    description: str | None,
) -> EvidenceItem:
    """Keep an uploaded file. The same file kept already is refused (409, with that item)."""
    name = files.clean_filename(filename)
    try:
        kind = files.file_type(name, data)
    except files.UnsupportedFileError as error:
        raise EvidenceError(415, str(error)) from None
    sha256 = hashlib.sha256(data).hexdigest()
    existing = await live_item(db, case_id, sha256)
    if existing is not None:
        raise EvidenceError(409, "This case keeps this file already.", item=existing)
    stored = f"{sha256}.{kind.extension}"
    await evidence.save_file(storage, case_id, stored, data, kind.content_type)
    item = EvidenceItem(
        id=uuid.uuid4(),
        case_id=case_id,
        kind="upload",
        sha256=sha256,
        name=stored,
        filename=name,
        content_type=kind.content_type,
        size=len(data),
        description=clean_description(description),
        entity_key=entity_key,
        added_by=actor.user_id,
        added_at=clock.utcnow(),
    )
    db.add(item)
    await db.flush()
    await append(
        db,
        item,
        "uploaded",
        actor,
        {
            "filename": name,
            "size": len(data),
            "content_type": kind.content_type,
            **({"entity_key": entity_key} if entity_key else {}),
        },
    )
    return item


async def register_capture(
    db: AsyncSession,
    *,
    case_id: uuid.UUID,
    name: str,
    entity_key: str,
    job_id: uuid.UUID | None,
    shuttle: str,
) -> EvidenceItem | None:
    """Record a screenshot a Shuttle kept (in the runner's transaction); once per file."""
    if not evidence.is_evidence_name(name):
        return None
    sha256 = name.split(".", 1)[0]
    if await live_item(db, case_id, sha256) is not None:
        return None
    item = EvidenceItem(
        id=uuid.uuid4(),
        case_id=case_id,
        kind="screenshot",
        sha256=sha256,
        name=name,
        content_type=evidence.content_type_of(name),
        entity_key=entity_key,
        job_id=job_id,
        added_at=clock.utcnow(),
    )
    db.add(item)
    await db.flush()
    await append(
        db,
        item,
        "captured",
        Actor.system(f"shuttle:{shuttle}"),
        {"entity_key": entity_key, **({"job_id": str(job_id)} if job_id else {})},
    )
    return item


async def record_access(db: AsyncSession, item: EvidenceItem, actor: Actor) -> bool:
    """Record that a member opened or downloaded the file (once per window)."""
    since = clock.utcnow() - ACCESS_WINDOW
    recent = await db.scalar(
        select(CustodyEvent.id)
        .where(
            CustodyEvent.evidence_id == item.id,
            CustodyEvent.action == "accessed",
            CustodyEvent.actor_user_id == actor.user_id,
            CustodyEvent.occurred_at >= since,
        )
        .limit(1)
    )
    if recent is not None:
        return False
    await append(db, item, "accessed", actor)
    return True


async def change(
    db: AsyncSession,
    item: EvidenceItem,
    actor: Actor,
    *,
    changes: Mapping[str, str | None],
) -> None:
    """Attach or detach the item (``entity_key``) or change its ``description``.

    Only the keys present in ``changes`` change.
    """
    if item.removed_at is not None:
        raise EvidenceError(409, "This evidence was removed.")
    if "entity_key" in changes and changes["entity_key"] != item.entity_key:
        entity_key = changes["entity_key"]
        if entity_key is None:
            await append(db, item, "detached", actor, {"entity_key": item.entity_key})
        else:
            await append(db, item, "attached", actor, {"entity_key": entity_key})
        item.entity_key = entity_key
    if "description" in changes:
        cleaned = clean_description(changes["description"])
        if cleaned != item.description:
            item.description = cleaned
            await append(db, item, "described", actor, {"description": cleaned or ""})


async def verify_file(db: AsyncSession, storage: Storage, item: EvidenceItem, actor: Actor) -> bool:
    """Read the file again and compare its SHA-256 with the recorded one; records the result."""
    if item.removed_at is not None:
        raise EvidenceError(409, "This evidence was removed.")
    found = await evidence.read(storage, item.case_id, item.name)
    problem: str | None
    if found is None:
        matches, problem = False, "missing"
    else:
        matches = hashlib.sha256(found.data).hexdigest() == item.sha256
        problem = None if matches else "different"
    await append(
        db,
        item,
        "verified",
        actor,
        {"matches": matches, **({"problem": problem} if problem else {})},
    )
    return matches


async def remove(
    db: AsyncSession, storage: Storage, item: EvidenceItem, actor: Actor, reason: str
) -> None:
    """Delete the file and mark the item removed; the custody log keeps what it was."""
    if item.removed_at is not None:
        raise EvidenceError(409, "This evidence was removed already.")
    await evidence.delete_file(storage, item.case_id, item.name)
    item.removed_at = clock.utcnow()
    item.removed_by = actor.user_id
    await append(db, item, "removed", actor, {"reason": reason.strip()[:500]})


async def record_export(
    db: AsyncSession,
    items: Sequence[EvidenceItem],
    checks: Mapping[uuid.UUID, str],
    actor: Actor,
    bundle_sha256: str,
) -> None:
    """An ``exported`` event for each item of a bundle, with what was found (the caller commits)."""
    for item in items:
        check = checks[item.id]
        details: dict[str, Any] = {"bundle_sha256": bundle_sha256, "included": check == "matches"}
        if check != "matches":
            details["problem"] = check
        await append(db, item, "exported", actor, details)


__all__ = [
    "ACCESS_WINDOW",
    "ACTIONS",
    "ChainCheck",
    "EvidenceError",
    "append",
    "chain_payload",
    "change",
    "compute_hash",
    "get_item",
    "live_item",
    "record_access",
    "record_export",
    "register_capture",
    "remove",
    "upload",
    "verify_chain",
    "verify_file",
]
