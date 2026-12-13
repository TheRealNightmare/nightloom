"""Downloading a case's evidence as a bundle: ``/cases/{id}/evidence-bundle``.

Owners only: a bundle takes every chosen file out of Nightloom at once. Like
the graph export it is a plain ``GET`` (a download link; the session cookie
authenticates it), counts against the same per-user export limit, and has a
``/check`` twin the web app asks first, since a link cannot show an error.

Files are all the case's kept files, or those named with ``item`` (at most
100), or all but those named with ``exclude``. The bundle's SHA-256 is
recorded in the custody log (an ``exported`` event per file) and in the
audit log (``evidence.export``) before it is sent.
"""

import logging
import uuid
from typing import Annotated, NoReturn

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.auth import clock
from nightloom_api.auth.models import User
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.custody import bundle
from nightloom_api.custody import service as custody
from nightloom_api.custody.models import EvidenceItem
from nightloom_api.export.ratelimit import ExportRateLimiter
from nightloom_api.infra.cache import get_cache
from nightloom_api.infra.db import get_session
from nightloom_api.infra.storage import Storage, get_storage
from nightloom_api.routers.export import EXPORTS_UNAVAILABLE, too_many_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}", tags=["evidence"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
ObjectStorage = Annotated[Storage, Depends(get_storage)]
Cache = Annotated[Redis, Depends(get_cache)]
Owner = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE))]
Chosen = Annotated[list[uuid.UUID] | None, Query(alias="item", max_length=bundle.MAX_CHOSEN)]
Excluded = Annotated[list[uuid.UUID] | None, Query(alias="exclude", max_length=bundle.MAX_CHOSEN)]

STORAGE_UNAVAILABLE = "The evidence store is unavailable. Try again later."
NOTHING = "This case keeps no files to hand over."
BOTH = "Name the files to include or the files to leave out, not both."
UNKNOWN = "Some of the chosen files are not kept in this case."
MB = 1024 * 1024

_ERRORS: dict[int | str, dict[str, object]] = {
    status.HTTP_403_FORBIDDEN: {"description": "Not a case owner"},
    status.HTTP_404_NOT_FOUND: {"description": "No such case, or you are not a member"},
    status.HTTP_409_CONFLICT: {"description": "No files to hand over"},
    status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Too many files, or too large"},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Unknown files chosen"},
    status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many exports; see Retry-After"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Storage or Valkey is unavailable"},
}


class BundleCheckOut(BaseModel):
    """What a bundle with these files would hold, and how many exports are left."""

    items: int
    bytes: int
    max_items: int
    max_bytes: int
    exports_remaining: int


def too_large_message(items: int, size: int) -> str:
    return (
        f"A bundle holds at most {bundle.MAX_BUNDLE_ITEMS} files and "
        f"{bundle.MAX_BUNDLE_BYTES // MB} MB; this one would hold {items} files and "
        f"about {max(1, size // MB)} MB. Choose fewer files."
    )


async def _items(
    db: AsyncSession, access: CaseAccess, chosen: list[uuid.UUID], excluded: list[uuid.UUID]
) -> list[EvidenceItem]:
    """The files to hand over, oldest first; refuses (409, 413, 422) what cannot be."""
    if chosen and excluded:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, BOTH)
    query = select(EvidenceItem).where(
        EvidenceItem.case_id == access.case.id, EvidenceItem.removed_at.is_(None)
    )
    if chosen:
        query = query.where(EvidenceItem.id.in_(chosen))
    if excluded:
        query = query.where(EvidenceItem.id.not_in(excluded))
    items = list(await db.scalars(query.order_by(EvidenceItem.added_at, EvidenceItem.id)))
    if chosen and len(items) != len(set(chosen)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN)
    if not items:
        raise HTTPException(status.HTTP_409_CONFLICT, NOTHING)
    size = sum(bundle.expected_size(item) for item in items)
    if len(items) > bundle.MAX_BUNDLE_ITEMS or size > bundle.MAX_BUNDLE_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, too_large_message(len(items), size))
    return items


def _limits_unavailable(error: Exception) -> NoReturn:
    logger.error("Export rate limit check failed: %s", type(error).__name__)
    raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, EXPORTS_UNAVAILABLE) from error


@router.get("/evidence-bundle/check", response_model=BundleCheckOut, responses=_ERRORS)
async def check_bundle(
    access: Owner, db: DbSession, cache: Cache, chosen: Chosen = None, excluded: Excluded = None
) -> BundleCheckOut:
    """Run a bundle's checks without building it or counting against the limit (owners)."""
    chosen, excluded = chosen or [], excluded or []
    items = await _items(db, access, chosen, excluded)
    count, size = len(items), sum(bundle.expected_size(item) for item in items)
    user_id = access.user.id
    await db.rollback()
    try:
        remaining, retry_after = await ExportRateLimiter(cache).remaining(user_id)
    except (RedisError, OSError) as error:
        _limits_unavailable(error)
    if remaining == 0 and retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            too_many_message(retry_after),
            headers={"Retry-After": str(retry_after)},
        )
    return BundleCheckOut(
        items=count,
        bytes=size,
        max_items=bundle.MAX_BUNDLE_ITEMS,
        max_bytes=bundle.MAX_BUNDLE_BYTES,
        exports_remaining=remaining,
    )


@router.get(
    "/evidence-bundle",
    response_class=StreamingResponse,
    responses={
        **_ERRORS,
        status.HTTP_200_OK: {
            "description": "The bundle, as a ZIP download",
            "content": {"application/zip": {}},
        },
    },
)
async def download_bundle(
    access: Owner,
    db: DbSession,
    storage: ObjectStorage,
    cache: Cache,
    chosen: Chosen = None,
    excluded: Excluded = None,
) -> StreamingResponse:
    """Download the case's evidence and its whole chain of custody as one ZIP (owners)."""
    chosen, excluded = chosen or [], excluded or []
    items = await _items(db, access, chosen, excluded)
    try:
        retry_after = await ExportRateLimiter(cache).hit(access.user.id)
    except (RedisError, OSError) as error:
        await db.rollback()
        _limits_unavailable(error)
    if retry_after is not None:
        await db.rollback()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            too_many_message(retry_after),
            headers={"Retry-After": str(retry_after)},
        )
    case = access.case
    adders = {item.added_by for item in items if item.added_by}
    names: dict[uuid.UUID, str] = (
        dict(
            (await db.execute(select(User.id, User.display_name).where(User.id.in_(adders))))
            .tuples()
            .all()
        )
        if adders
        else {}
    )
    try:
        built = await bundle.build(
            db,
            storage,
            case=bundle.CaseInfo(case.id, case.title, case.legal_basis.value),
            items=items,
            names=names,
            exported_by=access.user.display_name,
            now=clock.utcnow(),
        )
    except (BotoCoreError, ClientError) as error:
        await db.rollback()
        logger.error("Evidence bundle read failed: %s", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_UNAVAILABLE) from error
    try:
        await custody.record_export(db, items, built.checks, access.actor, built.sha256)
        await audit.record(
            db,
            action=AuditAction.EVIDENCE_EXPORT,
            outcome=AuditOutcome.SUCCESS,
            actor=access.actor,
            target_type=TargetType.CASE,
            target_id=case.id,
            case_id=case.id,
            details={
                "items": len(items),
                "included": len(built.included),
                "bytes": built.size,
                "bundle_sha256": built.sha256,
                "chosen": bool(chosen or excluded),
            },
        )
        await db.commit()
    except BaseException:
        built.close()
        raise
    return StreamingResponse(
        built.chunks(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{built.name}.zip"',
            "Content-Length": str(built.size),
            "X-Bundle-SHA256": built.sha256,
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )
