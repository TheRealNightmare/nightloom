"""A case's webhooks (``/cases/{id}/webhooks``): case owners only.

Owners of an open case add up to 5 (URL, format, events); the signing
secret is in the answer once. Owners list them (the URL shown only as scheme
and host), pause, resume or change them, replace the secret, send a test and
read recent deliveries; they delete them also in a closed case. The worker
sends the deliveries (see :mod:`nightloom_api.webhooks.service`).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.cases.access import Capability, CaseAccess, case_access
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra.db import get_session
from nightloom_api.routers.graph import ensure_open
from nightloom_api.webhooks import service
from nightloom_api.webhooks.models import Webhook, WebhookDelivery, WebhookEvent
from nightloom_api.webhooks.schemas import (
    DeliveryList,
    DeliveryOut,
    WebhookCreate,
    WebhookList,
    WebhookOut,
    WebhookUpdate,
    WebhookWithSecret,
)

router = APIRouter(prefix="/cases/{case_id}/webhooks", tags=["webhooks"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Owner = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE))]
OwnerLocked = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE, lock=True))]
AppSettings = Annotated[Settings, Depends(get_settings)]

NOT_FOUND = "Webhook not found."


def _details(row: Webhook, **extra: object) -> dict[str, object]:
    """What the audit log keeps: the host, never the URL's path (often a secret) or the secret."""
    return {
        "host": service.host_of(row.url),
        "format": row.format,
        "events": list(row.events),
        **extra,
    }


async def _get(db: AsyncSession, case_id: uuid.UUID, webhook_id: uuid.UUID) -> Webhook:
    row = (
        await db.execute(
            select(Webhook)
            .where(Webhook.id == webhook_id, Webhook.case_id == case_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return row


async def _last(db: AsyncSession, webhook_id: uuid.UUID) -> WebhookDelivery | None:
    found = await service.recent_deliveries(db, webhook_id, limit=1)
    return found[0] if found else None


@router.get("", response_model=WebhookList)
async def list_webhooks(access: Owner, db: DbSession, settings: AppSettings) -> WebhookList:
    """The case's webhooks, oldest first, each with its latest delivery (owners)."""
    rows = list(
        (
            await db.execute(
                select(Webhook)
                .where(Webhook.case_id == access.case.id)
                .order_by(Webhook.created_at, Webhook.id)
            )
        ).scalars()
    )
    return WebhookList(
        items=[WebhookOut.build(row, await _last(db, row.id)) for row in rows],
        max_webhooks=service.MAX_WEBHOOKS_PER_CASE,
        allow_private=settings.webhooks_allow_private,
    )


@router.post("", response_model=WebhookWithSecret, status_code=status.HTTP_201_CREATED)
async def create_webhook(
    body: WebhookCreate, access: OwnerLocked, db: DbSession, settings: AppSettings
) -> WebhookWithSecret:
    """Add a webhook (owners, open case; at most 5). The answer holds its secret, once."""
    await ensure_open(db, access)
    try:
        url = service.check_url(body.url, allow_private=settings.webhooks_allow_private)
    except service.WebhookError as error:
        await db.rollback()
        raise HTTPException(error.status_code, str(error)) from error
    count = await db.scalar(
        select(func.count()).select_from(Webhook).where(Webhook.case_id == access.case.id)
    )
    if (count or 0) >= service.MAX_WEBHOOKS_PER_CASE:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A case has at most {service.MAX_WEBHOOKS_PER_CASE} webhooks. Delete one first.",
        )
    row = Webhook(
        case_id=access.case.id,
        url=url,
        format=body.format.value,
        events=list(dict.fromkeys(body.events)),
        secret=service.new_secret(),
        created_by=access.user.id,
    )
    db.add(row)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.WEBHOOK_CREATE,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=TargetType.WEBHOOK,
        target_id=row.id,
        case_id=access.case.id,
        details=_details(row),
    )
    await db.commit()
    return WebhookWithSecret(**WebhookOut.build(row, None).model_dump(), secret=row.secret)


@router.patch("/{webhook_id}", response_model=WebhookOut)
async def update_webhook(
    webhook_id: uuid.UUID, body: WebhookUpdate, access: Owner, db: DbSession
) -> WebhookOut:
    """Pause or resume a webhook, or change its events or format (owners).

    Resuming one Nightloom paused starts its count of failures again.
    """
    row = await _get(db, access.case.id, webhook_id)
    changed: list[str] = []
    if body.events is not None and list(dict.fromkeys(body.events)) != list(row.events):
        row.events = list(dict.fromkeys(body.events))
        changed.append("events")
    if body.format is not None and body.format.value != row.format:
        row.format = body.format.value
        changed.append("format")
    if body.enabled is not None and body.enabled != row.enabled:
        row.enabled = body.enabled
        row.disabled_reason = None
        if body.enabled:
            row.consecutive_failures = 0
        changed.append("enabled")
    if changed:
        await audit.record(
            db,
            action=AuditAction.WEBHOOK_UPDATE,
            outcome=AuditOutcome.SUCCESS,
            actor=access.actor,
            target_type=TargetType.WEBHOOK,
            target_id=row.id,
            case_id=access.case.id,
            details=_details(row, changed=changed, enabled=row.enabled),
        )
    await db.commit()
    return WebhookOut.build(row, await _last(db, row.id))


@router.post("/{webhook_id}/secret", response_model=WebhookWithSecret)
async def replace_secret(webhook_id: uuid.UUID, access: Owner, db: DbSession) -> WebhookWithSecret:
    """Replace the signing secret (owners). The answer holds the new one, once."""
    row = await _get(db, access.case.id, webhook_id)
    row.secret = service.new_secret()
    await audit.record(
        db,
        action=AuditAction.WEBHOOK_UPDATE,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=TargetType.WEBHOOK,
        target_id=row.id,
        case_id=access.case.id,
        details=_details(row, changed=["secret"]),
    )
    await db.commit()
    return WebhookWithSecret(
        **WebhookOut.build(row, await _last(db, row.id)).model_dump(), secret=row.secret
    )


@router.post("/{webhook_id}/test", response_model=DeliveryOut, status_code=status.HTTP_202_ACCEPTED)
async def send_test(webhook_id: uuid.UUID, access: Owner, db: DbSession) -> DeliveryOut:
    """Send a test event within a minute (owners; one attempt, also to a paused webhook)."""
    row = await _get(db, access.case.id, webhook_id)
    delivery = WebhookDelivery(
        webhook_id=row.id,
        event=WebhookEvent.TEST.value,
        payload=service.test_body(access.case),
    )
    db.add(delivery)
    await db.flush()
    await service.prune(db, row.id)
    await db.commit()
    await db.refresh(delivery)
    return DeliveryOut.build(delivery)


@router.get("/{webhook_id}/deliveries", response_model=DeliveryList)
async def list_deliveries(webhook_id: uuid.UUID, access: Owner, db: DbSession) -> DeliveryList:
    """The webhook's 20 newest deliveries (owners)."""
    row = await _get(db, access.case.id, webhook_id)
    deliveries = await service.recent_deliveries(db, row.id)
    items = [DeliveryOut.build(item) for item in deliveries]
    await db.rollback()  # release the row lock
    return DeliveryList(items=items)


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(webhook_id: uuid.UUID, access: Owner, db: DbSession) -> Response:
    """Delete a webhook and its deliveries (owners, also in a closed case)."""
    row = await _get(db, access.case.id, webhook_id)
    await db.delete(row)
    await audit.record(
        db,
        action=AuditAction.WEBHOOK_DELETE,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=TargetType.WEBHOOK,
        target_id=row.id,
        case_id=access.case.id,
        details=_details(row),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
