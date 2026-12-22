"""OpenCTI servers and pushes against PostgreSQL: admin API, case API and the worker's runs."""

import hashlib
import json
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from neo4j.exceptions import DriverError
from pydantic import SecretStr
from sqlalchemy import select

from db_fixtures import RecordingJobQueue
from nightloom_api.ai.crypto import decrypt_server_key
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.config import Settings, get_settings
from nightloom_api.graph.repository import GraphCounts, GraphRepository
from nightloom_api.infra import Infra
from nightloom_api.infra.graph import get_graph_repository
from nightloom_api.opencti import service
from nightloom_api.opencti.models import OpenctiPush, OpenctiServer
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

SECRET_TEXT = "fedcba9876543210" * 4
SECRET = hashlib.sha256(SECRET_TEXT.encode()).digest()
KEY = "d7f8a3c2-1b4e-4f6a-9c8d-0e1f2a3b4c5d"
SERVERS = f"{PREFIX}/admin/opencti-servers"
CASE: dict[str, Any] = {
    "title": "Example exposure review",
    "purpose": "Map the public attack surface of example.org for its owner.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
REASON = "Sharing the findings with the owner's CTI team."


@pytest.fixture
def db_settings(db_settings: Settings) -> Settings:
    return db_settings.model_copy(update={"ai_secret": SecretStr(SECRET_TEXT)})


class Counts(GraphRepository):
    """Counts without Neo4j; reading the case fails (the worker's tests stub the event)."""

    entities = 3

    async def count_graph(self, case_id: uuid.UUID | str) -> GraphCounts:
        return GraphCounts(entities=self.entities, person_entities=1, relationships=2)

    def read(self, *args: Any, **kwargs: Any) -> Any:
        raise DriverError("unavailable")


@dataclass
class Opencti:
    """A fake OpenCTI server: remembers the bundles uploaded to its file import."""

    status: int | None = None
    uploads: list[bytes] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        assert request.url.path == "/graphql"
        if self.status is not None:
            return httpx.Response(self.status, json={})
        if request.headers["content-type"].startswith("application/json"):
            self.requests.append("test")
            return httpx.Response(
                200, json={"data": {"about": {"version": "6.9.4"}, "me": {"name": "nightloom"}}}
            )
        self.requests.append("upload")
        self.uploads.append(request.content)
        name = f"import/global/nightloom-{len(self.uploads)}.stix.json"
        return httpx.Response(200, json={"data": {"uploadImport": {"id": name, "name": name}}})

    def http(self, server: OpenctiServer, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


@dataclass
class World:
    infra: Infra
    settings: Settings
    queue: RecordingJobQueue
    case_id: uuid.UUID
    clients: dict[str, AsyncClient]

    @property
    def pushes(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}/opencti-pushes"

    async def add_server(self, **body: Any) -> dict[str, Any]:
        admin = self.clients["admin"]
        values = {
            "name": "Team OpenCTI",
            "url": "https://opencti.example.org/graphql",
            "api_key": KEY,
            **body,
        }
        response = await admin.post(SERVERS, json=values, headers=csrf(admin))
        assert response.status_code == 201, response.text
        created: dict[str, Any] = response.json()
        return created

    async def push(self, server_id: str, **body: Any) -> httpx.Response:
        owner = self.clients["owner"]
        return await owner.post(
            self.pushes, json={"server_id": server_id, **body}, headers=csrf(owner)
        )

    async def run(self, push_id: str, server: Opencti) -> str:
        return await service.run_push(
            self.infra.sessionmaker,
            Counts(self.infra.graph),
            self.settings,
            uuid.UUID(push_id),
            http=server.http,
        )

    async def events(self, action: str) -> list[AuditEvent]:
        async with self.infra.sessionmaker() as db:
            rows = await db.execute(
                select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
            )
            return list(rows.scalars())


@pytest.fixture
async def world(
    infra: Infra,
    db_app: FastAPI,
    db_settings: Settings,
    job_queue: RecordingJobQueue,
    make_user: UserFactory,
    new_client: ClientFactory,
) -> Any:
    users = {
        "admin": await make_user("root@example.org", Role.ADMIN),
        "owner": await make_user("owner@example.org", Role.ANALYST),
        "editor": await make_user("editor@example.org", Role.ANALYST),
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
    db_app.dependency_overrides[get_graph_repository] = lambda: Counts(infra.graph)
    yield World(infra, db_settings, job_queue, case_id, clients)
    db_app.dependency_overrides.pop(get_graph_repository, None)


@pytest.fixture
def event(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Stands in for the export: the worker's bundle, and what it was built with."""
    calls: list[dict[str, Any]] = []

    async def build(graph: GraphRepository, case: Any, **kwargs: Any) -> bytes:
        calls.append(kwargs)
        objects = [{"type": "domain-name", "value": "example.org"}, {"type": "report"}]
        return json.dumps(
            {"type": "bundle", "id": f"bundle--{case.id}", "objects": objects}
        ).encode()

    monkeypatch.setattr(service, "build_bundle", build)
    return calls


# --- servers -----------------------------------------------------------------------------------


async def test_admins_add_a_server_whose_key_stays_encrypted(world: World) -> None:
    body = await world.add_server(verify_tls=False)
    assert body["url"] == "https://opencti.example.org"
    assert body["key_hint"] == "d7f…4c5d" and KEY not in json.dumps(body)
    assert (body["test_status"], body["verify_tls"]) == ("testing", False)
    assert world.queue.opencti_tests == [uuid.UUID(body["id"])]
    async with world.infra.sessionmaker() as db:
        row = await db.get(OpenctiServer, uuid.UUID(body["id"]))
        assert row is not None
        assert KEY.encode() not in row.key_ciphertext
        assert (
            decrypt_server_key(SECRET, "opencti", row.id, row.key_nonce, row.key_ciphertext) == KEY
        )
    listed = (await world.clients["admin"].get(SERVERS)).json()
    assert listed["ready"] is True
    assert [item["name"] for item in listed["items"]] == ["Team OpenCTI"]
    (created,) = await world.events("opencti_server.create")
    assert created.details == {
        "name": "Team OpenCTI",
        "host": "opencti.example.org",
        "verify_tls": False,
    }
    assert KEY not in json.dumps(created.details)


async def test_only_admins_manage_servers(world: World) -> None:
    owner = world.clients["owner"]
    assert (await owner.get(SERVERS)).status_code == 403
    response = await owner.post(
        SERVERS,
        json={"name": "Mine", "url": "https://opencti.example.org", "api_key": KEY},
        headers=csrf(owner),
    )
    assert response.status_code == 403


async def test_servers_are_checked(world: World) -> None:
    admin = world.clients["admin"]
    await world.add_server()
    for body, code in (
        ({"name": "team opencti", "url": "https://other.example.org", "api_key": KEY}, 409),
        ({"name": "Plain", "url": "http://opencti.example.org", "api_key": KEY}, 422),
        ({"name": "Spaces", "url": "https://opencti.example.org", "api_key": "a b"}, 422),
    ):
        response = await admin.post(SERVERS, json=body, headers=csrf(admin))
        assert response.status_code == code, response.text


async def test_without_the_secret_no_server_is_added(
    world: World, db_app: FastAPI, db_settings: Settings
) -> None:
    db_app.dependency_overrides[get_settings] = lambda: db_settings.model_copy(
        update={"ai_secret": None}
    )
    admin = world.clients["admin"]
    try:
        assert (await admin.get(SERVERS)).json()["ready"] is False
        response = await admin.post(
            SERVERS,
            json={"name": "Team", "url": "https://opencti.example.org", "api_key": KEY},
            headers=csrf(admin),
        )
    finally:
        del db_app.dependency_overrides[get_settings]
    assert response.status_code == 409
    assert "NIGHTLOOM_AI_SECRET" in response.json()["detail"]


async def test_editing_testing_and_removing_a_server(world: World) -> None:
    admin = world.clients["admin"]
    body = await world.add_server()
    url = f"{SERVERS}/{body['id']}"
    renamed = await admin.patch(url, json={"name": "CERT OpenCTI"}, headers=csrf(admin))
    assert renamed.json()["name"] == "CERT OpenCTI"
    assert len(world.queue.opencti_tests) == 1
    rekeyed = await admin.patch(url, json={"api_key": "NewKey" + KEY[6:]}, headers=csrf(admin))
    assert rekeyed.json()["key_hint"] != body["key_hint"]
    assert len(world.queue.opencti_tests) == 2
    retested = await admin.post(f"{url}/test", headers=csrf(admin))
    assert (retested.status_code, retested.json()["test_status"]) == (202, "testing")
    (updated, rekey) = await world.events("opencti_server.update")
    assert (updated.details["changed"], rekey.details["changed"]) == (["name"], ["api_key"])
    assert (await admin.delete(url, headers=csrf(admin))).status_code == 204
    assert (await admin.delete(url, headers=csrf(admin))).status_code == 404
    assert len(await world.events("opencti_server.delete")) == 1


async def test_the_worker_records_a_connection_test(world: World) -> None:
    server_id = uuid.UUID((await world.add_server())["id"])
    opencti = Opencti()
    sessionmaker = world.infra.sessionmaker
    assert await service.run_test(sessionmaker, world.settings, server_id, opencti.http) == "ok"
    assert opencti.requests == ["test"]
    (item,) = (await world.clients["admin"].get(SERVERS)).json()["items"]
    assert (item["test_status"], item["version"], item["test_error"]) == ("ok", "6.9.4", None)
    opencti.status = 403
    assert await service.run_test(sessionmaker, world.settings, server_id, opencti.http) == "failed"
    (item,) = (await world.clients["admin"].get(SERVERS)).json()["items"]
    assert (item["test_status"], item["test_error"], item["version"]) == (
        "failed",
        "forbidden",
        "6.9.4",
    )


# --- pushes ------------------------------------------------------------------------------------


async def test_owners_push_and_the_worker_uploads_the_bundle(
    world: World, event: list[dict[str, Any]]
) -> None:
    server_id = (await world.add_server())["id"]
    listed = (await world.clients["owner"].get(world.pushes)).json()
    assert listed == {"items": [], "servers": [{"id": server_id, "name": "Team OpenCTI"}]}
    response = await world.push(server_id)
    assert response.status_code == 202, response.text
    push = response.json()
    assert (push["status"], push["server_name"], push["link"]) == ("queued", "Team OpenCTI", None)
    assert world.queue.opencti_pushes == [uuid.UUID(push["id"])]
    (audited,) = await world.events("case.push")
    assert audited.details == {
        "platform": "opencti",
        "server": "Team OpenCTI",
        "host": "opencti.example.org",
        "entities": 3,
        "relationships": 2,
        "include_person_data": False,
        "redacted_entities": 1,
    }

    opencti = Opencti()
    assert await world.run(push["id"], opencti) == "done"
    assert event[0]["include_person_data"] is False
    assert event[0]["pseudonyms"] == service.pseudonym_secret(
        SECRET, uuid.UUID(server_id), world.case_id
    )
    (done,) = (await world.clients["owner"].get(world.pushes)).json()["items"]
    assert (done["status"], done["objects"]) == ("done", 2)
    assert done["file_id"] == "import/global/nightloom-1.stix.json"
    assert done["link"] == "https://opencti.example.org/dashboard/data/import"
    assert str(world.case_id).encode() in opencti.uploads[0]
    # Running it again does nothing; a second push uploads the bundle again.
    assert await world.run(push["id"], opencti) == "skipped"
    again = (await world.push(server_id)).json()
    assert await world.run(again["id"], opencti) == "done"
    assert opencti.requests == ["upload", "upload"]


async def test_one_push_at_a_time(world: World) -> None:
    server_id = (await world.add_server())["id"]
    assert (await world.push(server_id)).status_code == 202
    busy = await world.push(server_id)
    assert busy.status_code == 409


async def test_who_may_push_and_what(world: World) -> None:
    server_id = (await world.add_server())["id"]
    editor = world.clients["editor"]
    assert (await editor.get(world.pushes)).status_code == 403
    response = await editor.post(world.pushes, json={"server_id": server_id}, headers=csrf(editor))
    assert response.status_code == 403
    no_reason = await world.push(server_id, include_person_data=True, reason="short")
    assert no_reason.status_code == 422
    unknown = await world.push(str(uuid.uuid4()))
    assert unknown.status_code == 422
    assert world.queue.opencti_pushes == []


async def test_person_data_needs_a_reason_and_is_audited(
    world: World, event: list[dict[str, Any]]
) -> None:
    server_id = (await world.add_server())["id"]
    response = await world.push(server_id, include_person_data=True, reason=f"  {REASON} ")
    assert response.status_code == 202, response.text
    (audited,) = await world.events("case.push")
    assert audited.details["include_person_data"] is True
    assert audited.details["reason"] == REASON
    assert "redacted_entities" not in audited.details
    assert await world.run(response.json()["id"], Opencti()) == "done"
    assert event[0]["include_person_data"] is True


async def test_too_big_a_case_is_refused(world: World) -> None:
    server_id = (await world.add_server())["id"]
    Counts.entities = 100_001
    try:
        response = await world.push(server_id)
    finally:
        Counts.entities = 3
    assert response.status_code == 413


async def test_failures_are_recorded_on_the_push(world: World, event: list[dict[str, Any]]) -> None:
    server_id = (await world.add_server())["id"]
    admin = world.clients["admin"]
    first = (await world.push(server_id)).json()
    assert await world.run(first["id"], Opencti(status=403)) == "failed"
    second = (await world.push(server_id)).json()
    assert (await admin.delete(f"{SERVERS}/{server_id}", headers=csrf(admin))).status_code == 204
    assert await world.run(second["id"], Opencti()) == "failed"
    items = (await world.clients["owner"].get(world.pushes)).json()["items"]
    assert [(item["error"], item["server_id"]) for item in items] == [
        ("server_removed", None),
        ("forbidden", None),
    ]
    assert {item["server_name"] for item in items} == {"Team OpenCTI"}


async def test_a_graph_that_is_down_fails_the_push(world: World) -> None:
    server_id = (await world.add_server())["id"]
    push = (await world.push(server_id)).json()
    assert await world.run(push["id"], Opencti()) == "failed"
    async with world.infra.sessionmaker() as db:
        row = await db.get(OpenctiPush, uuid.UUID(push["id"]))
        assert row is not None and row.error == "graph_unavailable"


async def test_a_push_the_worker_gave_up_on(world: World) -> None:
    server_id = (await world.add_server())["id"]
    push = (await world.push(server_id)).json()
    sessionmaker = world.infra.sessionmaker
    assert await service.fail_unfinished_push(sessionmaker, uuid.UUID(push["id"]), "timeout") == (
        "failed"
    )
    (item,) = (await world.clients["owner"].get(world.pushes)).json()["items"]
    assert (item["status"], item["error"]) == ("failed", "timeout")
