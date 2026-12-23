"""Live update hints: merging in a stream's inbox, routing, and the worker's throttle."""

import json
import time
import uuid
from typing import Any

import pytest

from nightloom_api.live import events
from nightloom_api.live.hub import MAX_PENDING, LiveHub, Subscriber


def test_hints_for_the_same_thing_merge() -> None:
    inbox = Subscriber(frozenset({"c"}))
    me, them = str(uuid.uuid4()), str(uuid.uuid4())
    inbox.push({"kind": "graph", "by": me})
    inbox.push({"kind": "graph", "by": me})
    inbox.push({"kind": "comments", "by": me, "entity": "domain:example.org"})
    inbox.push({"kind": "comments", "by": them, "entity": "domain:example.org"})
    inbox.push({"kind": "comments", "by": me, "entity": "domain:example.net"})
    assert inbox.wake.is_set()
    assert inbox.take() == [
        {"kind": "graph", "by": me},
        # Changed by two people: nobody may skip it as their own.
        {"kind": "comments", "by": None, "entity": "domain:example.org"},
        {"kind": "comments", "by": me, "entity": "domain:example.net"},
    ]
    assert not inbox.wake.is_set()
    assert inbox.take() == []


def test_a_flooded_inbox_asks_for_a_full_reload() -> None:
    inbox = Subscriber(frozenset({"c"}))
    for number in range(MAX_PENDING + 5):
        inbox.push({"kind": "comments", "by": None, "entity": f"domain:e{number}.org"})
    assert inbox.take()[0]["kind"] == "resync"


def test_the_hub_routes_by_channel() -> None:
    hub = LiveHub(client=None)  # type: ignore[arg-type]
    case_inbox, other_inbox = Subscriber(frozenset({"a"})), Subscriber(frozenset({"b"}))
    hub._subscribers.update({case_inbox, other_inbox})
    hub.dispatch({"channel": b"a", "data": events.message(events.Kind.GRAPH).encode()})
    hub.dispatch({"channel": b"a", "data": b"not json"})
    hub.dispatch({"channel": b"a", "data": b"[1, 2]"})
    assert case_inbox.take() == [{"kind": "graph", "by": None}]
    assert other_inbox.take() == []


def test_messages_carry_no_more_than_needed() -> None:
    by = uuid.uuid4()
    assert json.loads(events.message(events.Kind.COMMENTS, by=by, entity="domain:x.org")) == {
        "kind": "comments",
        "by": str(by),
        "entity": "domain:x.org",
    }
    assert events.case_channel("1") == "nightloom:live:case:1"
    assert events.user_channel("2") == "nightloom:live:user:2"


class _Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []

    async def publish(self, channel: str, body: str) -> int:
        self.sent.append((channel, json.loads(body)))
        return 1


async def test_the_worker_publishes_at_most_once_a_second(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    recorder = _Recorder()
    publisher = events.ThrottledPublisher(recorder)  # type: ignore[arg-type]
    case = uuid.uuid4()
    await publisher.graph_changed(case)
    now[0] += 0.3
    await publisher.graph_changed(case)
    await publisher.graph_changed(case)
    assert len(recorder.sent) == 1
    now[0] += 1.0
    await publisher.graph_changed(case)
    assert len(recorder.sent) == 2
    now[0] += 0.1
    await publisher.graph_changed(case)
    await publisher.flush()
    await publisher.flush()
    assert len(recorder.sent) == 3
    assert {channel for channel, _ in recorder.sent} == {events.case_channel(case)}


async def test_a_failed_publish_is_swallowed() -> None:
    class Broken:
        async def publish(self, channel: str, body: str) -> int:
            raise ConnectionError

    await events.publish(Broken(), "c", "{}")  # type: ignore[arg-type]
