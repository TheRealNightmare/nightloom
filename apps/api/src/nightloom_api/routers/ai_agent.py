"""The AI agent: ``/cases/{id}/agent/conversations``.

Each member's conversations are their own: another member's ID answers 404.
Editors and owners (``run_shuttles``) use it, since what it proposes are
lookups. Asking answers at once (202) with the question and a queued answer;
poll the conversation for the outcome. A proposal runs through the ordinary
job and run endpoints; ``PATCH …/proposals/{index}`` records that it was
started or dismissed. See :mod:`nightloom_api.ai.agent`.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.ai import agent
from nightloom_api.ai.models import AgentConversation, AgentMessage
from nightloom_api.ai.schemas import (
    AgentAsk,
    AgentMessageOut,
    ConversationList,
    ConversationOut,
    ConversationSummaryOut,
    ProposalUpdate,
)
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra.db import get_session
from nightloom_api.jobs.queue import JobQueue, get_job_queue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}/agent/conversations", tags=["ai"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Member = Annotated[CaseAccess, Depends(case_access(Capability.RUN_SHUTTLES))]
Locked = Annotated[CaseAccess, Depends(case_access(Capability.RUN_SHUTTLES, lock=True))]

QUEUE_FAILED = "The question could not be handed to the worker. Try again in a moment."


def _refuse(error: agent.AgentError) -> HTTPException:
    return HTTPException(error.status, str(error))


async def _out(db: AsyncSession, conversation: AgentConversation) -> ConversationOut:
    rows = await agent.messages_of(db, conversation.id)
    return ConversationOut(
        **ConversationSummaryOut.build(conversation).model_dump(),
        messages=[AgentMessageOut.build(row) for row in rows],
    )


async def _ask(
    db: AsyncSession,
    settings: Settings,
    queue: JobQueue,
    access: CaseAccess,
    conversation_id: uuid.UUID | None,
    body: AgentAsk,
) -> ConversationOut:
    try:
        conversation, answer = await agent.ask(
            db,
            settings,
            access,
            conversation_id=conversation_id,
            question=body.question,
            provider_id=body.provider_id,
        )
    except agent.AgentError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()
    try:
        await queue.enqueue_ai_agent(answer.id)
    except Exception as error:
        logger.error("Could not queue agent answer %s: %s", answer.id, type(error).__name__)
        answer.status = "failed"
        answer.error = QUEUE_FAILED
        await db.commit()
    return await _out(db, conversation)


@router.get("", response_model=ConversationList)
async def list_conversations(access: Member, db: DbSession) -> ConversationList:
    """Your conversations in this case, most recent first."""
    rows = await agent.list_conversations(db, access)
    return ConversationList(items=[ConversationSummaryOut.build(row) for row in rows])


@router.post("", response_model=ConversationOut, status_code=status.HTTP_202_ACCEPTED)
async def start_conversation(
    body: AgentAsk, access: Locked, db: DbSession, settings: AppSettings, queue: Queue
) -> ConversationOut:
    """Start a conversation with a question; the agent answers with your AI provider."""
    return await _ask(db, settings, queue, access, None, body)


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: uuid.UUID, access: Member, db: DbSession
) -> ConversationOut:
    try:
        conversation = await agent.get_conversation(db, access, conversation_id)
    except agent.AgentError as error:
        raise _refuse(error) from None
    return await _out(db, conversation)


@router.post(
    "/{conversation_id}/messages",
    response_model=ConversationOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ask(
    conversation_id: uuid.UUID,
    body: AgentAsk,
    access: Locked,
    db: DbSession,
    settings: AppSettings,
    queue: Queue,
) -> ConversationOut:
    """Ask a follow-up question (one at a time; at most 40 messages in a conversation)."""
    return await _ask(db, settings, queue, access, conversation_id, body)


@router.delete(
    "/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
async def delete_conversation(conversation_id: uuid.UUID, access: Member, db: DbSession) -> None:
    try:
        await agent.delete_conversation(db, access, conversation_id)
    except agent.AgentError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()


@router.patch(
    "/{conversation_id}/messages/{message_id}/proposals/{index}",
    response_model=AgentMessageOut,
)
async def update_proposal(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    index: Annotated[int, Path(ge=0, le=20)],
    body: ProposalUpdate,
    access: Member,
    db: DbSession,
) -> AgentMessageOut:
    """Record that you ran a proposal (through the job or run endpoints) or dismissed it."""
    try:
        row: AgentMessage = await agent.set_proposal(
            db, access, conversation_id, message_id, index, body.status
        )
    except agent.AgentError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()
    return AgentMessageOut.build(row)
