"""The live update stream: who may open it, what it says, and who publishes it."""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, select

from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, Session, User
from nightloom_api.cases.models import CaseMember
from nightloom_api.infra import Infra
from nightloom_api.live import events, presence
from nightloom_api.live.hub import MAX_STREAMS_PER_USER, LiveHub, Subscriber
from nightloom_api.routers import live
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

KEY = "domain:example.org"
CASE: dict[str, Any] = {
    "title": "Example exposure review",
    "purpose": "Map the public attack surface of example.org for its owner.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}


@dataclass
class World:
    infra: Infra
    case_id: uuid.UUID
    clients: dict[str, AsyncClient]
    users: dict[str, User]

    @property
    def base(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}"

    async def viewer(self, who: str) -> live.Viewer:
        user = self.users[who]
        async with self.infra.sessionmaker() as db:
            session_id = await db.scalar(
                select(Session.id).where(Session.user_id == user.id).limit(1)
            )
        assert session_id is not None
        return live.Viewer(user.id, user.display_name, session_id, self.case_id)


@pytest.fixture
async def world(infra: Infra, make_user: UserFactory, new_client: ClientFactory) -> World:
    users = {
        "owner": await make_user("owner@example.org", Role.ANALYST, display_name="Olive Owner"),
        "editor": await make_user("editor@example.org", Role.ANALYST, display_name="Eddie Editor"),
        "outsider": await make_user("out@example.org", Role.ANALYST, display_name="Otto Outside"),
    }
    clients = {}
    for name, user in users.items():
        client = new_client()
        assert (await login(client, email=user.email)).status_code == 200
        clients[name] = client
    owner = clients["owner"]
    created = await owner.post(f"{PREFIX}/cases", json=CASE, headers=csrf(owner))
    assert created.status_code == 201, created.text
    case_id = uuid.UUID(created.json()["id"])
    added = await owner.put(
        f"{PREFIX}/cases/{case_id}/members",
        json={"email": users["editor"].email, "role": "editor"},
        headers=csrf(owner),
    )
    assert added.status_code == 201, added.text
    return World(infra, case_id, clients, users)


@pytest.fixture
async def hub(infra: Infra) -> AsyncIterator[LiveHub]:
    hub = LiveHub(infra.cache)
    yield hub
    await hub.aclose()


async def _next(stream: AsyncIterator[str]) -> str:
    return await asyncio.wait_for(anext(stream), 5.0)


async def _hints(inbox: Subscriber) -> list[dict[str, Any]]:
    await asyncio.wait_for(inbox.wake.wait(), 5.0)
    await asyncio.sleep(0.1)  # let the rest of a burst arrive
    return inbox.take()


async def test_who_may_open_the_stream(
    world: World, new_client: ClientFactory, db_app: FastAPI
) -> None:
    assert (await new_client().get(f"{PREFIX}/live")).status_code == 401
    outsider = world.clients["outsider"]
    refused = await outsider.get(f"{PREFIX}/live", params={"case": str(world.case_id)})
    assert refused.status_code == 404
    async with world.infra.sessionmaker() as db:
        denied = (
            (await db.execute(select(AuditEvent).where(AuditEvent.action == "authz.denied")))
            .scalars()
            .all()
        )
    assert [e.details["reason"] for e in denied] == ["not_a_member"]
    assert denied[0].details["path"].endswith("/live")

    # Too many tabs: refused before anything is streamed.
    owner = world.users["owner"]
    db_app.state.live_hub = LiveHub(world.infra.cache)
    db_app.state.live_hub._per_user[owner.id] = MAX_STREAMS_PER_USER
    try:
        full = await world.clients["owner"].get(f"{PREFIX}/live")
        assert full.status_code == 429
        assert "tabs" in full.json()["detail"]
    finally:
        db_app.state.live_hub = None


async def test_the_stream_says_who_is_here_and_what_changed(world: World, hub: LiveHub) -> None:
    owner, editor = await world.viewer("owner"), await world.viewer("editor")
    channels = frozenset({events.case_channel(world.case_id), events.user_channel(owner.user_id)})
    allowed = {"value": True}

    async def check() -> bool:
        return allowed["value"]

    async with hub.subscribe(owner.user_id, channels) as inbox:
        stream = live.event_stream(
            owner, inbox, world.infra.cache, check, check_seconds=0.6, batch_seconds=0.05
        )
        first = await _next(stream)
        assert first.startswith("retry: 5000\n\n")
        assert "event: ready" in first and "Olive Owner" in first

        # Someone else joins: everyone open on the case hears who is here.
        await presence.touch(
            world.infra.cache, world.case_id, "tab-2", editor.user_id, "Eddie Editor"
        )
        await events.case_changed(world.infra.cache, world.case_id, events.Kind.PRESENCE)
        joined = await _next(stream)
        assert "event: presence" in joined
        assert '"display_name":"Eddie Editor"' in joined and "Olive Owner" in joined

        by = editor.user_id
        await events.case_changed(world.infra.cache, world.case_id, events.Kind.GRAPH, by=by)
        await events.case_changed(
            world.infra.cache, world.case_id, events.Kind.COMMENTS, by=by, entity=KEY
        )
        await events.users_changed(world.infra.cache, {owner.user_id}, events.Kind.MENTIONS)
        text = ""
        while not all(f"event: {k}" in text for k in ("graph", "comments", "mentions")):
            text += await _next(stream)
        assert f'"by":"{by}"' in text and f'"entity":"{KEY}"' in text
        # Another case's hints never arrive here.
        await events.case_changed(world.infra.cache, uuid.uuid4(), events.Kind.GRAPH)

        # The periodic check keeps the stream alive while access lasts...
        keepalive = await _next(stream)
        assert ": keepalive" in keepalive and "event: graph" not in keepalive
        # ...and ends it, without a reconnect, once access is gone.
        allowed["value"] = False
        assert "event: end" in await _next(stream)
        with pytest.raises(StopAsyncIteration):
            await _next(stream)
    # Leaving takes this tab out of the case's presence.
    people = await presence.present(world.infra.cache, world.case_id)
    assert [p.display_name for p in people] == ["Eddie Editor"]


async def test_stale_presence_is_dropped(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = world.infra.cache
    await presence.touch(cache, world.case_id, "a", world.users["owner"].id, "Olive Owner")
    await presence.touch(cache, world.case_id, "b", world.users["owner"].id, "Olive Owner")
    assert [p.display_name for p in await presence.present(cache, world.case_id)] == ["Olive Owner"]
    later = time.time() + presence.STALE_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: later)
    assert await presence.present(cache, world.case_id) == []
    assert await cache.hlen(f"{presence.PRESENCE_PREFIX}{world.case_id}") == 0


async def test_access_is_checked_again(world: World) -> None:
    make_session = world.infra.sessionmaker
    editor = await world.viewer("editor")
    assert await live.still_allowed(make_session, editor)
    async with make_session() as db:
        await db.execute(
            delete(CaseMember).where(
                CaseMember.case_id == world.case_id, CaseMember.user_id == editor.user_id
            )
        )
        await db.commit()
    assert not await live.still_allowed(make_session, editor)
    # Without a case only the session matters; signing out ends it.
    personal = live.Viewer(editor.user_id, editor.display_name, editor.session_id, None)
    assert await live.still_allowed(make_session, personal)
    client = world.clients["editor"]
    assert (await client.post(f"{PREFIX}/auth/logout", headers=csrf(client))).status_code == 204
    assert not await live.still_allowed(make_session, personal)


async def test_comments_and_mentions_publish(world: World, hub: LiveHub) -> None:
    owner, editor = world.users["owner"], world.users["editor"]
    channels = frozenset({events.case_channel(world.case_id), events.user_channel(owner.id)})
    async with hub.subscribe(owner.id, channels) as inbox:
        client = world.clients["editor"]
        created = await client.post(
            f"{world.base}/comments",
            json={"entity_key": KEY, "body": "Over to @Olive Owner", "mentions": [str(owner.id)]},
            headers=csrf(client),
        )
        assert created.status_code == 201, created.text
        hints = await _hints(inbox)
        assert {"kind": "comments", "by": str(editor.id), "entity": KEY} in hints
        assert {"kind": "mentions", "by": None} in hints

        thread_id = created.json()["id"]
        resolved = await client.post(
            f"{world.base}/comment-threads/{thread_id}/resolve", headers=csrf(client)
        )
        assert resolved.status_code == 200
        assert await _hints(inbox) == [{"kind": "comments", "by": str(editor.id), "entity": KEY}]

        # Reading your mentions updates your other tabs.
        mine = world.clients["owner"]
        read = await mine.post(f"{PREFIX}/mentions/read", json={"all": True}, headers=csrf(mine))
        assert read.json() == {"unread": 0}
        assert await _hints(inbox) == [{"kind": "mentions", "by": None}]


@pytest.mark.graph
async def test_graph_changes_publish(world: World, hub: LiveHub) -> None:
    owner = world.users["owner"]
    async with hub.subscribe(owner.id, frozenset({events.case_channel(world.case_id)})) as inbox:
        client = world.clients["editor"]
        added = await client.post(
            f"{world.base}/entities",
            json={"type": "domain", "value": "example.org"},
            headers=csrf(client),
        )
        assert added.status_code == 201, added.text
        assert await _hints(inbox) == [{"kind": "graph", "by": str(world.users["editor"].id)}]
        removed = await client.delete(f"{world.base}/entities/{KEY}", headers=csrf(client))
        assert removed.status_code == 204
        kinds = {hint["kind"] for hint in await _hints(inbox)}
        assert kinds == {"graph", "comments"}
