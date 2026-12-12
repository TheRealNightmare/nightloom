"""AI case summaries: ``/cases/{id}/ai-summaries``.

Any member reads them; a member who may run Shuttles asks for one, with
their own AI provider (their default unless they name another). Writing it
is the worker's job: ``POST`` answers at once (202); poll the list for the
outcome. See :mod:`nightloom_api.ai.summary` for what is sent.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.ai import summary
from nightloom_api.ai.models import AiSummary
from nightloom_api.ai.schemas import SummaryCreate, SummaryList, SummaryOut
from nightloom_api.auth.models import User
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra.db import get_session
from nightloom_api.jobs.queue import JobQueue, get_job_queue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}/ai-summaries", tags=["ai"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Readable = Annotated[CaseAccess, Depends(case_access(Capability.READ))]
Runner = Annotated[CaseAccess, Depends(case_access(Capability.RUN_SHUTTLES, lock=True))]

QUEUE_FAILED = "The summary could not be handed to the worker. Try again in a moment."


async def _names(db: AsyncSession, rows: list[AiSummary]) -> dict[uuid.UUID, str]:
    ids = {row.requested_by for row in rows if row.requested_by is not None}
    if not ids:
        return {}
    found = await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return {user_id: name for user_id, name in found}


@router.get("", response_model=SummaryList)
async def list_summaries(access: Readable, db: DbSession) -> SummaryList:
    """The case's AI summaries, newest first (a case keeps its newest 5)."""
    rows = await summary.list_summaries(db, access.case.id)
    names = await _names(db, rows)
    return SummaryList(
        items=[
            SummaryOut.build(row, names.get(row.requested_by) if row.requested_by else None)
            for row in rows
        ]
    )


@router.post("", response_model=SummaryOut, status_code=status.HTTP_202_ACCEPTED)
async def create_summary(
    body: SummaryCreate,
    access: Runner,
    db: DbSession,
    settings: AppSettings,
    queue: Queue,
) -> SummaryOut:
    """Ask for a summary of the case, written with one of your AI providers.

    Only entities and relationships that are not person-related are sent, to
    your provider and with your key. A case limited to local AI models
    accepts only a local model server. One summary is written at a time.
    """
    try:
        row = await summary.start(db, settings, access, body.provider_id)
    except summary.SummaryError as error:
        await db.rollback()
        raise HTTPException(error.status, str(error)) from None
    name = access.user.display_name
    await db.commit()
    try:
        await queue.enqueue_ai_summary(row.id)
    except Exception as error:
        logger.error("Could not queue AI summary %s: %s", row.id, type(error).__name__)
        row.status = "failed"
        row.error = QUEUE_FAILED
        await db.commit()
    return SummaryOut.build(row, name)
