"""Channels and publishing. Publishing is best effort: a lost hint only delays a refresh."""

import asyncio
import json
import logging
import time
import uuid
from enum import StrEnum
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

PREFIX = "nightloom:live:"
CASE_PREFIX = f"{PREFIX}case:"
USER_PREFIX = f"{PREFIX}user:"
PATTERN = f"{PREFIX}*"

# Longest a publish may take before it is given up.
PUBLISH_TIMEOUT_SECONDS = 1.0


class Kind(StrEnum):
    """What changed."""

    GRAPH = "graph"
    COMMENTS = "comments"
    PRESENCE = "presence"
    MENTIONS = "mentions"


def case_channel(case_id: uuid.UUID | str) -> str:
    return f"{CASE_PREFIX}{case_id}"


def user_channel(user_id: uuid.UUID | str) -> str:
    return f"{USER_PREFIX}{user_id}"


def message(kind: Kind, *, by: uuid.UUID | None = None, entity: str | None = None) -> str:
    body: dict[str, Any] = {"kind": kind.value, "by": str(by) if by else None}
    if entity is not None:
        body["entity"] = entity
    return json.dumps(body, separators=(",", ":"))


async def publish(client: Redis, channel: str, body: str) -> None:
    """Publish one hint; failures are logged and swallowed."""
    try:
        async with asyncio.timeout(PUBLISH_TIMEOUT_SECONDS):
            await client.publish(channel, body)
    except (RedisError, OSError, TimeoutError) as error:
        logger.info("Could not publish a live update: %s", type(error).__name__)


async def case_changed(
    client: Redis,
    case_id: uuid.UUID,
    kind: Kind,
    *,
    by: uuid.UUID | None = None,
    entity: str | None = None,
) -> None:
    """Tell a case's open streams that something changed."""
    await publish(client, case_channel(case_id), message(kind, by=by, entity=entity))


async def users_changed(client: Redis, user_ids: set[uuid.UUID], kind: Kind) -> None:
    """Tell these users' open streams that something of theirs changed."""
    for user_id in user_ids:
        await publish(client, user_channel(user_id), message(kind))


class ThrottledPublisher:
    """Graph hints from the worker: at most one per case per ``interval`` seconds.

    A change inside the interval is remembered and published by the next
    change after it, or by :meth:`flush` when the job ends.
    """

    def __init__(self, client: Redis, *, interval: float = 1.0) -> None:
        self._client = client
        self._interval = interval
        self._last: dict[uuid.UUID, float] = {}
        self._pending: set[uuid.UUID] = set()

    async def graph_changed(self, case_id: uuid.UUID) -> None:
        now = time.monotonic()
        if now - self._last.get(case_id, float("-inf")) < self._interval:
            self._pending.add(case_id)
            return
        self._last[case_id] = now
        self._pending.discard(case_id)
        await case_changed(self._client, case_id, Kind.GRAPH)

    async def flush(self) -> None:
        pending, self._pending = self._pending, set()
        for case_id in pending:
            self._last[case_id] = time.monotonic()
            await case_changed(self._client, case_id, Kind.GRAPH)
