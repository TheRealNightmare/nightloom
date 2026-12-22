"""ORM models for webhooks and their deliveries."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.auth import clock
from nightloom_api.infra.db import Base


def _now() -> datetime:
    return clock.utcnow()


class WebhookEvent(StrEnum):
    # A Certificate Transparency watch found new certificates or names.
    CT_ALERT = "ct_alert.created"
    # A profile or pattern run ended (finished, stopped or cancelled).
    RUN_ENDED = "scan_run.ended"
    # A scheduled run ended having added or changed something in the graph.
    SCHEDULED_RUN_CHANGED = "scheduled_run.changed"
    # Sent with "Send test", whatever the webhook subscribes to.
    TEST = "webhook.test"


class WebhookFormat(StrEnum):
    # Nightloom's own JSON event.
    JSON = "json"
    # {"text": ...} for a Slack incoming webhook; {"content": ...} for Discord.
    SLACK = "slack"
    DISCORD = "discord"


class Webhook(Base):
    """A URL a case owner chose to receive some of the case's events. Deleted with the case.

    ``secret`` signs every delivery (HMAC-SHA256); it is shown once, when it
    is made, and never returned or recorded again.
    """

    __tablename__ = "case_webhooks"
    __table_args__ = (
        CheckConstraint("format IN ('json', 'slack', 'discord')", name="format"),
        CheckConstraint("consecutive_failures >= 0", name="failures"),
        Index("ix_case_webhooks_case_id_created_at", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)
    format: Mapped[str] = mapped_column(Text, default=WebhookFormat.JSON.value)
    # WebhookEvent values (never "webhook.test").
    events: Mapped[list[str]] = mapped_column(JSONB)
    secret: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Why Nightloom paused it ("failing"); None when an owner paused it or it is on.
    disabled_reason: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )

    def __repr__(self) -> str:
        # No URL: its path is often a secret (Slack, Discord).
        return f"Webhook(id={self.id!s})"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"


class WebhookDelivery(Base):
    """One event for one webhook: its body, fixed when the event happened, and its attempts."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'delivered', 'failed')", name="status"),
        Index("ix_webhook_deliveries_webhook_id_created_at", "webhook_id", "created_at"),
        Index(
            "ix_webhook_deliveries_due",
            "next_attempt_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    webhook_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("case_webhooks.id", ondelete="CASCADE")
    )
    event: Mapped[str] = mapped_column(Text)
    # The event (see .service.event_body), sent as the webhook's format asks.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default=DeliveryStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # The last attempt's HTTP status, or why it got none ("timeout", "not_public", ...).
    response_status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"WebhookDelivery(id={self.id!s}, status={self.status})"
