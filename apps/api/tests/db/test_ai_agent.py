"""The AI agent's API against PostgreSQL: private conversations, one question at a time,
proposals marked started or dismissed."""

import uuid
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from db_fixtures import RecordingJobQueue
from nightloom_api.ai import agent, summary
from nightloom_api.ai.models import AgentConversation, AgentMessage
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth import clock
from nightloom_api.auth.models import Role, User
from nightloom_api.config import Settings
from nightloom_api.infra import Infra
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

SECRET_TEXT = "0123456789abcdef" * 4
KEY = "sk-live-0123456789abcdefghijklmnop"
LOCAL = "http://ollama:11434/v1"
CASE: dict[str, Any] = {
    "title": "Example exposure review",
    "purpose": "Map the public attack surface of example.org for its owner.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
PROPOSAL = {
    "kind": "shuttle",
    "name": "dns",
    "title": "DNS records",
    "entities": ["domain:example.org"],
    "values": ["example.org"],
    "reason": "See where it points.",
    "status": "proposed",
}


@pytest.fixture
def db_settings(db_settings: Settings) -> Settings:
    return db_settings.model_copy(
        update={"ai_secret": SecretStr(SECRET_TEXT), "ai_local_urls": LOCAL}
    )


async def signed_in(new_client: ClientFactory, user: User) -> AsyncClient:
    client = new_client()
    assert (await login(client, email=user.email)).status_code == 200
    return client


async def add_provider(client: AsyncClient, **body: Any) -> dict[str, Any]:
    payload = {"preset": "openai", "api_key": KEY, "model": "gpt-test", **body}
    response = await client.post(f"{PREFIX}/me/ai-providers", json=payload, headers=csrf(client))
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


class World:
    def __init__(self, owner: AsyncClient, case_id: uuid.UUID) -> None:
        self.owner = owner
        self.case_id = case_id
        self.url = f"{PREFIX}/cases/{case_id}/agent/conversations"


@pytest.fixture
async def world(make_user: UserFactory, new_client: ClientFactory) -> World:
    owner = await signed_in(new_client, await make_user("ada@example.org", Role.ANALYST))
    response = await owner.post(f"{PREFIX}/cases", json=CASE, headers=csrf(owner))
    assert response.status_code == 201, response.text
    return World(owner, uuid.UUID(response.json()["id"]))


async def member(
    world: World, make_user: UserFactory, new_client: ClientFactory, email: str, role: str
) -> AsyncClient:
    user = await make_user(email, Role.ANALYST)
    response = await world.owner.put(
        f"{PREFIX}/cases/{world.case_id}/members",
        json={"email": email, "role": role},
        headers=csrf(world.owner),
    )
    assert response.status_code in {200, 201}, response.text
    return await signed_in(new_client, user)


async def post(client: AsyncClient, url: str, **body: Any) -> Any:
    return await client.post(url, json=body, headers=csrf(client))


async def answer(infra: Infra, message_id: str, **values: Any) -> None:
    async with infra.sessionmaker() as db:
        row = await db.get(AgentMessage, uuid.UUID(message_id))
        assert row is not None
        for name, value in {"status": "done", "content": "An answer.", **values}.items():
            setattr(row, name, value)
        await db.commit()


async def test_a_question_starts_a_private_conversation(
    world: World,
    job_queue: RecordingJobQueue,
    infra: Infra,
    make_user: UserFactory,
    new_client: ClientFactory,
) -> None:
    await add_provider(world.owner)
    response = await post(world.owner, world.url, question="  What hosts example.org?  ")
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["title"] == "What hosts example.org?"
    user_message, reply = body["messages"]
    assert (user_message["role"], user_message["content"]) == ("user", "What hosts example.org?")
    assert (reply["role"], reply["status"], reply["preset_title"], reply["model"]) == (
        "assistant",
        "queued",
        "OpenAI",
        "gpt-test",
    )
    assert job_queue.ai_agent == [uuid.UUID(reply["id"])]
    listed = (await world.owner.get(world.url)).json()["items"]
    assert [item["id"] for item in listed] == [body["id"]]
    # Another member sees neither the list nor the conversation.
    editor = await member(world, make_user, new_client, "bo@example.org", "editor")
    assert (await editor.get(world.url)).json()["items"] == []
    assert (await editor.get(f"{world.url}/{body['id']}")).status_code == 404
    assert (
        await post(editor, f"{world.url}/{body['id']}/messages", question="Hi")
    ).status_code == 404
    async with infra.sessionmaker() as db:
        event = await db.scalar(select(AuditEvent).where(AuditEvent.action == "ai_agent.ask"))
    assert event is not None
    assert event.case_id == world.case_id
    assert event.details == {
        "preset": "openai",
        "host": "api.openai.com",
        "model": "gpt-test",
        "local": False,
    }


async def test_one_question_at_a_time(world: World, infra: Infra) -> None:
    await add_provider(world.owner)
    body = (await post(world.owner, world.url, question="First?")).json()
    follow_up = f"{world.url}/{body['id']}/messages"
    refused = await post(world.owner, follow_up, question="Second?")
    assert (refused.status_code, refused.json()["detail"]) == (409, agent.PENDING)
    await answer(infra, body["messages"][1]["id"])
    response = await post(world.owner, follow_up, question="Second?")
    assert response.status_code == 202, response.text
    assert [m["content"] for m in response.json()["messages"]] == [
        "First?",
        "An answer.",
        "Second?",
        None,
    ]


async def test_a_lost_answer_is_failed_after_a_while(world: World, infra: Infra) -> None:
    await add_provider(world.owner)
    body = (await post(world.owner, world.url, question="First?")).json()
    async with infra.sessionmaker() as db:
        for row in await db.scalars(select(AgentMessage)):
            row.created_at = clock.utcnow() - agent.STALE_AFTER - timedelta(seconds=1)
        await db.commit()
    shown = (await world.owner.get(f"{world.url}/{body['id']}")).json()["messages"][1]
    assert shown["role"] == "assistant"
    assert (shown["status"], shown["error"]) == ("failed", agent.STALE_TEXT)
    response = await post(world.owner, f"{world.url}/{body['id']}/messages", question="Again?")
    assert response.status_code == 202


async def test_proposals_are_started_or_dismissed_once(world: World, infra: Infra) -> None:
    await add_provider(world.owner)
    body = (await post(world.owner, world.url, question="Next?")).json()
    message_id = body["messages"][1]["id"]
    await answer(infra, message_id, proposals=[PROPOSAL, {**PROPOSAL, "name": "rdap"}])
    url = f"{world.url}/{body['id']}/messages/{message_id}/proposals"
    response = await world.owner.patch(
        f"{url}/0", json={"status": "started"}, headers=csrf(world.owner)
    )
    assert response.status_code == 200, response.text
    assert [p["status"] for p in response.json()["proposals"]] == ["started", "proposed"]
    again = await world.owner.patch(
        f"{url}/0", json={"status": "dismissed"}, headers=csrf(world.owner)
    )
    assert again.status_code == 409
    dismissed = await world.owner.patch(
        f"{url}/1", json={"status": "dismissed"}, headers=csrf(world.owner)
    )
    assert [p["status"] for p in dismissed.json()["proposals"]] == ["started", "dismissed"]
    missing = await world.owner.patch(
        f"{url}/5", json={"status": "started"}, headers=csrf(world.owner)
    )
    assert missing.status_code == 404
    wrong = await world.owner.patch(
        f"{url}/1", json={"status": "proposed"}, headers=csrf(world.owner)
    )
    assert wrong.status_code == 422


async def test_rules_of_providers_and_cases(world: World) -> None:
    response = await post(world.owner, world.url, question="Hi")
    assert (response.status_code, response.json()["detail"]) == (409, summary.NO_PROVIDER)
    await add_provider(world.owner)
    response = await world.owner.patch(
        f"{PREFIX}/cases/{world.case_id}",
        json={"ai_local_only": True},
        headers=csrf(world.owner),
    )
    assert response.status_code == 200
    response = await post(world.owner, world.url, question="Hi")
    assert (response.status_code, response.json()["detail"]) == (409, summary.LOCAL_ONLY)
    local = await add_provider(world.owner, preset="local", base_url=LOCAL, api_key=None)
    response = await post(world.owner, world.url, question="Hi", provider_id=local["id"])
    assert response.status_code == 202
    assert response.json()["messages"][1]["local"] is True
    assert (await post(world.owner, world.url, question="")).status_code == 422
    too_long = "x" * (agent.MAX_QUESTION_CHARS + 1)
    assert (await post(world.owner, world.url, question=too_long)).status_code == 422


async def test_viewers_cannot_use_the_agent(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    viewer = await member(world, make_user, new_client, "cy@example.org", "viewer")
    await add_provider(viewer)
    assert (await viewer.get(world.url)).status_code == 403
    assert (await post(viewer, world.url, question="Hi")).status_code == 403


async def test_a_long_conversation_must_start_again(world: World, infra: Infra) -> None:
    await add_provider(world.owner)
    body = (await post(world.owner, world.url, question="First?")).json()
    async with infra.sessionmaker() as db:
        for _ in range(agent.MAX_MESSAGES - 2):
            db.add(
                AgentMessage(conversation_id=uuid.UUID(body["id"]), role="user", content="More?")
            )
        await db.commit()
    await answer(infra, body["messages"][1]["id"])
    response = await post(world.owner, f"{world.url}/{body['id']}/messages", question="Again?")
    assert (response.status_code, response.json()["detail"]) == (409, agent.LONG)


async def test_conversations_are_deleted_and_kept_to_twenty(world: World, infra: Infra) -> None:
    await add_provider(world.owner)
    first = (await post(world.owner, world.url, question="Q0")).json()["id"]
    for n in range(1, agent.KEEP_CONVERSATIONS + 1):
        assert (await post(world.owner, world.url, question=f"Q{n}")).status_code == 202
    async with infra.sessionmaker() as db:
        ids = list(await db.scalars(select(AgentConversation.id)))
    assert len(ids) == agent.KEEP_CONVERSATIONS
    assert uuid.UUID(first) not in ids
    second = str(ids[0])
    response = await world.owner.delete(f"{world.url}/{second}", headers=csrf(world.owner))
    assert response.status_code == 204
    assert (await world.owner.get(f"{world.url}/{second}")).status_code == 404


async def test_a_queue_failure_is_recorded(world: World, job_queue: RecordingJobQueue) -> None:
    await add_provider(world.owner)
    job_queue.fail = True
    response = await post(world.owner, world.url, question="Hi")
    assert response.status_code == 202
    reply = response.json()["messages"][1]
    assert reply["status"] == "failed"
    assert "could not be handed to the worker" in reply["error"]
