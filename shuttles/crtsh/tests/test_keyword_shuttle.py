"""The crt.sh keyword Shuttle against a fake crt.sh: no network."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from nightloom_core.entities import EntityType
from nightloom_core.relationships import RelationType
from nightloom_sdk import (
    EntityFinding,
    FailureReason,
    Finding,
    InputRefusedError,
    Mode,
    RelationshipFinding,
    ShuttleContext,
    ShuttleFailedError,
)
from nightloom_sdk.http import create_http_client
from nightloom_sdk.ratelimit import HostRateLimiter
from nightloom_sdk.registry import ShuttleRegistry
from nightloom_sdk.testing import assert_declared, collect, entity_input
from nightloom_shuttle_crtsh import CrtShKeywordShuttle
from nightloom_shuttle_crtsh.keyword import (
    KEYWORD_SEARCH_TIMEOUT,
    LOOKBACK_DAYS,
    MAX_LOOKALIKES,
)

D = EntityType.DOMAIN
META = CrtShKeywordShuttle.meta
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TOO_LARGE = b"[" + b" " * 6_000_000 + b"]"


def row(crtsh_id: int, names: str, days_ago: int, common_name: str | None = None) -> dict[str, Any]:
    issued = NOW - timedelta(days=days_ago)
    return {
        "id": crtsh_id,
        "name_value": names,
        "common_name": common_name,
        "not_before": issued.strftime("%Y-%m-%dT%H:%M:%S"),
        "not_after": (issued + timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%S"),
    }


ROWS = [
    # Most recent first once sorted: the order here is mixed on purpose.
    row(1, "www.example.org\nexample.org", 3),  # the watched domain: not a lookalike
    row(2, "example-login.com\nwww.example-login.com", 5),
    row(3, "*.example-shop.net", 1),
    row(4, "admin@example-mail.com\n192.0.2.7\nexample-mail.com", 10),
    row(5, "example-old.com", LOOKBACK_DAYS + 5),  # too old
    row(6, "secure-example.co.uk", 20, common_name="secure-example.co.uk"),
    row(7, "nothing-to-see.org", 2),  # crt.sh matched another field: no keyword in the name
]


class FakeCrtSh:
    def __init__(self, reply: list[Any] | bytes | httpx.Response) -> None:
        self.reply = reply
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "crt.sh"
        self.requests.append(request)
        if isinstance(self.reply, httpx.Response):
            return self.reply
        if isinstance(self.reply, bytes):
            return httpx.Response(200, content=self.reply)
        return httpx.Response(200, json=self.reply)


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


async def run(fake: FakeCrtSh, value: str = "example.org") -> tuple[list[Finding], ShuttleContext]:
    time = FakeTime()
    assert META.rate_limit is not None
    limiter = HostRateLimiter(META.rate_limit, clock=time, sleep=time.sleep)
    http = create_http_client(META, transport=httpx.MockTransport(fake.handler), limiter=limiter)
    ctx = ShuttleContext(META, http=http)
    entity = entity_input(D, value)
    shuttle = CrtShKeywordShuttle(sleep=time.sleep, clock=time, now=lambda: NOW)
    found = await collect(shuttle, entity, ctx=ctx)
    assert_declared(META, found, entity)
    return found, ctx


def lookalikes(found: list[Finding]) -> list[tuple[str, str, str | None]]:
    return [
        (f.source.value, f.target.value, f.note)
        for f in found
        if isinstance(f, RelationshipFinding) and f.type == RelationType.LOOKALIKE_OF
    ]


def test_meta_and_registration() -> None:
    assert META.name == "crtsh-keyword"
    assert META.mode == Mode.PASSIVE
    assert META.pivots is False
    assert META.input_types == frozenset({D})
    assert META.default_admiralty == "C3"
    assert ShuttleRegistry.discover().get("crtsh-keyword") is CrtShKeywordShuttle


async def test_recent_names_with_the_keyword_outside_the_domain_are_lookalikes() -> None:
    fake = FakeCrtSh(ROWS)
    found, ctx = await run(fake)
    [request] = fake.requests
    assert request.url.params["q"] == "%example%"
    assert request.url.params["exclude"] == "expired"
    assert lookalikes(found) == [
        (
            "example-shop.net",
            "example.org",
            "A certificate issued 2026-12-06 names example-shop.net (contains “example”).",
        ),
        (
            "example-login.com",
            "example.org",
            "A certificate issued 2026-12-02 names example-login.com (contains “example”).",
        ),
        (
            "example-mail.com",
            "example.org",
            "A certificate issued 2026-11-27 names example-mail.com (contains “example”).",
        ),
        (
            "secure-example.co.uk",
            "example.org",
            "A certificate issued 2026-11-17 names secure-example.co.uk (contains “example”).",
        ),
    ]
    assert [f.value for f in found if isinstance(f, EntityFinding)] == [
        "example-shop.net",
        "example-login.com",
        "example-mail.com",
        "secure-example.co.uk",
    ]
    notes = " ".join(ctx.notes)
    assert "“example”" in notes
    assert "6 recent certificate(s) matched; 4 lookalike domain(s) outside example.org." in notes
    # The email address and the IP address are counted, never kept.
    assert "Dropped 2 name(s)" in notes
    assert "admin@" not in notes


async def test_a_subdomain_input_looks_for_lookalikes_of_its_registrable_domain() -> None:
    found, ctx = await run(FakeCrtSh(ROWS), "shop.example.org")
    assert {target for _source, target, _note in lookalikes(found)} == {"example.org"}
    assert any("example.org, the registrable domain" in note for note in ctx.notes)


async def test_lookalikes_are_capped() -> None:
    rows = [row(n, f"example-{n}.com", 1) for n in range(1, MAX_LOOKALIKES + 11)]
    found, ctx = await run(FakeCrtSh(rows))
    assert len(lookalikes(found)) == MAX_LOOKALIKES
    assert any("(the limit)" in note for note in ctx.notes)


async def test_a_short_name_queries_nothing() -> None:
    fake = FakeCrtSh(ROWS)
    found, ctx = await run(fake, "abc.com")
    assert found == []
    assert fake.requests == []
    assert any("gives no keyword" in note for note in ctx.notes)


async def test_a_public_suffix_is_refused() -> None:
    with pytest.raises(InputRefusedError):
        await run(FakeCrtSh(ROWS), "co.uk")


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (TOO_LARGE, FailureReason.RESULT_TOO_LARGE),
        (httpx.Response(503), FailureReason.SOURCE_UNAVAILABLE),
        (b"not json", FailureReason.SOURCE_INVALID_RESPONSE),
    ],
)
async def test_crtsh_trouble_fails_clearly(
    reply: bytes | httpx.Response, reason: FailureReason
) -> None:
    with pytest.raises(ShuttleFailedError) as raised:
        await run(FakeCrtSh(reply))
    assert raised.value.reason == reason


def test_the_pattern_search_waits_longer_than_a_domain_search() -> None:
    assert KEYWORD_SEARCH_TIMEOUT.read is not None
    assert KEYWORD_SEARCH_TIMEOUT.read > 60
