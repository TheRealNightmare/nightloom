"""The worker's test of a user's AI provider: decrypt, list models, record the outcome."""

import hashlib
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from nightloom_api.ai import service
from nightloom_api.ai.models import AiProvider
from nightloom_api.audit.models import AuditEvent
from nightloom_api.audit.service import Actor
from nightloom_api.auth.models import Role, User
from nightloom_api.config import Settings
from nightloom_api.infra import Infra
from nightloom_worker.ai import KEY_UNREADABLE, run_provider_test

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]

SECRET_TEXT = "0123456789abcdef" * 4
SECRET = hashlib.sha256(SECRET_TEXT.encode()).digest()
KEY = "sk-live-0123456789abcdefghijklmnop"
LOCAL = "http://ollama:11434/v1"


def settings_with(secret: str = SECRET_TEXT) -> Settings:
    return Settings(ai_secret=SecretStr(secret), ai_local_urls=LOCAL)


async def provider(
    infra: Infra, make_user: UserFactory, *, preset: str = "openai", status: str = "testing"
) -> uuid.UUID:
    user = await make_user("ada@example.org", Role.ANALYST)
    async with infra.sessionmaker() as db:
        row = await service.create_provider(
            db,
            settings_with(),
            user,
            Actor.system("test"),
            preset_slug=preset,
            label=None,
            base_url=LOCAL if preset == "local" else None,
            api_key=None if preset == "local" else KEY,
            model=None,
        )
        row.test_status = status
        await db.commit()
        return row.id


def http(handler: Callable[[httpx.Request], httpx.Response], seen: list[bool] | None = None) -> Any:
    def factory(local: bool) -> httpx.AsyncClient:
        if seen is not None:
            seen.append(local)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return factory


async def stored(infra: Infra, provider_id: uuid.UUID) -> AiProvider:
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, provider_id)
        assert row is not None
        return row


async def test_a_good_key_lists_the_models(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "gpt-b"}, {"id": "gpt-a"}]})

    seen: list[bool] = []
    status = await run_provider_test(
        infra.sessionmaker, settings_with(), provider_id, http(handler, seen)
    )
    assert status == "ok"
    assert seen == [False]
    assert str(requests[0].url) == "https://api.openai.com/v1/models"
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    row = await stored(infra, provider_id)
    assert (row.test_status, row.models, row.test_message) == ("ok", ["gpt-a", "gpt-b"], None)
    assert row.tested_at is not None


async def test_a_refused_key_says_why_without_the_key(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Bad key {KEY}"}})

    status = await run_provider_test(
        infra.sessionmaker, settings_with(), provider_id, http(handler)
    )
    assert status == "failed"
    row = await stored(infra, provider_id)
    assert row.test_message is not None
    assert "refused the key" in row.test_message
    assert KEY not in row.test_message
    async with infra.sessionmaker() as db:
        events = list(await db.scalars(select(AuditEvent)))
    assert all(KEY not in str(event.details) for event in events)


async def test_a_changed_secret_asks_for_the_key_again(
    infra: Infra, make_user: UserFactory
) -> None:
    provider_id = await provider(infra, make_user)
    status = await run_provider_test(
        infra.sessionmaker,
        settings_with("another-secret-" + "x" * 32),
        provider_id,
        http(lambda request: httpx.Response(200, json={"data": []})),
    )
    assert status == "failed"
    assert (await stored(infra, provider_id)).test_message == KEY_UNREADABLE


async def test_a_local_server_uses_the_plain_client(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user, preset="local")
    seen: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": [{"id": "llama3.2"}]})

    status = await run_provider_test(
        infra.sessionmaker, settings_with(), provider_id, http(handler, seen)
    )
    assert (status, seen) == ("ok", [True])
    # Once the operator removes it from NIGHTLOOM_AI_LOCAL_URLS, it is no longer reached.
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, provider_id)
        assert row is not None
        row.test_status = "testing"
        await db.commit()
    seen.clear()
    status = await run_provider_test(
        infra.sessionmaker,
        Settings(ai_secret=settings_with().ai_secret),
        provider_id,
        http(handler, seen),
    )
    assert (status, seen) == ("failed", [])


async def test_only_a_provider_waiting_for_its_test(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user, status="untested")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert (
        await run_provider_test(infra.sessionmaker, settings_with(), provider_id, http(handler))
        is None
    )
    assert (
        await run_provider_test(infra.sessionmaker, settings_with(), uuid.uuid4(), http(handler))
        is None
    )
