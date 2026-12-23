"""Importing a STIX bundle: ``/cases/{id}/stix-imports``.

Editors and owners upload a bundle (the file as the raw body, at most 10 MB)
and get back what it holds, to review; nothing is added yet. Then they add
the entities they tick (and the relationships between them) with ``…/apply``.
Imports are private to the member who uploaded them. See
:mod:`nightloom_api.imports.service`.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.graph.repository import GraphRepository
from nightloom_api.imports import service, stix
from nightloom_api.imports.schemas import ImportApply, StixImportOut
from nightloom_api.infra.cache import get_cache
from nightloom_api.infra.db import get_session, get_sessionmaker
from nightloom_api.infra.graph import get_graph_repository
from nightloom_api.live import events as live
from nightloom_api.routers.graph import deny_person_entities, ensure_open, graph_errors

router = APIRouter(prefix="/cases/{case_id}/stix-imports", tags=["import"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Sessionmaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker)]
Graph = Annotated[GraphRepository, Depends(get_graph_repository)]
Editor = Annotated[CaseAccess, Depends(case_access(Capability.EDIT))]
EditorLocked = Annotated[CaseAccess, Depends(case_access(Capability.EDIT, lock=True))]
FileName = Annotated[str, Query(alias="filename", max_length=500)]

TOO_LARGE = f"A STIX bundle to import can be at most {stix.MAX_BUNDLE_BYTES // (1024 * 1024)} MB."
ALREADY = "This import has been added already. Upload the bundle again to add more."


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > stix.MAX_BUNDLE_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > stix.MAX_BUNDLE_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
        chunks.append(chunk)
    return b"".join(chunks)


def _refusal(error: service.StixImportError) -> HTTPException:
    return HTTPException(error.status, error.message)


@router.post(
    "",
    response_model=StixImportOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"description": "The case is closed"},
        status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Larger than 10 MB"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Not a STIX bundle"},
    },
)
async def upload_bundle(
    request: Request, access: Editor, db: DbSession, filename: FileName = "bundle.json"
) -> StixImportOut:
    """Read a STIX 2.x bundle and keep what it holds for review (nothing is added yet).

    Person-related entities are offered only in cases that allow them
    (``summary.person_skipped`` counts the others).
    """
    await ensure_open(db, access)
    data = await _read_body(request)
    try:
        row = await service.upload(db, access, data, filename)
    except stix.BundleError as error:
        await db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    await db.commit()
    await db.refresh(row)
    return StixImportOut.build(row)


@router.get("/{import_id}", response_model=StixImportOut)
async def get_import(import_id: uuid.UUID, access: Editor, db: DbSession) -> StixImportOut:
    """One of your imports in this case."""
    try:
        row = await service.get(db, access, import_id)
    except service.StixImportError as error:
        raise _refusal(error) from error
    return StixImportOut.build(row)


@router.post(
    "/{import_id}/apply",
    response_model=StixImportOut,
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Person-related, and the case no longer allows it"
        },
        status.HTTP_409_CONFLICT: {"description": "Added already, or the case is closed"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Keys the import does not hold"},
    },
)
async def apply_import(
    import_id: uuid.UUID,
    body: ImportApply,
    request: Request,
    access: EditorLocked,
    db: DbSession,
    make_session: Sessionmaker,
    graph: Graph,
    cache: Annotated[Redis, Depends(get_cache)],
) -> StixImportOut:
    """Add the chosen entities, and the relationships the bundle holds between them.

    Each is recorded with the source ``import:stix``, the bundle's rating
    (F6 when it gave none) and a note naming the file. An import is added once.
    """
    await ensure_open(db, access)
    try:
        row = await service.get(db, access, import_id)
        if row.applied_at is not None:
            raise service.StixImportError(status.HTTP_409_CONFLICT, ALREADY)
        items = service.chosen_items(row, body.keys)
    except service.StixImportError as error:
        await db.rollback()
        raise _refusal(error) from error
    if any(item.get("person") for item in items) and not access.case.allow_person_entities:
        await deny_person_entities(db, make_session, request, access)
    async with (
        graph_errors(
            db,
            make_session,
            action=AuditAction.CASE_IMPORT,
            access=access,
            target_type=TargetType.CASE,
        ),
        graph.write() as ops,
    ):
        applied = await service.apply(db, ops, access, row, items)
        await audit.record(
            db,
            action=AuditAction.CASE_IMPORT,
            outcome=AuditOutcome.SUCCESS,
            actor=access.actor,
            target_type=TargetType.CASE,
            target_id=access.case.id,
            case_id=access.case.id,
            details={
                "format": "stix",
                "sha256": row.sha256,
                "entities": applied.entities,
                "relationships": applied.relationships,
                "person_entities": applied.person,
                "skipped": applied.skipped,
            },
        )
        await db.commit()
    await live.case_changed(cache, access.case.id, live.Kind.GRAPH, by=access.user.id)
    await db.refresh(row)
    return StixImportOut.build(row)
