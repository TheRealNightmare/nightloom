"""The change log against PostgreSQL: building rows, listing them, forgetting an entity.

Rows are written through the service, as the worker and the graph API do,
so these run without Neo4j.
"""

import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from nightloom_api.auth.models import Role, User
from nightloom_api.changes import service
from nightloom_api.changes.models import GraphChange
from nightloom_api.graph.repository import (
    EntityRecord,
    PropertyChange,
    Provenance,
    RelationshipRecord,
)
from nightloom_api.infra import Infra
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.provenance import Observation
from nightloom_core.relationships import RelationType
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

CASE: dict[str, Any] = {
    "title": "Example change history",
    "purpose": "See what changed on example.org, which the client owns.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
T0 = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


def provenance(at: datetime) -> Provenance:
    return Provenance(
        first_seen=at,
        last_seen=at,
        observation_count=1,
        sources=["dns"],
        max_confidence=0.9,
        admiralty="A1",
        evidence_refs=[],
        note=None,
    )


def observation(at: datetime, source: str = "shuttle:dns@1.0.0") -> Observation:
    return Observation(
        source=source,
        observed_at=at,
        confidence=0.9,
        admiralty_reliability="A",
        admiralty_credibility=1,
    )


def entity(
    key: str,
    at: datetime,
    *,
    created: bool = True,
    changes: tuple[PropertyChange, ...] = (),
    sensitivity: Sensitivity = Sensitivity.INFRASTRUCTURE,
    entity_type: EntityType = EntityType.DOMAIN,
) -> EntityRecord:
    return EntityRecord(
        key=key,
        type=entity_type,
        value=key.partition(":")[2],
        sensitivity=sensitivity,
        provenance=provenance(at),
        created=created,
        changes=changes,
    )


def relationship(
    source: str, target: str, at: datetime, *, created: bool = True
) -> RelationshipRecord:
    return RelationshipRecord(
        type=RelationType.RESOLVES_TO,
        source_key=source,
        target_key=target,
        provenance=provenance(at),
        created=created,
        source_sensitivity=Sensitivity.INFRASTRUCTURE,
        target_sensitivity=Sensitivity.INFRASTRUCTURE,
        source_type=EntityType.DOMAIN,
        target_type=EntityType.IP_ADDRESS,
    )


# --- building rows (no database) ---------------------------------------------------------


def test_a_new_entity_is_one_row_and_a_merge_one_per_changed_property() -> None:
    case_id = uuid.uuid4()
    job_id = uuid.uuid4()
    added = service.entity_changes(
        case_id, entity("domain:example.org", T0), observation(T0), job_id=job_id
    )
    assert [(row.kind, row.entity_key, row.source, row.job_id) for row in added] == [
        ("entity_added", "domain:example.org", "shuttle:dns@1.0.0", job_id)
    ]
    merged = entity(
        "domain:example.org",
        T0,
        created=False,
        changes=(
            PropertyChange("registrar", None, "Example Registrar"),
            PropertyChange("expires_at", T0, T0 + timedelta(days=365)),
            PropertyChange("name_servers", ["a.example.net"], ["b.example.net"]),
        ),
    )
    rows = service.entity_changes(case_id, merged, observation(T0, "shuttle:rdap@1.0.0"))
    assert [(row.kind, row.property, row.old_value, row.new_value) for row in rows] == [
        ("property_changed", "registrar", None, "Example Registrar"),
        ("property_changed", "expires_at", T0.isoformat(), (T0 + timedelta(days=365)).isoformat()),
        ("property_changed", "name_servers", ["a.example.net"], ["b.example.net"]),
    ]
    # A merge that changed nothing adds nothing.
    unchanged = entity("domain:example.org", T0, created=False)
    assert service.entity_changes(case_id, unchanged, observation(T0)) == []


def test_only_a_new_relationship_is_recorded_and_its_sensitivity_follows_its_ends() -> None:
    case_id = uuid.uuid4()
    actor = uuid.uuid4()
    record = relationship("domain:example.org", "ip_address:192.0.2.1", T0)
    [row] = service.relationship_changes(case_id, record, observation(T0, "manual"), actor_id=actor)
    assert (row.kind, row.rel_type, row.entity_key, row.target_key) == (
        "relationship_added",
        "RESOLVES_TO",
        "domain:example.org",
        "ip_address:192.0.2.1",
    )
    assert (row.entity_type, row.target_type, row.sensitivity, row.actor_id) == (
        "domain",
        "ip_address",
        "infrastructure",
        actor,
    )
    again = relationship("domain:example.org", "ip_address:192.0.2.1", T0, created=False)
    assert service.relationship_changes(case_id, again, observation(T0)) == []
    personal = RelationshipRecord(
        type=RelationType.USES_EMAIL,
        source_key="username:github:example",
        target_key="email:someone@example.org",
        provenance=provenance(T0),
        created=True,
        source_sensitivity=Sensitivity.PERSON,
        target_sensitivity=None,
        source_type=EntityType.USERNAME,
        target_type=EntityType.EMAIL,
    )
    [row] = service.relationship_changes(case_id, personal, observation(T0))
    assert row.sensitivity == "person"


def test_cursors_round_trip_and_refuse_anything_else() -> None:
    cursor = service.Cursor(T0, 42)
    assert service.Cursor.decode(cursor.encode()) == cursor
    for bad in ("", "nope", "W10", "WyIyMDI2LTExLTIwVDA5OjAwOjAwIiwgNF0", "WyJ4IiwgMV0"):
        with pytest.raises(ValueError, match="cursor"):
            service.Cursor.decode(bad)


# --- the API -------------------------------------------------------------------------------


@dataclass
class World:
    infra: Infra
    case_id: uuid.UUID
    clients: dict[str, AsyncClient]

    @property
    def url(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}/changes"

    async def write(self, rows: list[GraphChange]) -> None:
        async with self.infra.sessionmaker() as db, db.begin():
            service.add(db, rows)

    async def rows(self) -> list[GraphChange]:
        async with self.infra.sessionmaker() as db:
            found = await db.execute(select(GraphChange).where(GraphChange.case_id == self.case_id))
            return list(found.scalars())


@pytest.fixture
async def world(
    db_app: FastAPI, infra: Infra, make_user: UserFactory, new_client: ClientFactory
) -> World:
    del db_app
    users = {
        "owner": await make_user("owner@example.org", Role.ANALYST),
        "viewer": await make_user("viewer@example.org", Role.ANALYST),
        "outsider": await make_user("outsider@example.org", Role.ANALYST),
    }
    clients = {}
    for role, user in users.items():
        client = new_client()
        assert (await login(client, email=user.email)).status_code == 200
        clients[role] = client
    owner = clients["owner"]
    created = await owner.post(f"{PREFIX}/cases", json=CASE, headers=csrf(owner))
    assert created.status_code == 201, created.text
    case_id = uuid.UUID(created.json()["id"])
    added = await owner.put(
        f"{PREFIX}/cases/{case_id}/members",
        json={"email": users["viewer"].email, "role": "viewer"},
        headers=csrf(owner),
    )
    assert added.status_code == 201, added.text
    return World(infra, case_id, clients)


async def seed(world: World) -> None:
    """Three days of history for example.org."""
    case_id = world.case_id
    rows = [
        *service.entity_changes(case_id, entity("domain:example.org", T0), observation(T0)),
        *service.entity_changes(
            case_id,
            entity(
                "ip_address:192.0.2.1", T0 + timedelta(hours=1), entity_type=EntityType.IP_ADDRESS
            ),
            observation(T0 + timedelta(hours=1)),
        ),
        *service.relationship_changes(
            case_id,
            relationship("domain:example.org", "ip_address:192.0.2.1", T0 + timedelta(hours=1)),
            observation(T0 + timedelta(hours=1)),
        ),
        *service.entity_changes(
            case_id,
            entity(
                "domain:example.org",
                T0 + timedelta(days=1),
                created=False,
                changes=(PropertyChange("registrar", "Old Registrar", "New Registrar"),),
            ),
            observation(T0 + timedelta(days=1), "shuttle:rdap@1.0.0"),
        ),
        *service.entity_changes(
            case_id,
            entity("domain:www.example.org", T0 + timedelta(days=2)),
            observation(T0 + timedelta(days=2)),
        ),
    ]
    await world.write(rows)


async def test_members_list_changes_newest_first_with_counts(world: World) -> None:
    await seed(world)
    response = await world.clients["viewer"].get(world.url)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [(item["kind"], item["entity_key"]) for item in body["items"]] == [
        ("entity_added", "domain:www.example.org"),
        ("property_changed", "domain:example.org"),
        ("relationship_added", "domain:example.org"),
        ("entity_added", "ip_address:192.0.2.1"),
        ("entity_added", "domain:example.org"),
    ]
    assert body["counts"] == {"entity_added": 3, "relationship_added": 1, "property_changed": 1}
    assert body["next_cursor"] is None
    change = body["items"][1]
    assert change["property"] == "registrar"
    assert (change["old_value"], change["new_value"]) == ("Old Registrar", "New Registrar")
    assert change["source"] == "shuttle:rdap@1.0.0"
    rel = body["items"][2]
    assert (rel["relationship_type"], rel["target_key"], rel["target_type"]) == (
        "RESOLVES_TO",
        "ip_address:192.0.2.1",
        "ip_address",
    )


async def test_a_window_kinds_and_an_entity_narrow_the_list(world: World) -> None:
    await seed(world)
    viewer = world.clients["viewer"]
    window = await viewer.get(
        world.url,
        params={
            "since": (T0 + timedelta(hours=1)).isoformat(),
            "until": (T0 + timedelta(days=2)).isoformat(),
        },
    )
    assert window.status_code == 200, window.text
    body = window.json()
    # [since, until): the start is in, the end is out.
    assert [item["kind"] for item in body["items"]] == [
        "property_changed",
        "relationship_added",
        "entity_added",
    ]
    assert body["counts"] == {"entity_added": 1, "relationship_added": 1, "property_changed": 1}
    kinds = await viewer.get(world.url, params={"kind": ["property_changed", "relationship_added"]})
    assert [item["kind"] for item in kinds.json()["items"]] == [
        "property_changed",
        "relationship_added",
    ]
    # An entity's changes include its relationships, from either end.
    ip = await viewer.get(world.url, params={"entity": "ip_address:192.0.2.1"})
    assert [item["kind"] for item in ip.json()["items"]] == ["relationship_added", "entity_added"]


async def test_pages_follow_the_cursor_to_the_end(world: World) -> None:
    await seed(world)
    viewer = world.clients["viewer"]
    seen: list[int] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        page = (await viewer.get(world.url, params=params)).json()
        seen.extend(item["id"] for item in page["items"])
        # The counts cover the window, not the page.
        assert page["counts"]["entity_added"] == 3
        cursor = page["next_cursor"]
        if cursor is None:
            break
    full = (await viewer.get(world.url)).json()
    assert seen == [item["id"] for item in full["items"]]


async def test_bad_parameters_are_refused(world: World) -> None:
    viewer = world.clients["viewer"]
    for params in (
        {"since": "2026-11-20T09:00:00"},
        {"since": T0.isoformat(), "until": T0.isoformat()},
        {"cursor": "nope"},
        {"entity": "not a key"},
        {"kind": "entity_removed"},
        {"limit": 0},
        {"limit": service.MAX_PAGE + 1},
    ):
        response = await viewer.get(world.url, params=params)
        assert response.status_code == 422, (params, response.text)


async def test_only_members_read_the_change_log(world: World) -> None:
    await seed(world)
    response = await world.clients["outsider"].get(world.url)
    assert response.status_code == 404


async def test_forgetting_an_entity_drops_its_history_and_its_relationships(world: World) -> None:
    await seed(world)
    async with world.infra.sessionmaker() as db, db.begin():
        await service.forget_entity(db, world.case_id, "ip_address:192.0.2.1")
    left = {(row.kind, row.entity_key) for row in await world.rows()}
    assert left == {
        ("entity_added", "domain:example.org"),
        ("property_changed", "domain:example.org"),
        ("entity_added", "domain:www.example.org"),
    }
