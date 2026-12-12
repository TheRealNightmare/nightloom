"""Each user's own AI providers (``/me/ai-providers``) and usage (``/me/ai-usage``).

Nobody else sees them, admins included: every route works on the signed-in
user's providers, and another user's ID answers 404. Keys go in, never out
(only a hint such as ``sk-…a91f``). Testing a provider is the worker's job:
``POST …/test`` answers at once; poll the provider for the outcome.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.ai import service
from nightloom_api.ai.models import AiUsage
from nightloom_api.ai.presets import PRESETS
from nightloom_api.ai.schemas import (
    PresetList,
    PresetOut,
    ProviderCreate,
    ProviderList,
    ProviderOut,
    ProviderUpdate,
    UsageOut,
    UsageRow,
)
from nightloom_api.audit.service import Actor
from nightloom_api.auth import clock
from nightloom_api.auth.deps import CurrentUser, client_ip
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra.db import get_session
from nightloom_api.jobs.queue import JobQueue, get_job_queue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/me/ai-providers", tags=["ai"])
usage_router = APIRouter(prefix="/me/ai-usage", tags=["ai"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
AppSettings = Annotated[Settings, Depends(get_settings)]

QUEUE_FAILED = "The test could not be handed to the worker. Try again in a moment."


def _refuse(error: service.AiProviderError) -> HTTPException:
    return HTTPException(error.status, str(error))


@router.get("/presets", response_model=PresetList)
async def list_presets(user: CurrentUser, settings: AppSettings) -> PresetList:
    """The providers one can add, the operator's local model servers, and whether AI is set up."""
    del user
    return PresetList(
        items=[
            PresetOut(
                slug=preset.slug,
                title=preset.title,
                needs_key=preset.needs_key,
                base_url=preset.base_url,
                key_help=preset.key_help,
            )
            for preset in PRESETS.values()
        ],
        local_urls=sorted(settings.ai_local_base_urls),
        enabled=settings.ai_secret_bytes is not None,
    )


@router.get("", response_model=ProviderList)
async def list_providers(user: CurrentUser, db: DbSession) -> ProviderList:
    """Your AI providers, oldest first."""
    rows = await service.list_providers(db, user)
    return ProviderList(items=[ProviderOut.build(row) for row in rows])


@router.post("", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
async def create_provider(
    body: ProviderCreate,
    request: Request,
    user: CurrentUser,
    db: DbSession,
    settings: AppSettings,
) -> ProviderOut:
    """Add a provider (at most 10). The key is encrypted at once and never shown again.

    The first one becomes your default. Test it next to list its models.
    """
    try:
        row = await service.create_provider(
            db,
            settings,
            user,
            Actor.for_user(user, client_ip(request)),
            preset_slug=body.preset,
            label=body.label,
            base_url=body.base_url,
            api_key=body.api_key,
            model=body.model,
        )
    except service.AiProviderError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()
    return ProviderOut.build(row)


@router.patch("/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: uuid.UUID,
    body: ProviderUpdate,
    request: Request,
    user: CurrentUser,
    db: DbSession,
    settings: AppSettings,
) -> ProviderOut:
    """Rename it, pick its model, make it your default, or replace its key."""
    if body.is_default is False:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Make another provider the default instead.",
        )
    try:
        row = await service.update_provider(
            db,
            settings,
            user,
            Actor.for_user(user, client_ip(request)),
            provider_id,
            body.model_dump(exclude_unset=True),
        )
    except service.AiProviderError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()
    return ProviderOut.build(row)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_provider(
    provider_id: uuid.UUID, request: Request, user: CurrentUser, db: DbSession
) -> None:
    """Remove a provider and its key. If it was the default, the oldest other one becomes it."""
    try:
        await service.delete_provider(
            db, user, Actor.for_user(user, client_ip(request)), provider_id
        )
    except service.AiProviderError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()


@router.post(
    "/{provider_id}/test", response_model=ProviderOut, status_code=status.HTTP_202_ACCEPTED
)
async def test_provider(
    provider_id: uuid.UUID, user: CurrentUser, db: DbSession, queue: Queue
) -> ProviderOut:
    """Ask the worker to try the key by listing the provider's models. Poll for the result."""
    try:
        row = await service.start_test(db, user, provider_id)
    except service.AiProviderError as error:
        await db.rollback()
        raise _refuse(error) from None
    await db.commit()
    try:
        await queue.enqueue_ai_test(row.id)
    except Exception as error:
        logger.error("Could not queue the test of AI provider %s: %s", row.id, type(error).__name__)
        row.test_status = "failed"
        row.test_message = QUEUE_FAILED
        await db.commit()
    return ProviderOut.build(row)


@usage_router.get("", response_model=UsageOut)
async def usage(user: CurrentUser, db: DbSession) -> UsageOut:
    """Your AI requests this month (UTC), by feature, provider and model. Nobody else sees them."""
    now = clock.utcnow()
    since = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = await db.execute(
        select(
            AiUsage.feature,
            AiUsage.preset,
            AiUsage.model,
            func.count(),
            func.coalesce(func.sum(AiUsage.input_tokens), 0),
            func.coalesce(func.sum(AiUsage.output_tokens), 0),
        )
        .where(AiUsage.user_id == user.id, AiUsage.created_at >= since)
        .group_by(AiUsage.feature, AiUsage.preset, AiUsage.model)
        .order_by(func.count().desc(), AiUsage.model)
    )
    return UsageOut(
        since=since,
        items=[
            UsageRow(
                feature=feature,
                preset=preset,
                preset_title=PRESETS[preset].title if preset in PRESETS else preset,
                model=model,
                requests=int(requests),
                input_tokens=int(tokens_in or 0),
                output_tokens=int(tokens_out or 0),
            )
            for feature, preset, model, requests, tokens_in, tokens_out in rows
        ],
    )
