"""AI case summaries against PostgreSQL: who may ask, with which provider, and what is kept."""

import uuid
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from db_fixtures import RecordingJobQueue
from nightloom_api.ai import summary
from nightloom_api.ai.models import AiSummary, AiUsage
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


@pytest.fixture
def db_settings(db_settings: Settings) -> Settings:
    return db_settings.model_copy(
        update={"ai_secret": SecretStr(SECRET_TEXT), "ai_local_urls": LOCAL}
    )


class World:
    def __init__(self, owner: AsyncClient, case_id: uuid.UUID) -> None:
        self.owner = owner
        self.case_id = case_id

    @property
    def url(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}/ai-summaries"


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


@pytest.fixture
async def world(make_user: UserFactory, new_client: ClientFactory) -> World:
    user = await make_user("ada@example.org", Role.ANALYST, display_name="Ada Analyst")
    owner = await signed_in(new_client, user)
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


async def ask(client: AsyncClient, url: str, **body: Any) -> Any:
    return await client.post(url, json=body, headers=csrf(client))


async def test_a_summary_is_queued_with_your_default_provider(
    world: World, job_queue: RecordingJobQueue, infra: Infra
) -> None:
    await add_provider(world.owner)
    response = await ask(world.owner, world.url)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert (body["preset"], body["preset_title"], body["model"], body["local"]) == (
        "openai",
        "OpenAI",
        "gpt-test",
        False,
    )
    assert body["requested_by_name"] == "Ada Analyst"
    assert job_queue.ai_summaries == [uuid.UUID(body["id"])]
    listed = (await world.owner.get(world.url)).json()["items"]
    assert [item["id"] for item in listed] == [body["id"]]
    async with infra.sessionmaker() as db:
        event = await db.scalar(select(AuditEvent).where(AuditEvent.action == "ai_summary.create"))
    assert event is not None
    assert event.case_id == world.case_id
    assert event.details == {
        "preset": "openai",
        "host": "api.openai.com",
        "model": "gpt-test",
        "local": False,
    }


async def test_one_summary_at_a_time_until_it_is_stale(
    world: World, job_queue: RecordingJobQueue, infra: Infra
) -> None:
    await add_provider(world.owner)
    first = (await ask(world.owner, world.url)).json()
    second = await ask(world.owner, world.url)
    assert second.status_code == 409
    assert second.json()["detail"] == summary.RUNNING
    async with infra.sessionmaker() as db:
        row = await db.get(AiSummary, uuid.UUID(first["id"]))
        assert row is not None
        row.created_at = clock.utcnow() - summary.STALE_AFTER - timedelta(seconds=1)
        await db.commit()
    listed = (await world.owner.get(world.url)).json()["items"]
    assert (listed[0]["status"], listed[0]["error"]) == ("failed", summary.STALE_TEXT)
    assert (await ask(world.owner, world.url)).status_code == 202
    async with infra.sessionmaker() as db:
        old = await db.get(AiSummary, uuid.UUID(first["id"]))
    assert old is not None
    assert (old.status, old.error) == ("failed", summary.STALE_TEXT)


async def test_a_case_keeps_its_newest_five(world: World, infra: Infra) -> None:
    await add_provider(world.owner)
    ids: list[str] = []
    for _ in range(7):
        response = await ask(world.owner, world.url)
        assert response.status_code == 202, response.text
        ids.append(response.json()["id"])
        async with infra.sessionmaker() as db:
            row = await db.get(AiSummary, uuid.UUID(ids[-1]))
            assert row is not None
            row.status = "done"
            await db.commit()
    listed = (await world.owner.get(world.url)).json()["items"]
    assert [item["id"] for item in listed] == list(reversed(ids[2:]))
    async with infra.sessionmaker() as db:
        count = len(list(await db.scalars(select(AiSummary.id))))
    assert count == summary.KEEP_PER_CASE


async def test_without_a_provider_or_a_model_it_says_what_to_do(world: World) -> None:
    response = await ask(world.owner, world.url)
    assert (response.status_code, response.json()["detail"]) == (409, summary.NO_PROVIDER)
    await add_provider(world.owner, model=None, label="Work")
    response = await ask(world.owner, world.url)
    assert response.status_code == 409
    assert response.json()["detail"].startswith("Choose a model for Work first")


async def test_a_local_only_case_takes_only_a_local_server(
    world: World, job_queue: RecordingJobQueue
) -> None:
    cloud = await add_provider(world.owner)
    response = await world.owner.patch(
        f"{PREFIX}/cases/{world.case_id}",
        json={"ai_local_only": True},
        headers=csrf(world.owner),
    )
    assert response.status_code == 200, response.text
    response = await ask(world.owner, world.url)
    assert (response.status_code, response.json()["detail"]) == (409, summary.LOCAL_ONLY)
    local = await add_provider(world.owner, preset="local", base_url=LOCAL, api_key=None)
    response = await ask(world.owner, world.url, provider_id=local["id"])
    assert response.status_code == 202, response.text
    assert response.json()["local"] is True
    assert cloud["is_default"] is True


async def test_only_your_own_providers(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    editor = await member(world, make_user, new_client, "bo@example.org", "editor")
    theirs = await add_provider(editor)
    response = await ask(world.owner, world.url, provider_id=theirs["id"])
    assert (response.status_code, response.json()["detail"]) == (422, "No such AI provider.")


async def test_viewers_read_but_do_not_ask(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    await add_provider(world.owner)
    assert (await ask(world.owner, world.url)).status_code == 202
    viewer = await member(world, make_user, new_client, "cy@example.org", "viewer")
    await add_provider(viewer)
    assert len((await viewer.get(world.url)).json()["items"]) == 1
    assert (await ask(viewer, world.url)).status_code == 403
    outsider = await signed_in(new_client, await make_user("di@example.org", Role.ANALYST))
    assert (await outsider.get(world.url)).status_code == 404


async def test_a_queue_failure_is_recorded(world: World, job_queue: RecordingJobQueue) -> None:
    await add_provider(world.owner)
    job_queue.fail = True
    response = await ask(world.owner, world.url)
    assert response.status_code == 202
    assert response.json()["status"] == "failed"
    assert "could not be handed to the worker" in response.json()["error"]


async def test_usage_is_private_and_grouped(
    world: World, infra: Infra, make_user: UserFactory, new_client: ClientFactory
) -> None:
    await add_provider(world.owner)
    async with infra.sessionmaker() as db:
        user_id = await db.scalar(select(User.id).where(User.email == "ada@example.org"))
        assert user_id is not None
        for tokens in (100, 250):
            db.add(
                AiUsage(
                    user_id=user_id,
                    case_id=world.case_id,
                    feature="case_summary",
                    preset="openai",
                    model="gpt-test",
                    input_tokens=tokens,
                    output_tokens=10,
                )
            )
        # Last month's is not counted.
        db.add(
            AiUsage(
                user_id=user_id,
                feature="case_summary",
                preset="openai",
                model="gpt-test",
                input_tokens=999,
                output_tokens=999,
                created_at=clock.utcnow().replace(day=1) - timedelta(days=2),
            )
        )
        await db.commit()
    body = (await world.owner.get(f"{PREFIX}/me/ai-usage")).json()
    assert body["items"] == [
        {
            "feature": "case_summary",
            "preset": "openai",
            "preset_title": "OpenAI",
            "model": "gpt-test",
            "requests": 2,
            "input_tokens": 350,
            "output_tokens": 20,
        }
    ]
    other = await signed_in(new_client, await make_user("ed@example.org", Role.ANALYST))
    assert (await other.get(f"{PREFIX}/me/ai-usage")).json()["items"] == []
