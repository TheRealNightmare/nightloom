"""Webhooks: a case's events, signed and sent to URLs its owners chose.

**Events** are recorded in the same transaction as what caused them, as one
:class:`~.models.WebhookDelivery` per enabled webhook of the case that
subscribes to the event (an outbox): a new Certificate Transparency alert,
the end of a profile or pattern run, and a scheduled run that added or
changed something. An event carries **counts and a link, never entity
values**; the only name in it is the watched domain a case owner chose.

**Delivering** is the worker's: its reaper sweeps due deliveries every
minute (:func:`deliver_due`), claims a batch, sends each with the Shuttles'
guarded HTTP client (public addresses only, no redirects, 10 seconds), and
records the HTTP status. A delivery that fails is tried again after 1, 5, 30
and 120 minutes, then given up. A webhook whose deliveries fail
:data:`DISABLE_AFTER` times in a row is paused (``disabled_reason``
``failing``) until an owner turns it on again.

**Signing**: every request carries ``X-Nightloom-Signature: v1=<hex>``, the
HMAC-SHA256 of ``<timestamp>.<body>`` with the webhook's secret, and
``X-Nightloom-Timestamp`` (Unix seconds), ``X-Nightloom-Event`` and
``X-Nightloom-Delivery`` (its ID, the same on every attempt).
"""

import hashlib
import hmac
import ipaddress
import json
import secrets
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.auth import clock
from nightloom_api.cases.models import Case
from nightloom_api.changes.models import ChangeKind, GraphChange
from nightloom_api.config import get_settings
from nightloom_api.jobs.models import Job, JobStatus
from nightloom_api.webhooks.models import (
    DeliveryStatus,
    Webhook,
    WebhookDelivery,
    WebhookEvent,
    WebhookFormat,
)

MAX_WEBHOOKS_PER_CASE = 5
URL_MAX_LENGTH = 2000
# Waits before the 2nd, 3rd, 4th and 5th attempt; then the delivery is given up.
RETRY_DELAYS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(minutes=120),
)
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
# Deliveries given up in a row before a webhook is paused.
DISABLE_AFTER = 10
# Deliveries kept per webhook (the newest).
KEEP_DELIVERIES = 50
# Deliveries claimed per sweep, and how long a claim lasts if the worker dies.
BATCH = 50
CLAIM = timedelta(minutes=10)
SECRET_PREFIX = "whsec_"  # noqa: S105 - a prefix, not a secret
SUBSCRIBABLE = (WebhookEvent.CT_ALERT, WebhookEvent.RUN_ENDED, WebhookEvent.SCHEDULED_RUN_CHANGED)


class WebhookError(Exception):
    """``str(error)`` is safe to return to the client."""

    status_code = 422

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


# --- URLs and secrets ------------------------------------------------------------------------


def check_url(url: str, *, allow_private: bool) -> str:
    """The URL, trimmed, if Nightloom may send to it; :class:`WebhookError` otherwise.

    HTTPS only, with a host and without a user name or password; never an
    address that is not public. With ``allow_private`` (the operator's
    ``NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE``) plain HTTP and private addresses are
    allowed too, for a receiver on the same network. Names are checked again
    when the worker connects.
    """
    from urllib.parse import urlsplit

    cleaned = url.strip()
    if not cleaned or len(cleaned) > URL_MAX_LENGTH or any(c.isspace() for c in cleaned):
        raise WebhookError(f"Give a URL of at most {URL_MAX_LENGTH} characters, without spaces.")
    parts = urlsplit(cleaned)
    schemes = ("https", "http") if allow_private else ("https",)
    if parts.scheme.lower() not in schemes:
        raise WebhookError(
            "The URL must start with https://."
            if not allow_private
            else "The URL must start with https:// or http://."
        )
    if parts.username is not None or parts.password is not None:
        raise WebhookError("Leave the user name and password out of the URL.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise WebhookError("The URL has no host.")
    if not allow_private:
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            # Names that only mean something on a private network.
            if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan")):
                raise WebhookError(
                    "Webhooks go to public addresses only. The operator can allow addresses "
                    "on the same network with NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE."
                ) from None
        else:
            if not address.is_global:
                raise WebhookError(
                    "Webhooks go to public addresses only. The operator can allow addresses "
                    "on the same network with NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE."
                )
    return cleaned


def masked_url(url: str) -> str:
    """``https://hooks.slack.com/…``: what is shown of a URL (its path may be a secret)."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    rest = parts.path not in ("", "/") or parts.query
    return f"{parts.scheme}://{parts.netloc}/{'…' if rest else ''}"


def host_of(url: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").lower()


def new_secret() -> str:
    return SECRET_PREFIX + secrets.token_urlsafe(32)


def sign(secret: str, timestamp: int, body: bytes) -> str:
    """``v1=<hex>``: HMAC-SHA256 of ``<timestamp>.<body>`` with the webhook's secret."""
    message = str(timestamp).encode() + b"." + body
    return "v1=" + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


# --- events ----------------------------------------------------------------------------------


def case_link(case_id: uuid.UUID, tab: str = "graph") -> str:
    """The case's page: absolute with ``NIGHTLOOM_PUBLIC_URL``, else a path."""
    base = get_settings().public_url.rstrip("/")
    return f"{base}/cases/{case_id}/{tab}"


def _plural(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def event_body(
    event: WebhookEvent, case: Case, *, text: str, data: dict[str, Any], tab: str = "graph"
) -> dict[str, Any]:
    """The event as sent in the ``json`` format (``text`` is also the Slack/Discord message)."""
    link = case_link(case.id, tab)
    return {
        "id": str(uuid.uuid4()),
        "type": event.value,
        "created_at": clock.utcnow().isoformat(),
        "case": {"id": str(case.id), "title": case.title, "link": link},
        "text": f"Nightloom · {case.title}: {text} {link}",
        "data": data,
    }


def render(format_: str, payload: dict[str, Any]) -> bytes:
    """The request body for a webhook's format."""
    if format_ == WebhookFormat.SLACK:
        body: dict[str, Any] = {"text": payload["text"]}
    elif format_ == WebhookFormat.DISCORD:
        body = {"content": payload["text"][:2000]}
    else:
        body = payload
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


async def emit(
    db: AsyncSession,
    case_id: uuid.UUID,
    event: WebhookEvent,
    build: Callable[[Case], dict[str, Any]],
) -> int:
    """Record ``event`` for every enabled webhook of the case that subscribes to it.

    ``build`` makes the body from the case; it is called only when some
    webhook wants the event. No commit (part of the caller's transaction).
    Returns how many deliveries.
    """
    hooks = [
        hook
        for hook in (
            await db.execute(
                select(Webhook).where(Webhook.case_id == case_id, Webhook.enabled.is_(True))
            )
        ).scalars()
        if event.value in hook.events
    ]
    if not hooks:
        return 0
    case = await db.get(Case, case_id)
    if case is None:
        return 0
    payload = build(case)
    for hook in hooks:
        db.add(WebhookDelivery(webhook_id=hook.id, event=event.value, payload=payload))
    await db.flush()
    for hook in hooks:
        await prune(db, hook.id)
    return len(hooks)


async def prune(db: AsyncSession, webhook_id: uuid.UUID) -> None:
    """Keep the newest :data:`KEEP_DELIVERIES` deliveries of a webhook."""
    keep = (
        select(WebhookDelivery.id)
        .where(WebhookDelivery.webhook_id == webhook_id)
        .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc())
        .limit(KEEP_DELIVERIES)
    )
    await db.execute(
        delete(WebhookDelivery).where(
            WebhookDelivery.webhook_id == webhook_id,
            WebhookDelivery.id.not_in(keep.scalar_subquery()),
        )
    )


async def emit_ct_alert(
    db: AsyncSession,
    case_id: uuid.UUID,
    *,
    domain: str,
    kind: str,
    certificates: int,
    names: int,
    alert_id: uuid.UUID,
) -> int:
    """A new Certificate Transparency alert: counts, and the domain the owner watches."""
    if kind == "keyword":
        text = f"{_plural(names, 'new look-alike domain')} of {domain} in certificates."
    else:
        text = (
            f"{_plural(certificates, 'new certificate')} and {_plural(names, 'new name')} "
            f"for {domain}."
        )
    data = {
        "alert_id": str(alert_id),
        "kind": kind,
        "domain": domain,
        "certificates": certificates,
        "names": names,
    }
    return await emit(
        db,
        case_id,
        WebhookEvent.CT_ALERT,
        lambda case: event_body(WebhookEvent.CT_ALERT, case, text=text, data=data),
    )


async def run_changes(db: AsyncSession, run_id: uuid.UUID) -> dict[str, int]:
    """What a run's jobs added or changed in the graph, by kind (from the change log)."""
    counts = {kind.value: 0 for kind in ChangeKind}
    rows = await db.execute(
        select(GraphChange.kind, func.count())
        .join(Job, Job.id == GraphChange.job_id)
        .where(Job.run_id == run_id)
        .group_by(GraphChange.kind)
    )
    for kind, count in rows.all():
        counts[ChangeKind(kind).value] = int(count)
    return counts


async def _job_counts(db: AsyncSession, run_id: uuid.UUID) -> dict[str, int]:
    counts = {status: 0 for status in ("succeeded", "failed", "cancelled")}
    rows = await db.execute(
        select(Job.status, func.count()).where(Job.run_id == run_id).group_by(Job.status)
    )
    for status, count in rows.all():
        value = JobStatus(status).value
        if value in counts:
            counts[value] = int(count)
    return counts


@dataclass(frozen=True)
class EndedRun:
    """What the webhook events of an ended run say (see :func:`emit_run_ended`)."""

    id: uuid.UUID
    case_id: uuid.UUID
    name: str
    status: str
    stop_reason: str | None
    entities: int
    pattern: bool
    scheduled: bool


_STATUS_WORDS = {
    "finished": "finished",
    "stopped": "stopped",
    "cancelled": "was cancelled",
}


async def emit_run_ended(db: AsyncSession, run: EndedRun) -> int:
    """``scan_run.ended``, and ``scheduled_run.changed`` when a scheduled run changed the graph."""
    hooks = await db.scalar(
        select(func.count())
        .select_from(Webhook)
        .where(Webhook.case_id == run.case_id, Webhook.enabled.is_(True))
    )
    if not hooks:
        return 0
    changes = await run_changes(db, run.id)
    jobs = await _job_counts(db, run.id)
    what = (
        f"{_plural(changes['entity_added'], 'entity', 'entities')} added, "
        f"{_plural(changes['relationship_added'], 'relationship')} added, "
        f"{_plural(changes['property_changed'], 'property', 'properties')} changed."
    )
    on = _plural(run.entities, "entity", "entities")
    text = f"{run.name} {_STATUS_WORDS.get(run.status, run.status)} on {on}: {what}"
    data = {
        "run_id": str(run.id),
        "name": run.name,
        "pattern": run.pattern,
        "scheduled": run.scheduled,
        "status": run.status,
        "stop_reason": run.stop_reason,
        "entities": run.entities,
        "jobs": jobs,
        "changes": changes,
    }
    sent = await emit(
        db,
        run.case_id,
        WebhookEvent.RUN_ENDED,
        lambda case: event_body(WebhookEvent.RUN_ENDED, case, text=text, data=data, tab="changes"),
    )
    if run.scheduled and any(changes.values()):
        sent += await emit(
            db,
            run.case_id,
            WebhookEvent.SCHEDULED_RUN_CHANGED,
            lambda case: event_body(
                WebhookEvent.SCHEDULED_RUN_CHANGED, case, text=text, data=data, tab="changes"
            ),
        )
    return sent


def test_body(case: Case) -> dict[str, Any]:
    return event_body(
        WebhookEvent.TEST,
        case,
        text="This is a test from Nightloom. Your webhook works.",
        data={},
    )


# --- delivering (worker) ---------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """What an attempt got: an HTTP status, or why there was none (``timeout``, ...)."""

    status: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status is not None and 200 <= self.status < 300


Sender = Callable[[str, bytes, dict[str, str]], Awaitable[Outcome]]


@dataclass(frozen=True)
class _Claimed:
    delivery_id: uuid.UUID
    url: str
    body: bytes
    headers: dict[str, str]


async def _claim(db: AsyncSession, now: datetime) -> list[_Claimed]:
    rows = (
        await db.execute(
            select(WebhookDelivery, Webhook)
            .join(Webhook, Webhook.id == WebhookDelivery.webhook_id)
            .where(
                WebhookDelivery.status == DeliveryStatus.PENDING.value,
                WebhookDelivery.next_attempt_at <= now,
            )
            .order_by(WebhookDelivery.next_attempt_at, WebhookDelivery.id)
            .limit(BATCH)
            .with_for_update(of=WebhookDelivery, skip_locked=True)
        )
    ).all()
    claimed: list[_Claimed] = []
    timestamp = int(now.timestamp())
    for delivery, hook in rows:
        if not hook.enabled and delivery.event != WebhookEvent.TEST:
            # Paused meanwhile: give it up rather than send it later by surprise.
            delivery.status = DeliveryStatus.FAILED.value
            delivery.error = "paused"
            continue
        delivery.attempts += 1
        delivery.next_attempt_at = now + CLAIM
        body = render(hook.format, delivery.payload)
        claimed.append(
            _Claimed(
                delivery_id=delivery.id,
                url=hook.url,
                body=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Nightloom-Event": delivery.event,
                    "X-Nightloom-Delivery": str(delivery.id),
                    "X-Nightloom-Timestamp": str(timestamp),
                    "X-Nightloom-Signature": sign(hook.secret, timestamp, body),
                },
            )
        )
    return claimed


async def _record(db: AsyncSession, delivery_id: uuid.UUID, outcome: Outcome) -> None:
    delivery = await db.get(WebhookDelivery, delivery_id, with_for_update=True)
    if delivery is None or delivery.status != DeliveryStatus.PENDING.value:
        return
    hook = await db.get(Webhook, delivery.webhook_id, with_for_update=True)
    now = clock.utcnow()
    delivery.response_status = outcome.status
    delivery.error = None if outcome.ok else (outcome.error or "http_error")
    is_test = delivery.event == WebhookEvent.TEST
    if outcome.ok:
        delivery.status = DeliveryStatus.DELIVERED.value
        delivery.delivered_at = now
        if hook is not None and not is_test:
            hook.consecutive_failures = 0
        return
    if not is_test and delivery.attempts < MAX_ATTEMPTS:
        delivery.next_attempt_at = now + RETRY_DELAYS[delivery.attempts - 1]
        return
    delivery.status = DeliveryStatus.FAILED.value
    if hook is not None and not is_test:
        hook.consecutive_failures += 1
        if hook.consecutive_failures >= DISABLE_AFTER and hook.enabled:
            hook.enabled = False
            hook.disabled_reason = "failing"


async def deliver_due(
    sessionmaker: async_sessionmaker[AsyncSession], send: Sender, now: datetime | None = None
) -> int:
    """Send the deliveries that are due (at most :data:`BATCH`). Returns how many were tried.

    They are claimed first (``next_attempt_at`` moves :data:`CLAIM` ahead, so
    a worker that dies mid-send leaves them to be tried again), then sent, and
    each result is recorded in a transaction of its own.
    """
    async with sessionmaker() as db, db.begin():
        claimed = await _claim(db, now or clock.utcnow())
    for item in claimed:
        try:
            outcome = await send(item.url, item.body, item.headers)
        except Exception as error:
            outcome = Outcome(error=type(error).__name__)
        async with sessionmaker() as db, db.begin():
            await _record(db, item.delivery_id, outcome)
    return len(claimed)


async def recent_deliveries(
    db: AsyncSession, webhook_id: uuid.UUID, *, limit: int = 20
) -> Sequence[WebhookDelivery]:
    return list(
        (
            await db.execute(
                select(WebhookDelivery)
                .where(WebhookDelivery.webhook_id == webhook_id)
                .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc())
                .limit(limit)
            )
        ).scalars()
    )


__all__ = [
    "BATCH",
    "DISABLE_AFTER",
    "KEEP_DELIVERIES",
    "MAX_ATTEMPTS",
    "MAX_WEBHOOKS_PER_CASE",
    "RETRY_DELAYS",
    "SUBSCRIBABLE",
    "EndedRun",
    "Outcome",
    "Sender",
    "WebhookError",
    "case_link",
    "check_url",
    "deliver_due",
    "emit",
    "emit_ct_alert",
    "emit_run_ended",
    "event_body",
    "host_of",
    "masked_url",
    "new_secret",
    "prune",
    "recent_deliveries",
    "render",
    "run_changes",
    "sign",
    "test_body",
]
