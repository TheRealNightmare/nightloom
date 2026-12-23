"""Comments on entities and the mentions inbox, against PostgreSQL."""

import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.comments import service
from nightloom_api.comments.models import CommentThread
from nightloom_api.infra import Infra
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

KEY = "domain:example.org"
OTHER = "domain:example.net"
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

    async def comment(self, who: str, body: str, **extra: Any) -> Any:
        client = self.clients[who]
        response = await client.post(
            f"{self.base}/comments",
            json={"entity_key": KEY, "body": body, **extra},
            headers=csrf(client),
        )
        return response

    async def threads(self, who: str, key: str = KEY) -> dict[str, Any]:
        response = await self.clients[who].get(f"{self.base}/comments", params={"entity_key": key})
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    async def events(self, action: str) -> list[AuditEvent]:
        async with self.infra.sessionmaker() as db:
            rows = await db.execute(
                select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
            )
            return list(rows.scalars())

    def id(self, who: str) -> str:
        return str(self.users[who].id)


@pytest.fixture
async def world(infra: Infra, make_user: UserFactory, new_client: ClientFactory) -> World:
    users = {
        "owner": await make_user("owner@example.org", Role.ANALYST, display_name="Olive Owner"),
        "editor": await make_user("editor@example.org", Role.ANALYST, display_name="Eddie Editor"),
        "viewer": await make_user("viewer@example.org", Role.ANALYST, display_name="Vera Viewer"),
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
    for name, role in (("editor", "editor"), ("viewer", "viewer")):
        added = await owner.put(
            f"{PREFIX}/cases/{case_id}/members",
            json={"email": users[name].email, "role": role},
            headers=csrf(owner),
        )
        assert added.status_code == 201, added.text
    return World(infra, case_id, clients, users)


async def test_a_thread_with_a_reply_and_mentions(world: World) -> None:
    created = await world.comment(
        "editor",
        "  Is this the old staging host? @Olive Owner  ",
        mentions=[world.id("owner"), world.id("editor")],
    )
    assert created.status_code == 201, created.text
    thread = created.json()
    assert (thread["entity_key"], thread["resolved"]) == (KEY, False)
    (first,) = thread["comments"]
    assert first["body"] == "Is this the old staging host? @Olive Owner"
    assert first["author_name"] == "Eddie Editor"
    # The author is never notified of their own comment.
    assert [m["display_name"] for m in first["mentions"]] == ["Olive Owner"]

    reply = await world.comment("owner", "Yes, retired in 2024.", thread_id=thread["id"])
    assert reply.status_code == 201
    assert [c["body"] for c in reply.json()["comments"]] == [
        "Is this the old staging host? @Olive Owner",
        "Yes, retired in 2024.",
    ]

    listed = await world.threads("viewer")
    assert (listed["can_comment"], listed["can_moderate"]) == (False, False)
    owner_view = await world.threads("owner")
    assert (owner_view["can_comment"], owner_view["can_moderate"]) == (True, True)
    assert [t["id"] for t in listed["threads"]] == [thread["id"]]
    assert [m["display_name"] for m in listed["members"]] == [
        "Eddie Editor",
        "Olive Owner",
        "Vera Viewer",
    ]
    assert (await world.threads("viewer", OTHER))["threads"] == []
    counts = (await world.clients["viewer"].get(f"{world.base}/comments/open")).json()
    assert counts == {"counts": {KEY: 1}}

    created_events = await world.events("comment.create")
    assert [e.details for e in created_events] == [
        {"thread": thread["id"], "reply": False, "mentions": 1},
        {"thread": thread["id"], "reply": True, "mentions": 0},
    ]
    assert all("staging" not in str(e.details) for e in created_events)


async def test_who_may_comment(world: World) -> None:
    viewer = await world.comment("viewer", "I can't write here.")
    assert viewer.status_code == 403
    outsider = await world.comment("outsider", "Nor here.")
    assert outsider.status_code == 404
    assert (
        await world.clients["outsider"].get(f"{world.base}/comments", params={"entity_key": KEY})
    ).status_code == 404
    for body, extra, code in (
        ("   ", {}, 422),
        ("x" * 4001, {}, 422),
        ("bell\x07", {}, 422),
        ("hello", {"mentions": [world.id("outsider")]}, 422),
        ("hello", {"entity_key": "not a key"}, 422),
        ("hello", {"thread_id": str(uuid.uuid4())}, 404),
    ):
        response = await world.comment("editor", body, **extra)
        assert response.status_code == code, (body, extra, response.text)


async def test_editing_deleting_and_resolving(world: World) -> None:
    thread = (await world.comment("editor", "First take.")).json()
    comment_id = thread["comments"][0]["id"]
    url = f"{world.base}/comments/{comment_id}"
    owner, editor = world.clients["owner"], world.clients["editor"]

    refused = await owner.patch(url, json={"body": "Not mine."}, headers=csrf(owner))
    assert refused.status_code == 403
    edited = await editor.patch(
        url,
        json={"body": "Second take, @Vera Viewer", "mentions": [world.id("viewer")]},
        headers=csrf(editor),
    )
    assert edited.status_code == 200
    (comment,) = edited.json()["comments"]
    assert comment["body"] == "Second take, @Vera Viewer"
    assert comment["edited_at"] is not None
    assert [m["display_name"] for m in comment["mentions"]] == ["Vera Viewer"]

    resolve = await editor.post(
        f"{world.base}/comment-threads/{thread['id']}/resolve", headers=csrf(editor)
    )
    assert resolve.json()["resolved"] is True
    assert resolve.json()["resolved_by_name"] == "Eddie Editor"
    assert (await owner.get(f"{world.base}/comments/open")).json() == {"counts": {}}
    # A reply reopens it.
    reopened = await world.comment("owner", "One more thing.", thread_id=thread["id"])
    assert reopened.json()["resolved"] is False

    # Owners can delete anyone's comment; a placeholder stays.
    deleted = await owner.delete(url, headers=csrf(owner))
    assert deleted.status_code == 204
    after = (await world.threads("editor"))["threads"][0]["comments"]
    assert (after[0]["deleted"], after[0]["body"], after[0]["mentions"]) == (True, "", [])
    assert (await owner.delete(url, headers=csrf(owner))).status_code == 404
    # Editors can't delete others'.
    other = after[1]["id"]
    refused = await editor.delete(f"{world.base}/comments/{other}", headers=csrf(editor))
    assert refused.status_code == 403
    assert [e.details["own"] for e in await world.events("comment.delete")] == [False]
    assert len(await world.events("comment_thread.resolve")) == 1


async def test_a_closed_case_takes_no_comments(world: World) -> None:
    thread = (await world.comment("editor", "Before closing.")).json()
    owner = world.clients["owner"]
    closed = await owner.patch(world.base, json={"status": "closed"}, headers=csrf(owner))
    assert closed.status_code == 200, closed.text
    assert (await world.comment("editor", "After closing.")).status_code == 409
    resolve = await owner.post(
        f"{world.base}/comment-threads/{thread['id']}/resolve", headers=csrf(owner)
    )
    assert resolve.status_code == 409
    assert len((await world.threads("viewer"))["threads"]) == 1


async def test_the_mentions_inbox(world: World) -> None:
    await world.comment(
        "editor",
        "Have a look, @Vera Viewer and @Olive Owner.",
        mentions=[world.id("viewer"), world.id("owner")],
    )
    viewer = world.clients["viewer"]
    assert (await viewer.get(f"{PREFIX}/mentions/count")).json() == {"unread": 1}
    listed = (await viewer.get(f"{PREFIX}/mentions")).json()
    (item,) = listed["items"]
    assert (item["case_title"], item["entity_key"], item["author_name"]) == (
        "Example exposure review",
        KEY,
        "Eddie Editor",
    )
    assert item["excerpt"] == "Have a look, @Vera Viewer and @Olive Owner."
    assert item["read_at"] is None
    marked = await viewer.post(
        f"{PREFIX}/mentions/read", json={"ids": [item["id"]]}, headers=csrf(viewer)
    )
    assert marked.json() == {"unread": 0}
    assert (await viewer.get(f"{PREFIX}/mentions", params={"unread": "true"})).json()["items"] == []
    assert len((await viewer.get(f"{PREFIX}/mentions")).json()["items"]) == 1

    owner = world.clients["owner"]
    assert (
        await owner.post(f"{PREFIX}/mentions/read", json={"all": True}, headers=csrf(owner))
    ).json() == {"unread": 0}
    # Removed from the case: the mention leaves the inbox.
    await world.comment("editor", "Again, @Vera Viewer.", mentions=[world.id("viewer")])
    assert (await viewer.get(f"{PREFIX}/mentions/count")).json() == {"unread": 1}
    removed = await owner.delete(f"{world.base}/members/{world.id('viewer')}", headers=csrf(owner))
    assert removed.status_code == 204, removed.text
    assert (await viewer.get(f"{PREFIX}/mentions/count")).json() == {"unread": 0}
    assert (await viewer.get(f"{PREFIX}/mentions")).json()["items"] == []


async def test_deleting_a_comment_takes_its_mentions_out_of_the_inbox(world: World) -> None:
    thread = (
        await world.comment("editor", "@Vera Viewer see this", mentions=[world.id("viewer")])
    ).json()
    editor = world.clients["editor"]
    comment_id = thread["comments"][0]["id"]
    await editor.delete(f"{world.base}/comments/{comment_id}", headers=csrf(editor))
    assert (await world.clients["viewer"].get(f"{PREFIX}/mentions/count")).json() == {"unread": 0}


async def test_an_entitys_threads_go_with_it(world: World) -> None:
    await world.comment("editor", "About to go.")
    other = await world.clients["editor"].post(
        f"{world.base}/comments",
        json={"entity_key": OTHER, "body": "Stays."},
        headers=csrf(world.clients["editor"]),
    )
    assert other.status_code == 201
    async with world.infra.sessionmaker() as db:
        await service.forget_entity(db, world.case_id, KEY)
        await db.commit()
        keys = (await db.execute(select(CommentThread.entity_key))).scalars().all()
    assert keys == [OTHER]


def test_bodies_are_cleaned() -> None:
    assert service.clean_body(" a\r\nb \n") == "a\nb"
    assert service.clean_body("tab\there") == "tab\there"
    with pytest.raises(service.CommentError):
        service.clean_body("\n\n")
