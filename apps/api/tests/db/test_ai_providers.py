"""Users' AI providers against PostgreSQL: the API, and the worker's test recorded back."""

import hashlib
import json
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from db_fixtures import RecordingJobQueue
from nightloom_api.ai import service
from nightloom_api.ai.crypto import decrypt_key
from nightloom_api.ai.models import AiProvider
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.config import Settings
from nightloom_api.infra import Infra
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

SECRET_TEXT = "0123456789abcdef" * 4
SECRET = hashlib.sha256(SECRET_TEXT.encode()).digest()
KEY = "sk-live-0123456789abcdefghijklmnop"
URL = f"{PREFIX}/me/ai-providers"
LOCAL = "http://ollama:11434/v1"


@pytest.fixture
def db_settings(db_settings: Settings) -> Settings:
    return db_settings.model_copy(
        update={
            "ai_secret": SecretStr(SECRET_TEXT),
            "ai_local_urls": LOCAL,
        }
    )


async def signed_in(new_client: ClientFactory, user: User) -> AsyncClient:
    client = new_client()
    assert (await login(client, email=user.email)).status_code == 200
    return client


@pytest.fixture
async def ada(make_user: UserFactory, new_client: ClientFactory) -> AsyncClient:
    user = await make_user("ada@example.org", Role.ANALYST)
    return await signed_in(new_client, user)


async def add(client: AsyncClient, **body: Any) -> dict[str, Any]:
    response = await client.post(
        URL, json={"preset": "openai", "api_key": KEY, **body}, headers=csrf(client)
    )
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


async def test_presets_list_the_providers_and_local_servers(ada: AsyncClient) -> None:
    body = (await ada.get(f"{URL}/presets")).json()
    assert body["enabled"] is True
    assert body["local_urls"] == [LOCAL]
    slugs = [item["slug"] for item in body["items"]]
    assert slugs[:2] == ["openai", "anthropic"]
    assert {"custom", "local"} <= set(slugs)


async def test_a_key_goes_in_encrypted_and_never_comes_out(ada: AsyncClient, infra: Infra) -> None:
    body = await add(ada, label="  Work  ")
    assert body["label"] == "Work"
    assert body["key_hint"] == "sk-…mnop"
    assert (body["is_default"], body["test_status"], body["models"]) == (True, "untested", [])
    assert body["base_url"] == "https://api.openai.com/v1"
    listed = (await ada.get(URL)).text
    assert KEY not in listed
    assert KEY not in json.dumps(body)

    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, uuid.UUID(body["id"]))
        assert row is not None and row.key_ciphertext is not None and row.key_nonce is not None
        assert KEY.encode() not in row.key_ciphertext
        assert decrypt_key(SECRET, row.user_id, row.id, row.key_nonce, row.key_ciphertext) == KEY
        events = list(await db.scalars(select(AuditEvent).order_by(AuditEvent.id)))
    created = [event for event in events if event.action == "ai_provider.create"]
    assert created[0].details == {
        "preset": "openai",
        "label": "Work",
        "host": "api.openai.com",
        "model": None,
    }
    for event in events:
        assert KEY not in json.dumps(event.details)
        assert "mnop" not in json.dumps(event.details)


async def test_refusals(ada: AsyncClient) -> None:
    async def refused(body: dict[str, Any]) -> tuple[int, str]:
        response = await ada.post(URL, json=body, headers=csrf(ada))
        return response.status_code, response.json()["detail"]

    assert await refused({"preset": "nope"}) == (422, "Unknown provider.")
    assert await refused({"preset": "anthropic"}) == (422, "Anthropic needs an API key.")
    status, detail = await refused({"preset": "local", "base_url": "http://postgres:5432"})
    assert status == 422 and LOCAL in detail
    status, detail = await refused(
        {"preset": "custom", "base_url": "https://10.1.2.3/v1", "api_key": KEY}
    )
    assert status == 422 and "public address" in detail
    # Unknown fields are refused, not ignored.
    response = await ada.post(URL, json={"preset": "openai", "key": KEY}, headers=csrf(ada))
    assert response.status_code == 422
    assert KEY not in response.text


async def test_a_local_server_needs_no_key(ada: AsyncClient) -> None:
    body = await add(ada, preset="local", base_url="http://Ollama:11434/v1/", api_key=None)
    assert (body["local"], body["key_hint"], body["base_url"]) == (True, None, LOCAL)


async def test_without_the_secret_nothing_can_be_added(
    db_app: FastAPI, ada: AsyncClient, db_settings: Settings
) -> None:
    from nightloom_api.config import get_settings

    db_app.dependency_overrides[get_settings] = lambda: db_settings.model_copy(
        update={"ai_secret": None}
    )
    try:
        assert (await ada.get(f"{URL}/presets")).json()["enabled"] is False
        response = await ada.post(URL, json={"preset": "openai", "api_key": KEY}, headers=csrf(ada))
        assert response.status_code == 503
        assert "NIGHTLOOM_AI_SECRET" in response.json()["detail"]
    finally:
        del db_app.dependency_overrides[get_settings]


async def test_at_most_ten(ada: AsyncClient) -> None:
    for index in range(service.MAX_PROVIDERS_PER_USER):
        await add(ada, label=f"Key {index}")
    response = await ada.post(URL, json={"preset": "openai", "api_key": KEY}, headers=csrf(ada))
    assert response.status_code == 409


async def test_one_default_moving_on_change_and_removal(ada: AsyncClient) -> None:
    first = await add(ada, label="First")
    second = await add(ada, label="Second", preset="anthropic")
    assert (first["is_default"], second["is_default"]) == (True, False)
    changed = await ada.patch(f"{URL}/{second['id']}", json={"is_default": True}, headers=csrf(ada))
    assert changed.json()["is_default"] is True
    defaults = {item["label"]: item["is_default"] for item in (await ada.get(URL)).json()["items"]}
    assert defaults == {"First": False, "Second": True}
    refused = await ada.patch(
        f"{URL}/{second['id']}", json={"is_default": False}, headers=csrf(ada)
    )
    assert refused.status_code == 422
    removed = await ada.delete(f"{URL}/{second['id']}", headers=csrf(ada))
    assert removed.status_code == 204
    items = (await ada.get(URL)).json()["items"]
    assert [(item["label"], item["is_default"]) for item in items] == [("First", True)]


async def test_a_new_key_must_be_tested_again(ada: AsyncClient, infra: Infra) -> None:
    body = await add(ada)
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, uuid.UUID(body["id"]))
        assert row is not None
        row.test_status = "testing"
        await service.record_test(db, row, models=["gpt-a", "gpt-b"], message=None)
        await db.commit()
    picked = await ada.patch(
        f"{URL}/{body['id']}", json={"model": "gpt-b", "label": "Main"}, headers=csrf(ada)
    )
    assert (picked.json()["model"], picked.json()["test_status"]) == ("gpt-b", "ok")
    replaced = await ada.patch(
        f"{URL}/{body['id']}", json={"api_key": "sk-new-key-0000000000wxyz"}, headers=csrf(ada)
    )
    out = replaced.json()
    assert (out["key_hint"], out["test_status"], out["models"]) == ("sk-…wxyz", "untested", [])
    assert out["model"] == "gpt-b"


async def test_nobody_else_sees_or_changes_them(
    ada: AsyncClient, make_user: UserFactory, new_client: ClientFactory
) -> None:
    body = await add(ada)
    admin = await signed_in(new_client, await make_user("root@example.org", Role.ADMIN))
    assert (await admin.get(URL)).json()["items"] == []
    for response in (
        await admin.patch(f"{URL}/{body['id']}", json={"label": "Mine"}, headers=csrf(admin)),
        await admin.delete(f"{URL}/{body['id']}", headers=csrf(admin)),
        await admin.post(f"{URL}/{body['id']}/test", headers=csrf(admin)),
    ):
        assert response.status_code == 404


async def test_testing_queues_the_worker(ada: AsyncClient, job_queue: RecordingJobQueue) -> None:
    body = await add(ada)
    response = await ada.post(f"{URL}/{body['id']}/test", headers=csrf(ada))
    assert response.status_code == 202
    assert response.json()["test_status"] == "testing"
    assert job_queue.ai_tests == [uuid.UUID(body["id"])]
    again = await ada.post(f"{URL}/{body['id']}/test", headers=csrf(ada))
    assert again.status_code == 409


async def test_a_test_that_cannot_be_queued_says_so(
    ada: AsyncClient, job_queue: RecordingJobQueue
) -> None:
    body = await add(ada)
    job_queue.fail = True
    response = await ada.post(f"{URL}/{body['id']}/test", headers=csrf(ada))
    assert response.status_code == 202
    assert response.json()["test_status"] == "failed"
    assert "could not be handed to the worker" in response.json()["test_message"]


async def test_the_test_outcome_is_audited_without_the_key(ada: AsyncClient, infra: Infra) -> None:
    body = await add(ada)
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, uuid.UUID(body["id"]))
        assert row is not None
        row.test_status = "testing"
        await service.record_test(db, row, models=None, message="The provider refused the key.")
        await db.commit()
        event = await db.scalar(select(AuditEvent).where(AuditEvent.action == "ai_provider.test"))
    assert event is not None
    assert (event.outcome, event.actor_label) == ("failure", "system:ai-test")
    assert event.details["error"] == "The provider refused the key."
    out = (await ada.get(URL)).json()["items"][0]
    assert (out["test_status"], out["test_message"]) == ("failed", "The provider refused the key.")


async def test_owners_set_a_case_to_local_models_only(
    make_user: UserFactory, new_client: ClientFactory
) -> None:
    owner = await signed_in(new_client, await make_user("owner@example.org", Role.ANALYST))
    editor_user = await make_user("editor@example.org", Role.ANALYST)
    editor = await signed_in(new_client, editor_user)
    case = await owner.post(
        f"{PREFIX}/cases",
        json={
            "title": "Example review",
            "purpose": "Review example.org, which we own.",
            "legal_basis": "owned_assets",
            "ethics_acknowledged": True,
        },
        headers=csrf(owner),
    )
    case_id = case.json()["id"]
    assert case.json()["ai_local_only"] is False
    await owner.put(
        f"{PREFIX}/cases/{case_id}/members",
        json={"email": editor_user.email, "role": "editor"},
        headers=csrf(owner),
    )
    denied = await editor.patch(
        f"{PREFIX}/cases/{case_id}", json={"ai_local_only": True}, headers=csrf(editor)
    )
    assert denied.status_code == 403
    allowed = await owner.patch(
        f"{PREFIX}/cases/{case_id}", json={"ai_local_only": True}, headers=csrf(owner)
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["ai_local_only"] is True
