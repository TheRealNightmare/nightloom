"""Sending webhook deliveries: the sender, and the thread that sends."""

import asyncio
import threading

import httpx
import pytest

from nightloom_api.config import Settings
from nightloom_worker import webhooks


async def test_the_sender_records_the_status_and_never_follows_redirects() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/moved":
            return httpx.Response(302, headers={"Location": "https://example.org/elsewhere"})
        return httpx.Response(204)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(answer), follow_redirects=False
    ) as client:
        send = webhooks.make_sender(client)
        ok = await send("https://example.org/hook", b"{}", {"X-Nightloom-Event": "webhook.test"})
        moved = await send("https://example.org/moved", b"{}", {})
    assert (ok.status, ok.ok) == (204, True)
    assert (moved.status, moved.ok) == (302, False)
    assert [request.url.path for request in seen] == ["/hook", "/moved"]
    assert seen[0].headers["X-Nightloom-Event"] == "webhook.test"
    assert seen[0].content == b"{}"


async def test_errors_become_a_word_never_their_text() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/slow":
            raise httpx.ReadTimeout("timed out reading https://example.org/slow?token=x")
        raise httpx.ConnectError("refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        send = webhooks.make_sender(client)
        slow = await send("https://example.org/slow", b"{}", {})
        refused = await send("https://example.org/down", b"{}", {})
    assert (slow.status, slow.error) == (None, "timeout")
    assert (refused.status, refused.error) == (None, "connect")


async def test_the_guarded_client_refuses_addresses_that_are_not_public() -> None:
    client = webhooks._client(allow_private=False)
    try:
        outcome = await webhooks.make_sender(client)("https://127.0.0.1:9/hook", b"{}", {})
    finally:
        await client.aclose()
    assert outcome.error == "not_public"


def test_the_deliverer_sends_until_stopped() -> None:
    calls = threading.Event()
    rounds: list[int] = []

    async def deliver(settings: Settings) -> int | None:
        rounds.append(1)
        calls.set()
        await asyncio.sleep(0)
        return 1

    thread = webhooks.Deliverer(Settings(), interval=0.01, deliver=deliver)
    thread.start()
    assert calls.wait(5)
    thread.stop()
    thread.join(5)
    assert not thread.is_alive()
    assert rounds


def test_a_failing_round_does_not_stop_the_thread() -> None:
    async def broken(settings: Settings) -> int | None:
        raise RuntimeError("no database")

    assert webhooks.Deliverer(Settings(), deliver=broken).deliver() is None


@pytest.mark.parametrize("allow_private", [True, False])
async def test_clients_do_not_follow_redirects(allow_private: bool) -> None:
    client = webhooks._client(allow_private)
    try:
        assert client.follow_redirects is False
    finally:
        await client.aclose()
