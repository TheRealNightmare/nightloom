"""Importing STIX bundles: upload and review against PostgreSQL; adding needs the graph."""

import json
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.changes.models import GraphChange
from nightloom_api.imports import service
from nightloom_api.imports.models import StixImport
from nightloom_api.infra import Infra
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

CASE: dict[str, Any] = {
    "title": "Phishing kit tracking",
    "purpose": "Map a phishing campaign against our customers.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
PERSON_CASE: dict[str, Any] = {
    **CASE,
    "allow_person_entities": True,
    "person_entities_reason": "The owner asked us to check what their staff expose publicly.",
}
BUNDLE = json.dumps(
    {
        "type": "bundle",
        "id": "bundle--1",
        "objects": [
            {
                "type": "domain-name",
                "id": "domain-name--1",
                "value": "examp1e.org",
                "resolves_to_refs": ["ipv4-addr--1"],
            },
            {"type": "ipv4-addr", "id": "ipv4-addr--1", "value": "192.0.2.10"},
            {"type": "email-addr", "id": "email-addr--1", "value": "alice@example.net"},
            {"type": "malware", "id": "malware--1", "name": "Kit", "is_family": True},
            {
                "type": "indicator",
                "id": "indicator--1",
                "name": "Login page",
                "pattern": "[url:value = 'https://examp1e.org/login']",
                "pattern_type": "stix",
            },
        ],
    }
).encode()


async def signed_in(new_client: ClientFactory, user: User) -> AsyncClient:
    client = new_client()
    assert (await login(client, email=user.email)).status_code == 200
    return client


class World:
    def __init__(self, owner: AsyncClient, case_id: uuid.UUID) -> None:
        self.owner = owner
        self.case_id = case_id
        self.url = f"{PREFIX}/cases/{case_id}/stix-imports"


async def make_world(
    make_user: UserFactory, new_client: ClientFactory, case: dict[str, Any], email: str
) -> World:
    owner = await signed_in(new_client, await make_user(email, Role.ANALYST))
    response = await owner.post(f"{PREFIX}/cases", json=case, headers=csrf(owner))
    assert response.status_code == 201, response.text
    return World(owner, uuid.UUID(response.json()["id"]))


@pytest.fixture
async def world(make_user: UserFactory, new_client: ClientFactory) -> World:
    return await make_world(make_user, new_client, CASE, "ada@example.org")


async def upload(
    client: AsyncClient, world: World, data: bytes = BUNDLE, name: str = "opencti.json"
) -> Any:
    return await client.post(
        world.url,
        params={"filename": name},
        content=data,
        headers={**csrf(client), "Content-Type": "application/json"},
    )


async def test_upload_shows_what_the_bundle_holds_and_adds_nothing(
    world: World, infra: Infra
) -> None:
    response = await upload(world.owner, world, name="C:\\Users\\ada\\opencti.json")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "opencti.json"
    assert body["applied_at"] is None
    assert [(e["key"], e["admiralty"], e["person"]) for e in body["entities"]] == [
        ("domain:examp1e.org", "F6", False),
        ("ip_address:192.0.2.10", "F6", False),
        ("url:https://examp1e.org/login", "F6", False),
    ]
    assert body["relationships"] == [
        {
            "type": "RESOLVES_TO",
            "source_key": "domain:examp1e.org",
            "target_key": "ip_address:192.0.2.10",
        }
    ]
    assert body["summary"] == {
        "skipped": {"malware": 1},
        "unreadable": 0,
        "person_skipped": 1,
        "redacted": 0,
        "truncated": False,
    }
    again = await world.owner.get(f"{world.url}/{body['id']}")
    assert again.json() == body
    async with infra.sessionmaker() as db:
        assert await db.scalar(select(GraphChange.id)) is None
        assert (
            await db.scalar(select(AuditEvent.id).where(AuditEvent.action == "case.import")) is None
        )


async def test_person_data_is_offered_where_the_case_allows_it(
    make_user: UserFactory, new_client: ClientFactory
) -> None:
    world = await make_world(make_user, new_client, PERSON_CASE, "bea@example.org")
    body = (await upload(world.owner, world)).json()
    email = next(e for e in body["entities"] if e["type"] == "email")
    assert email["person"] is True and body["summary"]["person_skipped"] == 0


@pytest.mark.parametrize(
    ("data", "status", "message"),
    [
        (b"not json", 422, "This file is not JSON."),
        (b'{"type": "report"}', 422, "This is not a STIX bundle: it has no “type”: “bundle”."),
    ],
)
async def test_what_is_not_a_bundle_is_refused(
    world: World, data: bytes, status: int, message: str
) -> None:
    response = await upload(world.owner, world, data)
    assert response.status_code == status
    assert response.json()["detail"] == message


async def test_too_large(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    from nightloom_api.imports import stix

    monkeypatch.setattr(stix, "MAX_BUNDLE_BYTES", 100)
    assert (await upload(world.owner, world)).status_code == 413


async def test_imports_are_private_and_need_an_editor(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    body = (await upload(world.owner, world)).json()
    for email, role in (("eve@example.org", "editor"), ("vic@example.org", "viewer")):
        await make_user(email, Role.ANALYST)
        added = await world.owner.put(
            f"{PREFIX}/cases/{world.case_id}/members",
            json={"email": email, "role": role},
            headers=csrf(world.owner),
        )
        assert added.status_code in {200, 201}
        client = new_client()
        assert (await login(client, email=email)).status_code == 200
        expected = 404 if role == "editor" else 403
        assert (await client.get(f"{world.url}/{body['id']}")).status_code == expected
        if role == "viewer":
            assert (await upload(client, world)).status_code == 403


async def test_only_the_latest_imports_are_kept(world: World, infra: Infra) -> None:
    for _ in range(service.KEEP + 2):
        assert (await upload(world.owner, world)).status_code == 201
    async with infra.sessionmaker() as db:
        assert len(list(await db.scalars(select(StixImport.id)))) == service.KEEP


async def test_closed_cases_import_nothing(world: World) -> None:
    closed = await world.owner.patch(
        f"{PREFIX}/cases/{world.case_id}", json={"status": "closed"}, headers=csrf(world.owner)
    )
    assert closed.status_code == 200, closed.text
    assert (await upload(world.owner, world)).status_code == 409


async def test_unknown_keys_are_refused(world: World) -> None:
    body = (await upload(world.owner, world)).json()
    response = await world.owner.post(
        f"{world.url}/{body['id']}/apply",
        json={"keys": ["domain:not-in-it.example"]},
        headers=csrf(world.owner),
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Some of the chosen entities are not in this import."


# --- adding (needs Neo4j) ---------------------------------------------------------------


@pytest.mark.graph
async def test_adding_the_ticked_entities_and_their_relationships(
    world: World, infra: Infra
) -> None:
    body = (await upload(world.owner, world)).json()
    apply_url = f"{world.url}/{body['id']}/apply"
    response = await world.owner.post(
        apply_url,
        json={"keys": ["domain:examp1e.org", "ip_address:192.0.2.10"]},
        headers=csrf(world.owner),
    )
    assert response.status_code == 200, response.text
    applied = response.json()
    assert (applied["entities_added"], applied["relationships_added"]) == (2, 1)
    assert applied["applied_at"] is not None

    graph = (await world.owner.get(f"{PREFIX}/cases/{world.case_id}/graph")).json()
    nodes = {node["key"]: node for node in graph["nodes"]}
    assert set(nodes) == {"domain:examp1e.org", "ip_address:192.0.2.10"}
    detail = (
        await world.owner.get(f"{PREFIX}/cases/{world.case_id}/entities/domain:examp1e.org")
    ).json()
    assert detail["provenance"]["sources"] == ["import:stix"]
    assert detail["provenance"]["admiralty"] == "F6"
    assert detail["provenance"]["note"] == "Imported from opencti.json"
    assert [edge["type"] for edge in graph["edges"]] == ["RESOLVES_TO"]

    # Added once.
    again = await world.owner.post(
        apply_url, json={"keys": ["url:https://examp1e.org/login"]}, headers=csrf(world.owner)
    )
    assert again.status_code == 409

    async with infra.sessionmaker() as db:
        event = await db.scalar(select(AuditEvent).where(AuditEvent.action == "case.import"))
        assert event is not None
        assert event.details == {
            "format": "stix",
            "sha256": body["sha256"],
            "entities": 2,
            "relationships": 1,
            "person_entities": 0,
            "skipped": 0,
        }
        kinds = sorted(change.kind for change in await db.scalars(select(GraphChange)))
        assert kinds == ["entity_added", "entity_added", "relationship_added"]
