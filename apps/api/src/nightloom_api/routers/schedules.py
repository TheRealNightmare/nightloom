"""Scheduled monitoring: ``/cases/{id}/scan-schedules``.

Owners of an open case set a scan profile to run again daily or weekly on
1 to 25 of the case's entities; any member sees the schedules, their next run
and what the last run changed. See :mod:`nightloom_api.scans.schedules`.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from neo4j.exceptions import DriverError, Neo4jError
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.auth import clock
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.graph.repository import GraphRepository
from nightloom_api.infra.db import get_session
from nightloom_api.infra.graph import get_graph_repository
from nightloom_api.routers.graph import GRAPH_UNAVAILABLE, canonical_key, ensure_open
from nightloom_api.scans import profiles, schedules
from nightloom_api.scans.models import ScanSchedule
from nightloom_api.scans.schemas import (
    ScheduleCreate,
    ScheduleList,
    ScheduleOut,
    ScheduleUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}/scan-schedules", tags=["scan profiles"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Graph = Annotated[GraphRepository, Depends(get_graph_repository)]
Readable = Annotated[CaseAccess, Depends(case_access(Capability.READ))]
OwnerLocked = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE, lock=True))]
Owner = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE))]

NOT_FOUND = "No such scheduled run in this case."
UNKNOWN_PROFILE = "No such scan profile."


async def _out(db: AsyncSession, row: ScanSchedule) -> ScheduleOut:
    last = await schedules.last_runs(db, [row])
    return ScheduleOut.build(row, last.get(row.id))


@router.get("", response_model=ScheduleList)
async def list_schedules(access: Readable, db: DbSession) -> ScheduleList:
    """The case's scheduled runs (any member), oldest first, with what each last run changed."""
    rows = await schedules.list_schedules(db, access.case.id)
    last = await schedules.last_runs(db, rows)
    return ScheduleList(items=[ScheduleOut.build(row, last.get(row.id)) for row in rows])


@router.post(
    "",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_409_CONFLICT: {"description": "Too many, or the case is not open"}},
)
async def create_schedule(
    body: ScheduleCreate, access: OwnerLocked, db: DbSession, graph: Graph
) -> ScheduleOut:
    """Run a profile on these entities daily or weekly (owners, open case; at most 10).

    The first run starts within a minute. Each run is requested by you: your
    limits apply, it skips the result cache, and it stops starting if you no
    longer own the case.
    """
    await ensure_open(db, access)
    profile = await profiles.get_profile(db, body.profile_id)
    if profile is None:
        await db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_PROFILE)
    keys = list(dict.fromkeys(body.entity_keys))
    for key in keys:
        canonical_key(key, "entity_keys")
        try:
            detail = await graph.get_entity(access.case.id, key)
        except (Neo4jError, DriverError) as error:
            await db.rollback()
            logger.error("Graph read failed: %s", type(error).__name__)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, GRAPH_UNAVAILABLE) from error
        if detail is None:
            await db.rollback()
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "entity_keys must name entities in this case.",
            )
    try:
        row = await schedules.create_schedule(
            db,
            case_id=access.case.id,
            profile=profile,
            entity_keys=keys,
            every=body.every,
            user_id=access.user.id,
            actor=access.actor,
            now=clock.utcnow(),
        )
        await db.commit()
    except schedules.ScheduleError as error:
        await db.rollback()
        raise HTTPException(error.status_code, str(error)) from error
    return await _out(db, row)


@router.patch("/{schedule_id}", response_model=ScheduleOut)
async def update_schedule(
    schedule_id: uuid.UUID, body: ScheduleUpdate, access: OwnerLocked, db: DbSession
) -> ScheduleOut:
    """Pause or resume (owners; resuming needs an open case)."""
    if body.enabled:
        await ensure_open(db, access)
    row = await schedules.get_schedule(db, access.case.id, schedule_id, lock=True)
    if row is None:
        await db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    await schedules.set_enabled(
        db, row, enabled=body.enabled, actor=access.actor, now=clock.utcnow()
    )
    await db.commit()
    return await _out(db, row)


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_schedule(schedule_id: uuid.UUID, access: Owner, db: DbSession) -> None:
    """Stop scheduling (owners; also in a closed case). Runs it started stay."""
    row = await schedules.get_schedule(db, access.case.id, schedule_id, lock=True)
    if row is None:
        await db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    await schedules.delete_schedule(db, row, actor=access.actor)
    await db.commit()
