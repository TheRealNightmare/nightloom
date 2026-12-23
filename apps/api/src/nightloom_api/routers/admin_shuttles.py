"""Third-party Shuttles: what is installed, the community index, and admin approval.

Built-in Shuttles always run. A Shuttle from any other package is treated as
not installed until an admin enables it, with a reason; the approval is for
the package version installed then, so an upgrade turns it off again.
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.audit.service import Actor
from nightloom_api.auth.deps import AdminUser, client_ip
from nightloom_api.auth.models import User
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra.db import get_session
from nightloom_api.jobs.queue import JobQueue, get_job_queue
from nightloom_api.jobs.schemas import ShuttleOut
from nightloom_api.jobs.service import get_shuttle_registry
from nightloom_api.shuttle_registry import service
from nightloom_api.shuttle_registry.index import MAX_INDEX_BYTES, IndexFileError, parse_index
from nightloom_api.shuttle_registry.models import ShuttleApproval
from nightloom_api.shuttle_registry.schemas import (
    ApprovalOut,
    ApproveIn,
    IndexOut,
    InstalledOut,
    ListedOut,
    ShuttlesOut,
)
from nightloom_sdk.registry import ShuttleRegistry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/shuttles", tags=["shuttles"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Installed = Annotated[ShuttleRegistry, Depends(get_shuttle_registry)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]

NOT_INSTALLED = "No Shuttle of that name is installed."
BUILT_IN = "Built-in Shuttles always run; there is nothing to enable."
UPLOADED = "uploaded"


def _fetch_enabled(settings: Settings) -> bool:
    return settings.shuttle_index_url.strip().startswith("https://")


async def _emails(db: AsyncSession, approvals: dict[str, ShuttleApproval]) -> dict[object, str]:
    ids = {row.approved_by for row in approvals.values() if row.approved_by is not None}
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.email).where(User.id.in_(ids)))
    return {row.id: row.email for row in rows}


async def _overview(db: AsyncSession, registry: ShuttleRegistry, settings: Settings) -> ShuttlesOut:
    approvals = await service.approvals(db)
    emails = await _emails(db, approvals)
    installed = [
        InstalledOut(
            shuttle=ShuttleOut.build(row.shuttle.meta),
            package=row.package,
            package_version=row.version,
            built_in=row.built_in,
            usable=row.usable,
            approval=None
            if row.approval is None
            else ApprovalOut(
                version=row.approval.version,
                reason=row.approval.reason,
                approved_by=emails.get(row.approval.approved_by),
                approved_at=row.approval.approved_at,
            ),
        )
        for row in service.installed(registry, approvals)
    ]
    by_package = {
        service.normal_package(row.package): row.package_version
        for row in installed
        if row.package is not None and row.package_version is not None
    }
    index = await service.index_row(db)
    return ShuttlesOut(
        installed=installed,
        index=IndexOut(
            status=index.status if index else None,
            source=index.source if index else None,
            error=index.error if index else None,
            updated_at=index.updated_at if index else None,
            fetch_enabled=_fetch_enabled(settings),
            entries=[
                ListedOut.build(entry, by_package.get(service.normal_package(entry["package"])))
                for entry in service.entries_of(index)
            ],
        ),
    )


@router.get("", response_model=ShuttlesOut)
async def list_shuttles(
    _admin: AdminUser, db: DbSession, registry: Installed, settings: AppSettings
) -> ShuttlesOut:
    """Installed Shuttles (third-party first) and the community index as last read (admins)."""
    return await _overview(db, registry, settings)


def _third_party(registry: ShuttleRegistry, name: str) -> None:
    if registry.get(name) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_INSTALLED)
    if service.is_built_in(registry, name):
        raise HTTPException(status.HTTP_409_CONFLICT, BUILT_IN)


@router.post("/{name}/approve", response_model=ShuttlesOut)
async def approve_shuttle(
    name: str,
    body: ApproveIn,
    request: Request,
    admin: AdminUser,
    db: DbSession,
    registry: Installed,
    settings: AppSettings,
) -> ShuttlesOut:
    """Let an installed third-party Shuttle run, for its installed version (admins)."""
    _third_party(registry, name)
    row = await service.approve(db, registry, name, body.reason, admin.id)
    await audit.record(
        db,
        action=AuditAction.SHUTTLE_APPROVE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(admin, client_ip(request)),
        target_type=TargetType.SHUTTLE,
        target_id=name,
        details={"package": row.package, "version": row.version, "reason": row.reason},
    )
    await db.commit()
    return await _overview(db, registry, settings)


@router.delete("/{name}/approval", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_shuttle(
    name: str, request: Request, admin: AdminUser, db: DbSession, registry: Installed
) -> Response:
    """Stop a third-party Shuttle running (admins). Jobs already running finish."""
    row = await db.get(ShuttleApproval, name, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Shuttle is not enabled.")
    await db.delete(row)
    await audit.record(
        db,
        action=AuditAction.SHUTTLE_REVOKE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(admin, client_ip(request)),
        target_type=TargetType.SHUTTLE,
        target_id=name,
        details={"package": row.package, "version": row.version},
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/index/refresh", response_model=ShuttlesOut, status_code=status.HTTP_202_ACCEPTED)
async def refresh_index(
    request: Request,
    admin: AdminUser,
    db: DbSession,
    registry: Installed,
    settings: AppSettings,
    queue: Queue,
) -> ShuttlesOut:
    """Ask the worker to read the index again from NIGHTLOOM_SHUTTLE_INDEX_URL (admins)."""
    if not _fetch_enabled(settings):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Fetching is off (NIGHTLOOM_SHUTTLE_INDEX_URL is empty). Upload the file instead.",
        )
    source = settings.shuttle_index_url.strip()
    await service.store_index(db, status="fetching", source=source)
    await audit.record(
        db,
        action=AuditAction.SHUTTLE_INDEX_UPDATE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(admin, client_ip(request)),
        details={"source": source},
    )
    await db.commit()
    try:
        await queue.enqueue_shuttle_index()
    except Exception as error:
        logger.error("Could not queue a Shuttle index fetch: %s", type(error).__name__)
        await service.store_index(
            db,
            status="failed",
            source=source,
            error="queue_unavailable",
        )
        await db.commit()
    return await _overview(db, registry, settings)


@router.put("/index", response_model=ShuttlesOut)
async def upload_index(
    request: Request, admin: AdminUser, db: DbSession, registry: Installed, settings: AppSettings
) -> ShuttlesOut:
    """Replace the index with an uploaded copy of the file (admins; for air-gapped installs)."""
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_INDEX_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, "The index file is larger than 1 MB."
            )
    try:
        entries = parse_index(bytes(raw))
    except IndexFileError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    await service.store_index(db, status="ok", source=UPLOADED, entries=entries)
    await audit.record(
        db,
        action=AuditAction.SHUTTLE_INDEX_UPDATE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(admin, client_ip(request)),
        details={"source": UPLOADED, "entries": len(entries)},
    )
    await db.commit()
    return await _overview(db, registry, settings)
