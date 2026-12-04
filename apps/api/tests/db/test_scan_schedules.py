"""Scheduled monitoring against PostgreSQL: the API and the sweep that starts runs.

The graph is replaced by a stand-in that knows which entities exist, so these
run without Neo4j.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, update

from db_fixtures import RecordingJobQueue
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth import clock
from nightloom_api.auth.models import Role, User
from nightloom_api.cases.models import Case, CaseMember, CaseStatus
from nightloom_api.changes.models import GraphChange
from nightloom_api.infra import Infra
from nightloom_api.infra.graph import get_graph_repository
from nightloom_api.jobs.models import Job
from nightloom_api.scans import schedules
from nightloom_api.scans.models import ScanRun, ScanSchedule
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.relationships import RelationType
from nightloom_sdk import EntityInput, Finding, Shuttle, ShuttleContext, ShuttleMeta
from nightloom_sdk.registry import ShuttleRegistry
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

CASE: dict[str, Any] = {
    "title": "Example nightly recon",
    "purpose": "Re-check example.org, which the client owns, every day.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
LIMIT = 5
# Of its Shuttles only crtsh is installed here: one job per domain.
PROFILE = "deep-domain-recon"


class CrtSh(Shuttle):
    meta = ShuttleMeta.model_validate(
        {
            "name": "crtsh",
            "version": "1.0.0",
            "title": "Test crt.sh",
            "description": "Stands in for the crt.sh Shuttle.",
            "input_types": {EntityType.DOMAIN},
            "output_entity_types": {EntityType.DOMAIN, EntityType.CERTIFICATE},
            "output_relationship_types": {RelationType.HAS_SUBDOMAIN},
            "sensitivity": Sensitivity.INFRASTRUCTURE,
            "network": False,
            "timeout_seconds": 120,
        }
    )

    async def run(self, ctx: ShuttleContext, entity: EntityInput) -> AsyncIterator[Finding]:
        return
        yield


REGISTRY = ShuttleRegistry([CrtSh])


class FakeGraph:
    """Knows which entity keys exist in which case; nothing else."""

    def __init__(self) -> None:
        self.keys: set[tuple[uuid.UUID, str]] = set()

    async def get_entity(self, case_id: uuid.UUID, key: str) -> object | None:
        return object() if (case_id, key) in self.keys else None


@dataclass
class World:
    infra: Infra
    case_id: uuid.UUID
    clients: dict[str, AsyncClient]
    users: dict[str, User]
    queue: RecordingJobQueue
    graph: FakeGraph

    @property
    def url(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}/scan-schedules"

    async def schedule(
        self, keys: tuple[str, ...] = ("domain:example.org",), every: str = "daily"
    ) -> dict[str, Any]:
        for key in keys:
            self.graph.keys.add((self.case_id, key))
        owner = self.clients["owner"]
        response = await owner.post(
            self.url,
            json={"profile_id": PROFILE, "entity_keys": list(keys), "every": every},
            headers=csrf(owner),
        )
        assert response.status_code == 201, response.text
        body: dict[str, Any] = response.json()
        return body

    async def row(self, schedule_id: str | uuid.UUID) -> ScanSchedule:
        async with self.infra.sessionmaker() as db:
            found = await db.get(ScanSchedule, uuid.UUID(str(schedule_id)))
            assert found is not None
            return found

    async def sweep(self, now: datetime | None = None) -> int:
        return await schedules.sweep(
            self.infra.sessionmaker,
            self.queue,
            now or clock.utcnow(),
            registry=REGISTRY,
            limit=LIMIT,
        )

    async def due_now(self) -> None:
        async with self.infra.sessionmaker() as db, db.begin():
            await db.execute(
                update(ScanSchedule).values(next_run_at=clock.utcnow() - timedelta(seconds=1))
            )

    async def runs(self) -> list[ScanRun]:
        async with self.infra.sessionmaker() as db:
            rows = await db.execute(
                select(ScanRun).where(ScanRun.case_id == self.case_id).order_by(ScanRun.created_at)
            )
            return list(rows.scalars())

    async def events(self, prefix: str) -> list[AuditEvent]:
        async with self.infra.sessionmaker() as db:
            rows = await db.execute(
                select(AuditEvent)
                .where(AuditEvent.action.startswith(prefix))
                .order_by(AuditEvent.id)
            )
            return list(rows.scalars())


@pytest.fixture
async def world(
    db_app: FastAPI,
    infra: Infra,
    make_user: UserFactory,
    new_client: ClientFactory,
    job_queue: RecordingJobQueue,
) -> World:
    graph = FakeGraph()
    db_app.dependency_overrides[get_graph_repository] = lambda: graph
    users = {
        "owner": await make_user("owner@example.org", Role.ANALYST),
        "editor": await make_user("editor@example.org", Role.ANALYST),
        "viewer": await make_user("viewer@example.org", Role.ANALYST),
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
    for role in ("editor", "viewer"):
        added = await owner.put(
            f"{PREFIX}/cases/{case_id}/members",
            json={"email": users[role].email, "role": role},
            headers=csrf(owner),
        )
        assert added.status_code == 201, added.text
    return World(infra, case_id, clients, users, job_queue, graph)


# --- the API -------------------------------------------------------------------------------


async def test_owners_schedule_a_profile_and_every_member_sees_it(world: World) -> None:
    body = await world.schedule(("domain:example.org", "domain:example.org"), every="weekly")
    assert body["profile_id"] == PROFILE
    assert body["profile_name"] == "Deep domain recon"
    # Duplicates are dropped.
    assert body["entity_keys"] == ["domain:example.org"]
    assert (body["every"], body["enabled"], body["last_run"], body["last_problem"]) == (
        "weekly",
        True,
        None,
        None,
    )
    assert body["created_by"] == str(world.users["owner"].id)
    listed = await world.clients["viewer"].get(world.url)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [body["id"]]
    [event] = await world.events("scan_schedule.create")
    assert event.details == {
        "profile": PROFILE,
        "profile_name": "Deep domain recon",
        "every": "weekly",
        "entities": 1,
    }


async def test_only_owners_change_schedules_and_only_for_graph_entities(world: World) -> None:
    world.graph.keys.add((world.case_id, "domain:example.org"))
    body = {"profile_id": PROFILE, "entity_keys": ["domain:example.org"], "every": "daily"}
    for role in ("editor", "viewer"):
        client = world.clients[role]
        refused = await client.post(world.url, json=body, headers=csrf(client))
        assert refused.status_code == 403
    owner = world.clients["owner"]
    for bad in (
        {**body, "entity_keys": ["domain:other.org"]},
        {**body, "entity_keys": ["not a key"]},
        {**body, "entity_keys": []},
        {**body, "profile_id": "no-such-profile"},
        {**body, "every": "hourly"},
    ):
        response = await owner.post(world.url, json=bad, headers=csrf(owner))
        assert response.status_code == 422, (bad, response.text)
    made = await world.schedule()
    for role in ("editor", "viewer"):
        client = world.clients[role]
        patched = await client.patch(
            f"{world.url}/{made['id']}", json={"enabled": False}, headers=csrf(client)
        )
        assert patched.status_code == 403
        deleted = await client.delete(f"{world.url}/{made['id']}", headers=csrf(client))
        assert deleted.status_code == 403


async def test_a_case_has_at_most_ten(world: World) -> None:
    for _ in range(schedules.MAX_PER_CASE):
        await world.schedule()
    owner = world.clients["owner"]
    response = await owner.post(
        world.url,
        json={"profile_id": PROFILE, "entity_keys": ["domain:example.org"], "every": "daily"},
        headers=csrf(owner),
    )
    assert response.status_code == 409


async def test_pausing_resuming_and_deleting_are_audited(world: World) -> None:
    made = await world.schedule()
    owner = world.clients["owner"]
    url = f"{world.url}/{made['id']}"
    paused = await owner.patch(url, json={"enabled": False}, headers=csrf(owner))
    assert paused.status_code == 200
    assert paused.json()["enabled"] is False
    # A paused schedule starts nothing.
    await world.due_now()
    assert await world.sweep() == 0
    resumed = await owner.patch(url, json={"enabled": True}, headers=csrf(owner))
    assert resumed.json()["enabled"] is True
    assert [event.details["enabled"] for event in await world.events("scan_schedule.update")] == [
        False,
        True,
    ]
    assert (await owner.delete(url, headers=csrf(owner))).status_code == 204
    assert (await owner.delete(url, headers=csrf(owner))).status_code == 404
    assert len(await world.events("scan_schedule.delete")) == 1


# --- the sweep ---------------------------------------------------------------------------


async def test_the_sweep_starts_an_uncached_run_as_the_owner_and_plans_the_next(
    world: World,
) -> None:
    made = await world.schedule(("domain:example.org", "domain:www.example.org"))
    before = clock.utcnow()
    assert await world.sweep() == 1
    [run] = await world.runs()
    assert (run.requested_by, run.use_cache, run.profile_id, run.entities) == (
        world.users["owner"].id,
        False,
        PROFILE,
        2,
    )
    # Only crtsh is installed: one job per domain, the rest skipped.
    assert [item["shuttle"] for item in run.plan] == ["crtsh", "crtsh"]
    assert len(world.queue.sent) == 2
    row = await world.row(made["id"])
    assert row.last_run_id == run.id
    assert row.last_problem is None
    assert row.next_run_at >= before + timedelta(days=1) - timedelta(seconds=5)
    # Not due again yet.
    assert await world.sweep() == 0
    [event] = await world.events("scan_run.create")
    assert event.actor_label == "system:scan-schedule"
    assert event.details["schedule"] == made["id"]


async def test_the_list_counts_what_the_last_run_changed(world: World) -> None:
    made = await world.schedule()
    await world.sweep()
    [run] = await world.runs()
    async with world.infra.sessionmaker() as db, db.begin():
        job = (await db.execute(select(Job).where(Job.run_id == run.id))).scalar_one()
        db.add_all(
            [
                GraphChange(
                    case_id=world.case_id,
                    kind="entity_added",
                    observed_at=clock.utcnow(),
                    entity_key=f"domain:new{index}.example.org",
                    entity_type="domain",
                    sensitivity="infrastructure",
                    source="shuttle:crtsh@1.0.0",
                    job_id=job.id,
                )
                for index in range(3)
            ]
        )
    listed = (await world.clients["viewer"].get(world.url)).json()["items"]
    [item] = listed
    assert item["id"] == made["id"]
    assert item["last_run"]["id"] == str(run.id)
    assert item["last_run"]["status"] == "running"
    assert item["last_run"]["changes"] == {
        "entity_added": 3,
        "relationship_added": 0,
        "property_changed": 0,
    }


async def test_nothing_runs_in_a_closed_case_or_for_a_former_owner(world: World) -> None:
    made = await world.schedule()
    async with world.infra.sessionmaker() as db, db.begin():
        await db.execute(
            update(Case)
            .where(Case.id == world.case_id)
            .values(status=CaseStatus.CLOSED, closed_at=clock.utcnow())
        )
    assert await world.sweep() == 0
    assert (await world.row(made["id"])).last_problem == "case_closed"
    async with world.infra.sessionmaker() as db, db.begin():
        await db.execute(
            update(Case)
            .where(Case.id == world.case_id)
            .values(status=CaseStatus.OPEN, closed_at=None)
        )
        await db.execute(
            update(CaseMember)
            .where(
                CaseMember.case_id == world.case_id,
                CaseMember.user_id == world.users["owner"].id,
            )
            .values(role="editor")
        )
    await world.due_now()
    assert await world.sweep() == 0
    assert (await world.row(made["id"])).last_problem == "owner_cannot_run"
    assert await world.runs() == []


async def test_the_owners_run_limit_is_retried_within_the_hour(world: World) -> None:
    for _ in range(3):
        await world.schedule()
    now = clock.utcnow()
    # Two runs in progress per user: the third waits.
    assert await world.sweep(now) == 2
    async with world.infra.sessionmaker() as db:
        rows = list((await db.execute(select(ScanSchedule))).scalars())
    limited = [row for row in rows if row.last_problem is not None]
    assert [row.last_problem for row in limited] == ["run_limit"]
    assert limited[0].next_run_at == now + schedules.RETRY_SOON


async def test_a_profile_that_finds_nothing_to_run_says_so(world: World) -> None:
    made = await world.schedule(("ip_address:192.0.2.1",))
    assert await world.sweep() == 0
    assert (await world.row(made["id"])).last_problem == "nothing_to_run"
