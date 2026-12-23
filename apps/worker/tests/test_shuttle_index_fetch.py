"""Reading the community Shuttle index: one guarded GET, checked whole, then stored."""

import json
from collections.abc import Callable

import httpx
import pytest

from nightloom_api.config import Settings
from nightloom_api.infra import Infra
from nightloom_api.shuttle_registry import service
from nightloom_worker import shuttle_index

pytestmark = pytest.mark.db

URL = "https://index.example.org/index.json"
ENTRY = {
    "name": "example-lookup",
    "package": "nightloom-shuttle-example",
    "version": "1.2.0",
    "summary": "Looks up example.org records for a domain.",
    "homepage": "https://github.com/someone/nightloom-shuttle-example",
    "author": "Someone",
    "license": "Apache-2.0",
    "mode": "passive",
    "accepts": ["domain"],
    "network": True,
}


def _client(answer: Callable[[httpx.Request], httpx.Response]) -> shuttle_index.ClientFactory:
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer))


def _settings(db_settings: Settings, url: str = URL) -> Settings:
    return db_settings.model_copy(update={"shuttle_index_url": url})


async def _stored(infra: Infra) -> tuple[str | None, str | None, list[str]]:
    async with infra.sessionmaker() as db:
        row = await service.index_row(db)
        names = [entry["name"] for entry in service.entries_of(row)]
        return (row.status if row else None, row.error if row else None, names)


async def test_a_good_index_is_stored(db_settings: Settings, infra: Infra) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"format": 1, "shuttles": [ENTRY]})

    outcome = await shuttle_index.fetch_index(
        infra.sessionmaker, _settings(db_settings), _client(answer)
    )
    assert outcome == "ok"
    assert [str(request.url) for request in seen] == [URL]
    assert await _stored(infra) == ("ok", None, ["example-lookup"])


async def test_a_failure_keeps_the_entries_read_before(db_settings: Settings, infra: Infra) -> None:
    good = _client(lambda _r: httpx.Response(200, json={"format": 1, "shuttles": [ENTRY]}))
    await shuttle_index.fetch_index(infra.sessionmaker, _settings(db_settings), good)

    bad = json.dumps({"format": 1, "shuttles": [{**ENTRY, "homepage": "http://x"}]})
    cases: list[tuple[shuttle_index.ClientFactory, str]] = [
        (_client(lambda _r: httpx.Response(200, content=bad)), "invalid"),
        (_client(lambda _r: httpx.Response(404)), "http_404"),
        (_client(lambda _r: httpx.Response(301, headers={"Location": "https://x"})), "http_301"),
    ]

    def timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    cases.append((_client(timeout), "timeout"))
    for client, reason in cases:
        outcome = await shuttle_index.fetch_index(
            infra.sessionmaker, _settings(db_settings), client
        )
        assert outcome == reason
        assert await _stored(infra) == ("failed", reason, ["example-lookup"])


async def test_nothing_is_fetched_without_an_https_url(db_settings: Settings, infra: Infra) -> None:
    def answer(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("fetched")

    for url in ("", "http://index.example.org/index.json"):
        outcome = await shuttle_index.fetch_index(
            infra.sessionmaker, _settings(db_settings, url), _client(answer)
        )
        assert outcome == "not_configured"


async def test_the_guarded_client_refuses_addresses_that_are_not_public(
    db_settings: Settings, infra: Infra
) -> None:
    settings = _settings(db_settings, "https://127.0.0.1:9/index.json")
    assert await shuttle_index.fetch_index(infra.sessionmaker, settings) == "not_public"
