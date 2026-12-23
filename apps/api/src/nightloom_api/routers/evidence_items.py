"""A case's evidence and its chain of custody: ``/cases/{id}/evidence-items`` and
``/cases/{id}/custody``.

Members list evidence, open it, see its custody and check it (re-hash a file,
or the whole custody chain). Editors and owners upload files (the request
body is the file; its name and an optional entity in the query) and attach
or describe them; owners remove them. Every one of these is a custody event
(:mod:`nightloom_api.custody.service`); uploads and removals are also in the
audit log.
"""

import logging
import uuid
from datetime import datetime
from typing import Annotated, Any

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api import evidence
from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.auth.models import User
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.custody import files
from nightloom_api.custody import service as custody
from nightloom_api.custody.models import CustodyEvent, EvidenceItem
from nightloom_api.infra.db import get_session
from nightloom_api.infra.storage import Storage, get_storage
from nightloom_api.routers.graph import canonical_key, ensure_open

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}", tags=["evidence"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
ObjectStorage = Annotated[Storage, Depends(get_storage)]
Member = Annotated[CaseAccess, Depends(case_access(Capability.READ))]
Editor = Annotated[CaseAccess, Depends(case_access(Capability.EDIT, lock=True))]
Owner = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE, lock=True))]

STORAGE_UNAVAILABLE = "The evidence store is unavailable. Try again later."
TOO_LARGE = f"Files are kept up to {files.MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
MAX_EVENTS = 200


class EvidenceOut(BaseModel):
    id: uuid.UUID
    kind: str
    sha256: str
    filename: str | None
    content_type: str
    size: int | None
    description: str | None
    entity_key: str | None
    added_by: uuid.UUID | None
    added_by_name: str | None
    added_at: datetime
    removed_at: datetime | None
    # Opened in the browser (images) rather than downloaded.
    inline: bool


class EvidenceList(BaseModel):
    items: list[EvidenceOut]


class CustodyEventOut(BaseModel):
    id: int
    evidence_id: uuid.UUID
    # What the file is: its name, or "Screenshot of <entity>".
    evidence_label: str
    occurred_at: datetime
    action: str
    actor_user_id: uuid.UUID | None
    # A member's name now, else the label recorded (an email address, or system:…).
    actor_name: str
    sha256: str
    details: dict[str, Any]
    hash: str


class EvidenceDetail(EvidenceOut):
    events: list[CustodyEventOut]


class CustodyList(BaseModel):
    """Newest first; pass the last ``id`` as ``before`` for older ones."""

    items: list[CustodyEventOut]


class ChainOut(BaseModel):
    ok: bool
    events: int
    first_broken_id: int | None


class EvidenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_key: str | None = Field(default=None, max_length=2200)
    description: str | None = Field(default=None, max_length=custody.MAX_DESCRIPTION_CHARS)


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class VerifyOut(BaseModel):
    matches: bool


async def _names(db: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))
    return {user_id: name for user_id, name in rows}


def _item_out(item: EvidenceItem, names: dict[uuid.UUID, str]) -> EvidenceOut:
    extension = item.name.rsplit(".", 1)[-1]
    return EvidenceOut(
        id=item.id,
        kind=item.kind,
        sha256=item.sha256,
        filename=item.filename,
        content_type=item.content_type,
        size=item.size,
        description=item.description,
        entity_key=item.entity_key,
        added_by=item.added_by,
        added_by_name=names.get(item.added_by) if item.added_by else None,
        added_at=item.added_at,
        removed_at=item.removed_at,
        inline=extension in files.INLINE or item.kind == "screenshot",
    )


def label(item: EvidenceItem) -> str:
    """How a file is named in the log: its name, or what a screenshot shows."""
    if item.filename:
        return item.filename
    if item.kind == "screenshot" and item.entity_key:
        return f"Screenshot of {item.entity_key.split(':', 1)[-1]}"
    return f"{item.sha256[:12]}…"


def _event_out(
    event: CustodyEvent, names: dict[uuid.UUID, str], labels: dict[uuid.UUID, str]
) -> CustodyEventOut:
    name = names.get(event.actor_user_id) if event.actor_user_id else None
    return CustodyEventOut(
        id=event.id,
        evidence_id=event.evidence_id,
        evidence_label=labels.get(event.evidence_id, f"{event.sha256[:12]}…"),
        occurred_at=event.occurred_at,
        action=event.action,
        actor_user_id=event.actor_user_id,
        actor_name=name or event.actor_label,
        sha256=event.sha256,
        details=event.details,
        hash=event.hash,
    )


def _refuse(error: custody.EvidenceError) -> HTTPException:
    return HTTPException(error.status, str(error))


async def _detail(db: AsyncSession, item: EvidenceItem) -> EvidenceDetail:
    events = list(
        await db.scalars(
            select(CustodyEvent)
            .where(CustodyEvent.evidence_id == item.id)
            .order_by(CustodyEvent.id.desc())
            .limit(MAX_EVENTS)
        )
    )
    names = await _names(db, {item.added_by, *(e.actor_user_id for e in events)})
    labels = {item.id: label(item)}
    return EvidenceDetail(
        **_item_out(item, names).model_dump(),
        events=[_event_out(e, names, labels) for e in events],
    )


# --- evidence ------------------------------------------------------------------------------


@router.get("/evidence-items", response_model=EvidenceList)
async def list_evidence(
    access: Member,
    db: DbSession,
    entity: Annotated[str | None, Query(max_length=2200)] = None,
    include_removed: bool = False,
) -> EvidenceList:
    """The case's evidence, newest first; ``entity`` keeps what is attached to one entity."""
    query = select(EvidenceItem).where(EvidenceItem.case_id == access.case.id)
    if entity is not None:
        query = query.where(EvidenceItem.entity_key == entity)
    if not include_removed:
        query = query.where(EvidenceItem.removed_at.is_(None))
    rows = list(await db.scalars(query.order_by(EvidenceItem.added_at.desc(), EvidenceItem.id)))
    names = await _names(db, {row.added_by for row in rows})
    return EvidenceList(items=[_item_out(row, names) for row in rows])


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > files.MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > files.MAX_UPLOAD_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/evidence-items",
    response_model=EvidenceDetail,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"description": "The case keeps this file already"},
        status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Larger than 25 MB"},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"description": "Not a kept file type"},
    },
)
async def upload_evidence(
    request: Request,
    access: Editor,
    db: DbSession,
    storage: ObjectStorage,
    filename: Annotated[str, Query(min_length=1, max_length=500)],
    entity_key: Annotated[str | None, Query(max_length=2200)] = None,
    description: Annotated[str | None, Query(max_length=custody.MAX_DESCRIPTION_CHARS)] = None,
) -> EvidenceDetail:
    """Keep a file as evidence: the request body is the file (at most 25 MB).

    The file is checked against its name's type (never opened or run), stored
    by its SHA-256 and recorded in the custody log. The same file kept
    already answers 409 with that item's ID.
    """
    await ensure_open(db, access)
    if entity_key is not None:
        canonical_key(entity_key, "entity_key")
    data = await _read_body(request)
    try:
        item = await custody.upload(
            db,
            storage,
            case_id=access.case.id,
            actor=access.actor,
            filename=filename,
            data=data,
            entity_key=entity_key,
            description=description,
        )
    except custody.EvidenceError as error:
        # The item's ID, read before the rollback expires it.
        existing = str(error.item.id) if error.item is not None else None
        await db.rollback()
        if existing is not None:
            raise HTTPException(error.status, {"message": str(error), "id": existing}) from None
        raise _refuse(error) from None
    except (BotoCoreError, ClientError) as error:
        await db.rollback()
        logger.error("Evidence upload failed: %s", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_UNAVAILABLE) from error
    await audit.record(
        db,
        action=AuditAction.EVIDENCE_UPLOAD,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=TargetType.EVIDENCE,
        target_id=item.id,
        case_id=access.case.id,
        details={"sha256": item.sha256, "size": item.size, "content_type": item.content_type},
    )
    await db.commit()
    return await _detail(db, item)


@router.get("/evidence-items/{item_id}", response_model=EvidenceDetail)
async def get_evidence_item(item_id: uuid.UUID, access: Member, db: DbSession) -> EvidenceDetail:
    """One item, with its custody events (newest first, at most 200)."""
    try:
        item = await custody.get_item(db, access.case.id, item_id)
    except custody.EvidenceError as error:
        raise _refuse(error) from None
    return await _detail(db, item)


@router.get(
    "/evidence-items/{item_id}/file",
    response_class=Response,
    responses={status.HTTP_404_NOT_FOUND: {"description": "No such file"}},
)
async def get_evidence_file(
    item_id: uuid.UUID, access: Member, db: DbSession, storage: ObjectStorage
) -> Response:
    """The file itself; images open in the browser, everything else downloads. Recorded."""
    try:
        item = await custody.get_item(db, access.case.id, item_id)
    except custody.EvidenceError as error:
        raise _refuse(error) from None
    if item.removed_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This evidence was removed.")
    try:
        found = await evidence.read(storage, item.case_id, item.name)
    except (BotoCoreError, ClientError) as error:
        logger.error("Evidence read failed: %s", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_UNAVAILABLE) from error
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The file is missing from the store.")
    await custody.record_access(db, item, access.actor)
    await db.commit()
    inline = item.name.rsplit(".", 1)[-1] in files.INLINE
    download = (item.filename or item.name).replace('"', "'")
    return Response(
        content=found.data,
        media_type=item.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": (
                f'{"inline" if inline else "attachment"}; filename="{download}"'
            ),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.patch("/evidence-items/{item_id}", response_model=EvidenceDetail)
async def change_evidence(
    item_id: uuid.UUID, body: EvidenceChange, access: Editor, db: DbSession
) -> EvidenceDetail:
    """Attach the item to an entity (``entity_key``; null detaches) or describe it."""
    await ensure_open(db, access)
    changes = body.model_dump(include=body.model_fields_set)
    if changes.get("entity_key") is not None:
        canonical_key(changes["entity_key"], "entity_key")
    try:
        item = await custody.get_item(db, access.case.id, item_id)
        await custody.change(db, item, access.actor, changes=changes)
    except custody.EvidenceError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()
    return await _detail(db, item)


@router.post("/evidence-items/{item_id}/verify", response_model=VerifyOut)
async def verify_evidence(
    item_id: uuid.UUID, access: Member, db: DbSession, storage: ObjectStorage
) -> VerifyOut:
    """Read the file again and compare its SHA-256 with the recorded one (any member)."""
    try:
        item = await custody.get_item(db, access.case.id, item_id)
        matches = await custody.verify_file(db, storage, item, access.actor)
    except custody.EvidenceError as error:
        await db.rollback()
        raise _refuse(error) from None
    except (BotoCoreError, ClientError) as error:
        await db.rollback()
        logger.error("Evidence read failed: %s", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_UNAVAILABLE) from error
    await db.commit()
    return VerifyOut(matches=matches)


@router.post("/evidence-items/{item_id}/remove", response_model=EvidenceDetail)
async def remove_evidence(
    item_id: uuid.UUID, body: Removal, access: Owner, db: DbSession, storage: ObjectStorage
) -> EvidenceDetail:
    """Delete the file (owners), with a reason; the item and its custody log stay."""
    try:
        item = await custody.get_item(db, access.case.id, item_id)
        await custody.remove(db, storage, item, access.actor, body.reason)
    except custody.EvidenceError as error:
        await db.rollback()
        raise _refuse(error) from None
    except (BotoCoreError, ClientError) as error:
        await db.rollback()
        logger.error("Evidence delete failed: %s", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_UNAVAILABLE) from error
    await audit.record(
        db,
        action=AuditAction.EVIDENCE_REMOVE,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=TargetType.EVIDENCE,
        target_id=item.id,
        case_id=access.case.id,
        details={"sha256": item.sha256},
    )
    await db.commit()
    return await _detail(db, item)


# --- the custody log -----------------------------------------------------------------------


@router.get("/custody", response_model=CustodyList)
async def list_custody(
    access: Member,
    db: DbSession,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_EVENTS)] = 50,
) -> CustodyList:
    """The case's custody log, newest first."""
    query = select(CustodyEvent).where(CustodyEvent.case_id == access.case.id)
    if before is not None:
        query = query.where(CustodyEvent.id < before)
    events = list(await db.scalars(query.order_by(CustodyEvent.id.desc()).limit(limit)))
    names = await _names(db, {e.actor_user_id for e in events})
    ids = {e.evidence_id for e in events}
    items: list[EvidenceItem] = (
        list(await db.scalars(select(EvidenceItem).where(EvidenceItem.id.in_(ids)))) if ids else []
    )
    labels = {item.id: label(item) for item in items}
    return CustodyList(items=[_event_out(e, names, labels) for e in events])


@router.get("/custody/verify", response_model=ChainOut)
async def verify_custody(access: Member, db: DbSession) -> ChainOut:
    """Recompute the case's custody chain: ``ok`` unless an event was changed or removed."""
    check = await custody.verify_chain(db, access.case.id)
    return ChainOut(ok=check.ok, events=check.events, first_broken_id=check.first_broken_id)
