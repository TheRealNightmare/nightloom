"""Finding entities in pasted text: ``/cases/{id}/extractions``.

Editors and owners paste text (any language) and get the entities in it:
addresses and domains at once by fixed rules, and with ``use_ai`` names
found by their AI provider in the worker (poll ``GET …/{id}``). Nothing is
added to the graph here: the member adds the ones they choose through
``POST /cases/{id}/entities``. Extractions are private to the member. See
:mod:`nightloom_api.ai.extraction`.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.ai import extraction
from nightloom_api.ai.schemas import ExtractionCreate, ExtractionOut
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra.db import get_session
from nightloom_api.jobs.queue import JobQueue, get_job_queue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}/extractions", tags=["ai"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Editor = Annotated[CaseAccess, Depends(case_access(Capability.EDIT))]

QUEUE_FAILED = "Finding names could not be handed to the worker. Try again in a moment."


@router.post("", response_model=ExtractionOut, status_code=status.HTTP_201_CREATED)
async def create_extraction(
    body: ExtractionCreate,
    access: Editor,
    db: DbSession,
    settings: AppSettings,
    queue: Queue,
) -> ExtractionOut:
    """Find entities in a text (at most 50,000 characters).

    The rules' findings come back at once. With ``use_ai`` the status is
    ``queued`` until the worker adds the names your provider found (only the
    first 20,000 characters are sent, and nothing else of the case).
    Person-related values are offered only in cases that allow person
    entities; ``person_skipped`` counts the others.
    """
    try:
        row = await extraction.start(
            db,
            settings,
            access,
            text=body.text,
            use_ai=body.use_ai,
            provider_id=body.provider_id,
        )
    except extraction.ExtractionError as error:
        await db.rollback()
        raise HTTPException(error.status, str(error)) from None
    await db.commit()
    if row.status == "queued":
        try:
            await queue.enqueue_ai_extraction(row.id)
        except Exception as error:
            logger.error("Could not queue extraction %s: %s", row.id, type(error).__name__)
            row.status = "failed"
            row.error = QUEUE_FAILED
            row.source_text = None
            await db.commit()
    return ExtractionOut.build(row)


@router.get("/{extraction_id}", response_model=ExtractionOut)
async def get_extraction(extraction_id: uuid.UUID, access: Editor, db: DbSession) -> ExtractionOut:
    """One of your extractions in this case (another member's: 404)."""
    try:
        row = await extraction.get(db, access, extraction_id)
    except extraction.ExtractionError as error:
        raise HTTPException(error.status, str(error)) from None
    return ExtractionOut.build(row)
