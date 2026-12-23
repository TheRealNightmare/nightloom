"""Reading the community Shuttle registry index (an admin asks for it).

One GET of ``NIGHTLOOM_SHUTTLE_INDEX_URL`` through the same guarded client as
Shuttles (public addresses only, no redirects, at most 1 MB), then the file
is checked whole and stored. A failure keeps the entries read before.
"""

import logging
from collections.abc import Callable

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.config import Settings
from nightloom_api.shuttle_registry import service
from nightloom_api.shuttle_registry.index import MAX_INDEX_BYTES, IndexFileError, parse_index
from nightloom_sdk.http import (
    DestinationNotAllowedError,
    GuardedHTTPTransport,
    GuardTransport,
    ResponseTooLargeError,
    ShuttleHttpClient,
    user_agent,
)

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15.0

ClientFactory = Callable[[], httpx.AsyncClient]


def guarded_client() -> httpx.AsyncClient:
    return ShuttleHttpClient(
        transport=GuardTransport(
            GuardedHTTPTransport(), limiter=None, max_response_bytes=MAX_INDEX_BYTES
        ),
        headers={"User-Agent": user_agent(), "Accept": "application/json"},
        timeout=httpx.Timeout(TIMEOUT_SECONDS),
        follow_redirects=False,
        trust_env=False,
        max_response_bytes=MAX_INDEX_BYTES,
    )


def _reason(error: BaseException) -> str:
    """Why the download failed, in a word (never the error text)."""
    current: BaseException | None = error
    while current is not None:
        if isinstance(current, DestinationNotAllowedError):
            return "not_public"
        if isinstance(current, ResponseTooLargeError):
            return "too_large"
        if isinstance(current, httpx.TimeoutException):
            return "timeout"
        current = current.__cause__ or current.__context__
    return "network"


async def fetch_index(
    make_session: async_sessionmaker[AsyncSession],
    settings: Settings,
    client: ClientFactory = guarded_client,
) -> str:
    """Download, check and store the index; returns the outcome ("ok" or a reason)."""
    url = settings.shuttle_index_url.strip()
    if not url.startswith("https://"):
        outcome = "not_configured"
    else:
        outcome = "ok"
        entries = None
        try:
            async with client() as http:
                response = await http.get(url)
            if response.status_code != 200:
                outcome = f"http_{response.status_code}"
            else:
                entries = parse_index(response.content)
        except IndexFileError:
            outcome = "invalid"
        except httpx.HTTPError as error:
            outcome = _reason(error)
        if entries is not None:
            async with make_session() as db, db.begin():
                await service.store_index(db, status="ok", source=url, entries=entries)
            logger.info("Read the Shuttle registry index: %d entries.", len(entries))
            return outcome
    async with make_session() as db, db.begin():
        await service.store_index(db, status="failed", source=url or "none", error=outcome)
    logger.warning("Could not read the Shuttle registry index: %s.", outcome)
    return outcome
