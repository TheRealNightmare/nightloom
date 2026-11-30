"""A case's change log: ``GET /cases/{id}/changes`` (any member).

What each observation added to the graph (entities, relationships) or
changed in it (property values), newest first, for a window of observation
times. See :mod:`nightloom_api.changes.service`.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.changes import service
from nightloom_api.changes.models import ChangeKind
from nightloom_api.changes.schemas import ChangeCounts, ChangeList, ChangeOut
from nightloom_api.infra.db import get_session
from nightloom_api.routers.graph import canonical_key

router = APIRouter(prefix="/cases/{case_id}/changes", tags=["changes"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Readable = Annotated[CaseAccess, Depends(case_access(Capability.READ))]


def _aware(value: datetime | None, name: str) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{name} needs a time zone (for example Z)."
        )
    return value


@router.get("", response_model=ChangeList)
async def list_changes(
    access: Readable,
    db: DbSession,
    since: Annotated[
        datetime | None, Query(description="Observed at or after (ISO 8601 with a time zone)")
    ] = None,
    until: Annotated[datetime | None, Query(description="Observed before")] = None,
    kind: Annotated[list[ChangeKind] | None, Query(description="Only these kinds")] = None,
    entity: Annotated[
        str | None, Query(description="Only changes to this entity or its relationships (a key)")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE)] = service.DEFAULT_PAGE,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ChangeList:
    """Changes observed in ``[since, until)``, newest first, with counts for the whole window."""
    since = _aware(since, "since")
    until = _aware(until, "until")
    if since is not None and until is not None and until <= since:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "until must be after since.")
    if entity is not None:
        canonical_key(entity, "entity")
    try:
        after = service.Cursor.decode(cursor) if cursor is not None else None
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    page = await service.list_changes(
        db,
        access.case.id,
        since=since,
        until=until,
        kinds=kind,
        entity_key=entity,
        limit=limit,
        cursor=after,
    )
    return ChangeList(
        items=[ChangeOut.build(row) for row in page.items],
        next_cursor=page.next_cursor.encode() if page.next_cursor is not None else None,
        counts=ChangeCounts(**{kind.value: count for kind, count in page.counts.items()}),
    )
