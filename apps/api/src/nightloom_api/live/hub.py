"""One Valkey subscription per API process, shared by every open stream."""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from nightloom_api.live.events import PATTERN

logger = logging.getLogger(__name__)

# Hints a stream holds before it gives up and asks the browser to reload everything.
MAX_PENDING = 200
# Streams one user may keep open in one API process (one per browser tab).
MAX_STREAMS_PER_USER = 8
RESYNC: dict[str, Any] = {"kind": "resync", "by": None}


class TooManyStreamsError(Exception):
    """The user already has :data:`MAX_STREAMS_PER_USER` streams open here."""


class Subscriber:
    """One stream's inbox. Hints for the same thing are merged, so nothing piles up."""

    def __init__(self, channels: frozenset[str]) -> None:
        self.channels = channels
        self.wake = asyncio.Event()
        self.closed = False
        self._pending: dict[tuple[str, str | None], dict[str, Any]] = {}

    def push(self, body: dict[str, Any]) -> None:
        kind = str(body.get("kind"))
        entity = body.get("entity")
        key = (kind, entity if isinstance(entity, str) else None)
        earlier = self._pending.get(key)
        if earlier is not None:
            if earlier.get("by") != body.get("by"):
                # Changed by more than one person: nobody may skip it as their own.
                earlier["by"] = None
        elif len(self._pending) >= MAX_PENDING:
            self._pending = {("resync", None): dict(RESYNC)}
        else:
            self._pending[key] = dict(body)
        self.wake.set()

    def take(self) -> list[dict[str, Any]]:
        pending = list(self._pending.values())
        self._pending.clear()
        self.wake.clear()
        return pending

    def close(self) -> None:
        self.closed = True
        self.wake.set()


class LiveHub:
    """Fans Valkey messages out to the subscribers of their channel.

    The subscription starts with the first subscriber and stops with the
    last. If it breaks, every subscriber is closed; browsers reconnect.
    """

    def __init__(self, client: Redis) -> None:
        self._client = client
        self._subscribers: set[Subscriber] = set()
        self._per_user: dict[uuid.UUID, int] = {}
        self._task: asyncio.Task[None] | None = None
        self._ready: asyncio.Event | None = None

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def has_room(self, user_id: uuid.UUID) -> bool:
        """Whether the user may open another stream in this process."""
        return self._per_user.get(user_id, 0) < MAX_STREAMS_PER_USER

    @contextlib.asynccontextmanager
    async def subscribe(
        self, user_id: uuid.UUID, channels: frozenset[str]
    ) -> AsyncIterator[Subscriber]:
        if not self.has_room(user_id):
            raise TooManyStreamsError
        subscriber = Subscriber(channels)
        self._per_user[user_id] = self._per_user.get(user_id, 0) + 1
        self._subscribers.add(subscriber)
        try:
            await self._start()
            yield subscriber
        finally:
            self._subscribers.discard(subscriber)
            left = self._per_user.get(user_id, 1) - 1
            if left > 0:
                self._per_user[user_id] = left
            else:
                self._per_user.pop(user_id, None)
            if not self._subscribers:
                await self.aclose()

    async def _start(self) -> None:
        if self._task is None or self._task.done():
            self._ready = asyncio.Event()
            self._task = asyncio.create_task(self._listen(self._ready), name="nightloom-live-hub")
        assert self._ready is not None  # noqa: S101 - set just above
        # Messages published before the subscription is active would be lost.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._ready.wait(), timeout=5.0)

    async def _listen(self, ready: asyncio.Event) -> None:
        pubsub = self._client.pubsub(ignore_subscribe_messages=True)
        try:
            await pubsub.psubscribe(PATTERN)
            ready.set()
            while True:
                received = await pubsub.get_message(timeout=1.0)
                if received is not None:
                    self.dispatch(received)
        except asyncio.CancelledError:
            raise
        except (RedisError, OSError) as error:
            logger.warning("The live update subscription failed: %s", type(error).__name__)
            for subscriber in list(self._subscribers):
                subscriber.close()
        finally:
            ready.set()
            with contextlib.suppress(Exception):
                await pubsub.aclose()  # type: ignore[no-untyped-call,unused-ignore]

    def dispatch(self, received: dict[str, Any]) -> None:
        """Hand one Valkey message to the subscribers of its channel."""
        channel = received.get("channel")
        data = received.get("data")
        if isinstance(channel, bytes):
            channel = channel.decode()
        if isinstance(data, bytes):
            data = data.decode()
        try:
            body = json.loads(data) if isinstance(data, str) else None
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(channel, str):
            return
        for subscriber in self._subscribers:
            if channel in subscriber.channels:
                subscriber.push(body)

    async def aclose(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
