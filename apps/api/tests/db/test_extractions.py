"""Finding entities in pasted text, against PostgreSQL: rules at once, names queued for
the worker, private to the member, nothing added to the graph."""

import uuid
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from db_fixtures import RecordingJobQueue
from nightloom_api.ai import extraction, summary
from nightloom_api.ai.models import AiExtraction
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.config import Settings
from nightloom_api.extraction.rules import MAX_TEXT_CHARS
from nightloom_api.infra import Infra
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

SECRET_TEXT = "0123456789abcdef" * 4
KEY = "sk-live-0123456789abcdefghijklmnop"
LOCAL = "http://ollama:11434/v1"
CASE: dict[str, Any] = {
    "title": "Phishing report",
    "purpose": "Map a phishing campaign against our customers.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
TEXT = "বাংলাদেশ ব্যাংক জানিয়েছে, ফিশিং সাইট example[.]org থেকে admin@example.com এ মেইল যায়।"


@pytest.fixture
def db_settings(db_settings: Settings) -> Settings:
    return db_settings.model_copy(
        update={"ai_secret": SecretStr(SECRET_TEXT), "ai_local_urls": LOCAL}
    )


async def signed_in(new_client: ClientFactory, user: User) -> AsyncClient:
    client = new_client()
    assert (await login(client, email=user.email)).status_code == 200
    return client


class World:
    def __init__(self, owner: AsyncClient, case_id: uuid.UUID) -> None:
        self.owner = owner
        self.case_id = case_id
        self.url = f"{PREFIX}/cases/{case_id}/extractions"


@pytest.fixture
async def world(make_user: UserFactory, new_client: ClientFactory) -> World:
    owner = await signed_in(new_client, await make_user("ada@example.org", Role.ANALYST))
    response = await owner.post(f"{PREFIX}/cases", json=CASE, headers=csrf(owner))
    assert response.status_code == 201, response.text
    return World(owner, uuid.UUID(response.json()["id"]))


async def add_provider(client: AsyncClient, **body: Any) -> dict[str, Any]:
    payload = {"preset": "openai", "api_key": KEY, "model": "gpt-test", **body}
    response = await client.post(f"{PREFIX}/me/ai-providers", json=payload, headers=csrf(client))
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


async def post(client: AsyncClient, url: str, **body: Any) -> Any:
    return await client.post(url, json=body, headers=csrf(client))


async def test_rules_answer_at_once_without_ai(
    world: World, job_queue: RecordingJobQueue, infra: Infra
) -> None:
    response = await post(world.owner, world.url, text=TEXT)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["status"], body["use_ai"]) == ("done", False)
    assert [(f["type"], f["value"], f["source"]) for f in body["findings"]] == [
        ("domain", "example.org", "rules")
    ]
    # The case does not allow person entities: the email address is counted, not offered.
    assert body["person_skipped"] == 1
    assert job_queue.ai_extractions == []
    async with infra.sessionmaker() as db:
        row = await db.get(AiExtraction, uuid.UUID(body["id"]))
        assert row is not None
        assert row.source_text is None
        assert (
            await db.scalar(
                select(AuditEvent.id).where(AuditEvent.action == "ai_extraction.create")
            )
            is None
        )
    again = await world.owner.get(f"{world.url}/{body['id']}")
    assert again.json()["findings"] == body["findings"]


async def test_with_ai_the_text_waits_for_the_worker(
    world: World, job_queue: RecordingJobQueue, infra: Infra
) -> None:
    await add_provider(world.owner)
    response = await post(world.owner, world.url, text=TEXT, use_ai=True)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["status"], body["preset_title"], body["model"]) == ("queued", "OpenAI", "gpt-test")
    assert len(body["findings"]) == 1
    assert job_queue.ai_extractions == [uuid.UUID(body["id"])]
    async with infra.sessionmaker() as db:
        row = await db.get(AiExtraction, uuid.UUID(body["id"]))
        assert row is not None
        assert row.source_text == TEXT
        event = await db.scalar(
            select(AuditEvent).where(AuditEvent.action == "ai_extraction.create")
        )
    assert event is not None
    # Never the text.
    assert event.details == {
        "preset": "openai",
        "host": "api.openai.com",
        "model": "gpt-test",
        "local": False,
    }


async def test_long_texts_are_cut_for_the_model_and_refused_past_the_limit(
    world: World, infra: Infra
) -> None:
    await add_provider(world.owner)
    long = "example.org " * ((extraction.MAX_AI_CHARS // 12) + 10)
    body = (await post(world.owner, world.url, text=long, use_ai=True)).json()
    assert body["truncated"] is True
    async with infra.sessionmaker() as db:
        row = await db.get(AiExtraction, uuid.UUID(body["id"]))
        assert row is not None
        assert len(row.source_text or "") == extraction.MAX_AI_CHARS
    too_long = await post(world.owner, world.url, text="x" * (MAX_TEXT_CHARS + 1))
    assert too_long.status_code == 422
    assert (await post(world.owner, world.url, text="   ")).status_code == 422


async def test_ai_follows_the_provider_rules(world: World) -> None:
    response = await post(world.owner, world.url, text=TEXT, use_ai=True)
    assert (response.status_code, response.json()["detail"]) == (409, summary.NO_PROVIDER)
    await add_provider(world.owner)
    response = await world.owner.patch(
        f"{PREFIX}/cases/{world.case_id}",
        json={"ai_local_only": True},
        headers=csrf(world.owner),
    )
    assert response.status_code == 200
    response = await post(world.owner, world.url, text=TEXT, use_ai=True)
    assert (response.status_code, response.json()["detail"]) == (409, summary.LOCAL_ONLY)
    # The rules need no provider at all.
    assert (await post(world.owner, world.url, text=TEXT)).status_code == 201


async def test_extractions_are_private_and_for_editors(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    body = (await post(world.owner, world.url, text=TEXT)).json()
    for email, role in (("bo@example.org", "editor"), ("cy@example.org", "viewer")):
        await make_user(email, Role.ANALYST)
        response = await world.owner.put(
            f"{PREFIX}/cases/{world.case_id}/members",
            json={"email": email, "role": role},
            headers=csrf(world.owner),
        )
        assert response.status_code in {200, 201}
    editor = new_client()
    assert (await login(editor, email="bo@example.org")).status_code == 200
    viewer = new_client()
    assert (await login(viewer, email="cy@example.org")).status_code == 200
    assert (await editor.get(f"{world.url}/{body['id']}")).status_code == 404
    assert (await post(viewer, world.url, text=TEXT)).status_code == 403


async def test_a_member_keeps_their_newest_ten(world: World, infra: Infra) -> None:
    for n in range(12):
        assert (await post(world.owner, world.url, text=f"host{n}.example.org")).status_code == 201
    async with infra.sessionmaker() as db:
        count = len(list(await db.scalars(select(AiExtraction.id))))
    assert count == extraction.KEEP_PER_MEMBER


async def test_a_queue_failure_forgets_the_text(
    world: World, job_queue: RecordingJobQueue, infra: Infra
) -> None:
    await add_provider(world.owner)
    job_queue.fail = True
    body = (await post(world.owner, world.url, text=TEXT, use_ai=True)).json()
    assert body["status"] == "failed"
    async with infra.sessionmaker() as db:
        row = await db.get(AiExtraction, uuid.UUID(body["id"]))
        assert row is not None
        assert row.source_text is None
