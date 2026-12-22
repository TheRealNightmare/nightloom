"""Request and response bodies for webhooks."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nightloom_api.webhooks.models import Webhook, WebhookDelivery, WebhookFormat
from nightloom_api.webhooks.service import URL_MAX_LENGTH, host_of, masked_url

# What a webhook may subscribe to (never "webhook.test").
SubscribableEvent = Literal["ct_alert.created", "scan_run.ended", "scheduled_run.changed"]
Events = Annotated[list[SubscribableEvent], Field(min_length=1, max_length=3)]


class WebhookCreate(BaseModel):
    """Body of ``POST /cases/{id}/webhooks``."""

    model_config = ConfigDict(extra="forbid")

    # Checked again (and trimmed) by nightloom_api.webhooks.service.check_url.
    url: Annotated[str, StringConstraints(min_length=1, max_length=URL_MAX_LENGTH * 2)]
    events: Events
    format: WebhookFormat = WebhookFormat.JSON


class WebhookUpdate(BaseModel):
    """Body of ``PATCH /cases/{id}/webhooks/{webhook_id}``."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    events: Events | None = None
    format: WebhookFormat | None = None


class DeliveryOut(BaseModel):
    id: uuid.UUID
    event: str
    # pending, delivered or failed.
    status: str
    attempts: int
    # The last attempt's HTTP status, and why it failed (timeout, not_public, ...).
    response_status: int | None
    error: str | None
    created_at: datetime
    delivered_at: datetime | None

    @classmethod
    def build(cls, row: WebhookDelivery) -> "DeliveryOut":
        return cls(
            id=row.id,
            event=row.event,
            status=row.status,
            attempts=row.attempts,
            response_status=row.response_status,
            error=row.error,
            created_at=row.created_at,
            delivered_at=row.delivered_at,
        )


class WebhookOut(BaseModel):
    id: uuid.UUID
    # Only the scheme and host: the path of a Slack or Discord URL is a secret.
    url: str
    host: str
    format: WebhookFormat
    events: list[str]
    enabled: bool
    # "failing" when Nightloom paused it after deliveries kept failing.
    disabled_reason: str | None
    consecutive_failures: int
    created_by: uuid.UUID | None
    created_at: datetime
    last_delivery: DeliveryOut | None

    @classmethod
    def build(cls, row: Webhook, last: WebhookDelivery | None) -> "WebhookOut":
        return cls(
            id=row.id,
            url=masked_url(row.url),
            host=host_of(row.url),
            format=WebhookFormat(row.format),
            events=list(row.events),
            enabled=row.enabled,
            disabled_reason=row.disabled_reason,
            consecutive_failures=row.consecutive_failures,
            created_by=row.created_by,
            created_at=row.created_at,
            last_delivery=DeliveryOut.build(last) if last is not None else None,
        )


class WebhookWithSecret(WebhookOut):
    """A new webhook, or one whose secret was just replaced: the only time it is shown."""

    secret: str


class WebhookList(BaseModel):
    items: list[WebhookOut]
    # The most a case may have, and whether HTTP and private addresses are allowed.
    max_webhooks: int
    allow_private: bool


class DeliveryList(BaseModel):
    items: list[DeliveryOut]
