"""Sending webhook deliveries (see :mod:`nightloom_api.webhooks.service`).

A thread of its own in each worker process (:class:`Deliverer`) wakes every
:data:`INTERVAL_SECONDS`; one worker at a time (a Valkey lock) claims the due
deliveries and sends them, at most :data:`CONCURRENCY` at once. A slow
receiver therefore never holds up the reaper.

Requests go through the Shuttles' guarded HTTP client: public addresses
only (checked when connecting, so a name that resolves to a private address
is refused too), no redirects, :data:`TIMEOUT_SECONDS` each, and the answer's
body is never read. With ``NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE`` the operator
allows private addresses and plain HTTP; redirects are still not followed.
"""

import asyncio
import logging
import ssl
import threading
from collections.abc import Callable, Coroutine
from typing import Any

import httpx
from redis.asyncio import Redis
from redis.exceptions import LockError

from nightloom_api.config import Settings
from nightloom_api.infra import db as db_infra
from nightloom_api.webhooks import service
from nightloom_api.webhooks.service import Outcome, Sender
from nightloom_sdk.http import (
    DestinationNotAllowedError,
    GuardedHTTPTransport,
    GuardTransport,
    ShuttleHttpClient,
    user_agent,
)
from nightloom_worker.loop import run_bounded
from nightloom_worker.runner import bounded

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 15.0
TIMEOUT_SECONDS = 10.0
CONCURRENCY = 10
LOCK = "nightloom:worker:webhooks"
LOCK_SECONDS = 120
CLOSE_SECONDS = 5.0
STATEMENT_SECONDS = 5.0
# A whole round: a batch of BATCH at CONCURRENCY at a time, TIMEOUT_SECONDS each.
ROUND_SECONDS = 100.0


def _client(allow_private: bool) -> httpx.AsyncClient:
    headers = {"User-Agent": user_agent()}
    timeout = httpx.Timeout(TIMEOUT_SECONDS)
    if allow_private:
        return httpx.AsyncClient(
            headers=headers, timeout=timeout, follow_redirects=False, trust_env=False
        )
    return ShuttleHttpClient(
        transport=GuardTransport(GuardedHTTPTransport(), limiter=None, max_response_bytes=1024),
        headers=headers,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        max_response_bytes=1024,
    )


def _reason(error: BaseException) -> str:
    """Why an attempt got no status, in a word (never the error text: it may hold the URL)."""
    current: BaseException | None = error
    while current is not None:
        if isinstance(current, DestinationNotAllowedError):
            return "not_public"
        if isinstance(current, ssl.SSLError):
            return "tls"
        current = current.__cause__ or current.__context__
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    if isinstance(error, httpx.ConnectError):
        return "connect"
    if isinstance(error, httpx.UnsupportedProtocol):
        return "not_allowed"
    return "network"


def make_sender(client: httpx.AsyncClient) -> Sender:
    """A :data:`~nightloom_api.webhooks.service.Sender` posting with ``client``."""
    limit = asyncio.Semaphore(CONCURRENCY)

    async def send(url: str, body: bytes, headers: dict[str, str]) -> Outcome:
        async with limit:
            try:
                async with client.stream("POST", url, content=body, headers=headers) as response:
                    return Outcome(status=response.status_code)
            except httpx.HTTPError as error:
                return Outcome(error=_reason(error))

    return send


async def deliver_once(settings: Settings) -> int | None:
    """Send what is due, unless another worker is. Returns how many were tried, or None."""
    client = Redis.from_url(
        settings.valkey_url.get_secret_value(),
        socket_connect_timeout=STATEMENT_SECONDS,
        socket_timeout=STATEMENT_SECONDS,
    )
    engine = db_infra.create_engine(settings, statement_timeout_seconds=STATEMENT_SECONDS)
    http = _client(settings.webhooks_allow_private)
    try:
        lock = client.lock(LOCK, timeout=LOCK_SECONDS, blocking=False)
        if not await lock.acquire():
            return None
        try:
            return await service.deliver_due(
                db_infra.create_sessionmaker(engine), make_sender(http)
            )
        finally:
            try:
                await lock.release()
            except LockError:
                logger.warning("The webhook lock expired before the deliveries were sent.")
    finally:
        await bounded(http.aclose(), CLOSE_SECONDS, "Closing the webhook HTTP client")
        await bounded(engine.dispose(), CLOSE_SECONDS, "Closing the database engine")
        await bounded(client.aclose(), CLOSE_SECONDS, "Closing the Valkey client")


class Deliverer(threading.Thread):
    """Calls ``deliver`` now and every ``interval`` seconds until stopped."""

    def __init__(
        self,
        settings: Settings,
        *,
        interval: float = INTERVAL_SECONDS,
        deliver: Callable[[Settings], Coroutine[Any, Any, int | None]] = deliver_once,
    ) -> None:
        super().__init__(name="nightloom-webhooks", daemon=True)
        self.settings = settings
        self.interval = interval
        self._deliver = deliver
        self.stopped = threading.Event()

    def deliver(self) -> int | None:
        try:
            sent = run_bounded(asyncio.wait_for(self._deliver(self.settings), ROUND_SECONDS))
        except Exception as error:  # the thread keeps going
            logger.warning("Sending webhooks failed: %s.", type(error).__name__)
            return None
        if sent:
            logger.info("Sent %d webhook delivery attempt(s).", sent)
        return sent

    def run(self) -> None:
        while not self.stopped.is_set():
            self.deliver()
            self.stopped.wait(self.interval)

    def stop(self) -> None:
        self.stopped.set()


__all__ = ["Deliverer", "deliver_once", "make_sender"]
