"""Testing users' AI providers (see :mod:`nightloom_api.ai`).

Only the worker decrypts a key, right before the request, and only the
worker talks to providers. A public provider is reached through the same
guarded client as Shuttles (public addresses only, checked when connecting,
no redirects); a local model server (one of ``NIGHTLOOM_AI_LOCAL_URLS``)
through a plain client limited to that address. The test lists the
provider's models; its outcome, or why it failed, goes back on the provider.
"""

import logging
import uuid
from collections.abc import Callable

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.ai import service
from nightloom_api.ai.client import MAX_RESPONSE_BYTES, LlmError, make_client
from nightloom_api.ai.crypto import KeyDecryptionError, decrypt_key
from nightloom_api.ai.models import AiProvider
from nightloom_api.config import Settings
from nightloom_sdk.http import GuardedHTTPTransport, GuardTransport, ShuttleHttpClient, user_agent

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30.0
# Read limits stop a little above the client's own, so the client's error is the one shown.
READ_LIMIT = MAX_RESPONSE_BYTES + 1

HttpFactory = Callable[[bool], httpx.AsyncClient]

KEY_UNREADABLE = (
    "The stored API key cannot be read (the instance's NIGHTLOOM_AI_SECRET may have "
    "changed). Enter the key again."
)
NOT_SET_UP = "AI providers are not set up on this instance (NIGHTLOOM_AI_SECRET is unset)."


def default_http(local: bool) -> httpx.AsyncClient:
    """The client for one provider: guarded for public ones, plain for a local server."""
    common: dict[str, object] = {
        "headers": {"User-Agent": user_agent()},
        "timeout": httpx.Timeout(TIMEOUT_SECONDS),
        "follow_redirects": False,
        "trust_env": False,
    }
    if local:
        return httpx.AsyncClient(**common)  # type: ignore[arg-type]
    return ShuttleHttpClient(
        transport=GuardTransport(
            GuardedHTTPTransport(), limiter=None, max_response_bytes=READ_LIMIT
        ),
        max_response_bytes=READ_LIMIT,
        **common,
    )


async def _models(settings: Settings, provider: AiProvider, http_factory: HttpFactory) -> list[str]:
    key: str | None = None
    if provider.key_ciphertext is not None and provider.key_nonce is not None:
        secret = settings.ai_secret_bytes
        if secret is None:
            raise LlmError("bad_request", NOT_SET_UP)
        key = decrypt_key(
            secret, provider.user_id, provider.id, provider.key_nonce, provider.key_ciphertext
        )
    # A local server must still be one the operator allows.
    if provider.local and provider.base_url not in settings.ai_local_base_urls:
        raise LlmError(
            "bad_request", "This local model server is no longer allowed on this instance."
        )
    async with http_factory(provider.local) as http:
        client = make_client(
            "anthropic" if provider.api == "anthropic" else "openai", http, provider.base_url, key
        )
        return await client.list_models()


async def run_provider_test(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    provider_id: uuid.UUID,
    http_factory: HttpFactory = default_http,
) -> str | None:
    """Test one provider that is waiting for it; returns its new status (None: nothing done)."""
    async with sessionmaker() as db:
        provider = await db.get(AiProvider, provider_id)
        if provider is None or provider.test_status != "testing":
            return None
        db.expunge(provider)
    models: list[str] | None = None
    message: str | None = None
    try:
        models = await _models(settings, provider, http_factory)
    except KeyDecryptionError:
        message = KEY_UNREADABLE
    except LlmError as error:
        message = str(error)
    except Exception as error:
        # Never the error's text: it could hold a request header.
        logger.error("Testing AI provider %s failed: %s", provider_id, type(error).__name__)
        message = "The test failed unexpectedly."
    async with sessionmaker() as db:
        current = await db.get(AiProvider, provider_id, with_for_update=True)
        # Removed, or changed (a new key) while the test ran: that outcome is not this one.
        if current is None or current.test_status != "testing":
            await db.rollback()
            return None
        await service.record_test(db, current, models=models, message=message)
        await db.commit()
        status = current.test_status
    logger.info("AI provider %s tested: %s.", provider_id, status)
    return status


__all__ = ["HttpFactory", "default_http", "run_provider_test"]
