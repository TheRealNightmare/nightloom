"""Admin → Shuttles: approving third-party Shuttles, and the community index."""

import json
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from db_fixtures import RecordingJobQueue
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra import Infra
from nightloom_api.jobs import service as jobs_service
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_sdk import EntityInput, Finding, Shuttle, ShuttleContext, ShuttleMeta
from nightloom_sdk.registry import ShuttleOrigin, ShuttleRegistry
from nightloom_shuttle_registrable_domain import RegistrableDomain
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

URL = f"{PREFIX}/admin/shuttles"
REASON = "Read its code; it only queries example.org."
ENTRY = {
    "name": "outside-lookup",
    "package": "nightloom-shuttle-outside",
    "version": "1.1.0",
    "summary": "Looks up example.org records for a domain.",
    "homepage": "https://github.com/someone/nightloom-shuttle-outside",
    "author": "Someone",
    "license": "MIT",
    "mode": "passive",
    "accepts": ["domain"],
    "network": True,
}


class Outside(Shuttle):
    meta = ShuttleMeta.model_validate(
        {
            "name": "outside-lookup",
            "version": "1.0.0",
            "title": "Outside lookup",
            "description": "A Shuttle from another package.",
            "input_types": {EntityType.DOMAIN},
            "output_entity_types": {EntityType.DOMAIN},
            "output_relationship_types": set(),
            "sensitivity": Sensitivity.INFRASTRUCTURE,
            "network": False,
        }
    )

    async def run(self, ctx: ShuttleContext, entity: EntityInput) -> AsyncIterator[Finding]:
        return
        yield


def _registry(version: str = "1.0.0") -> ShuttleRegistry:
    registry = ShuttleRegistry()
    registry.add(
        RegistrableDomain,
        origin=ShuttleOrigin("nightloom-shuttle-registrable-domain", "0.9.0"),
    )
    registry.add(Outside, origin=ShuttleOrigin("nightloom_shuttle_outside", version))
    return registry


@pytest.fixture(autouse=True)
def _installed(db_app: FastAPI) -> None:
    db_app.dependency_overrides[jobs_service.get_shuttle_registry] = _registry


@pytest.fixture
async def admin(make_user: UserFactory, new_client: ClientFactory) -> AsyncClient:
    await make_user()
    client = new_client()
    assert (await login(client)).status_code == 200
    return client


@pytest.fixture
async def analyst(make_user: UserFactory, new_client: ClientFactory) -> AsyncClient:
    await make_user("ada@example.org", Role.ANALYST)
    client = new_client()
    assert (await login(client, email="ada@example.org")).status_code == 200
    return client


async def _events(infra: Infra) -> list[AuditEvent]:
    async with infra.sessionmaker() as db:
        rows = await db.scalars(
            select(AuditEvent).where(AuditEvent.action.like("shuttle%")).order_by(AuditEvent.id)
        )
        return list(rows)


async def _names(client: AsyncClient) -> list[str]:
    response = await client.get(f"{PREFIX}/shuttles")
    assert response.status_code == 200
    return [row["name"] for row in response.json()]


async def test_only_admins_see_the_page(analyst: AsyncClient) -> None:
    assert (await analyst.get(URL)).status_code == 403
    approve = await analyst.post(
        f"{URL}/outside-lookup/approve", json={"reason": REASON}, headers=csrf(analyst)
    )
    assert approve.status_code == 403


async def test_a_third_party_shuttle_is_off_until_approved(
    admin: AsyncClient, analyst: AsyncClient, infra: Infra, db_app: FastAPI
) -> None:
    page = (await admin.get(URL)).json()
    first = page["installed"][0]
    assert (first["shuttle"]["name"], first["built_in"], first["usable"]) == (
        "outside-lookup",
        False,
        False,
    )
    assert (first["package"], first["package_version"]) == ("nightloom_shuttle_outside", "1.0.0")
    assert page["installed"][1]["built_in"] is True
    assert await _names(analyst) == ["registrable-domain"]

    short = await admin.post(
        f"{URL}/outside-lookup/approve", json={"reason": "  ok  "}, headers=csrf(admin)
    )
    assert short.status_code == 422
    approved = await admin.post(
        f"{URL}/outside-lookup/approve", json={"reason": f" {REASON} "}, headers=csrf(admin)
    )
    assert approved.status_code == 200, approved.text
    row = approved.json()["installed"][0]
    assert row["usable"] is True
    assert row["approval"]["reason"] == REASON
    assert row["approval"]["version"] == "1.0.0"
    assert row["approval"]["approved_by"] == "admin@example.org"
    assert await _names(analyst) == ["outside-lookup", "registrable-domain"]

    # An upgrade turns it off again until it is approved for the new version.
    db_app.dependency_overrides[jobs_service.get_shuttle_registry] = lambda: _registry("1.1.0")
    assert await _names(analyst) == ["registrable-domain"]
    row = (await admin.get(URL)).json()["installed"][0]
    assert (row["usable"], row["approval"]["version"]) == (False, "1.0.0")
    db_app.dependency_overrides[jobs_service.get_shuttle_registry] = _registry

    revoked = await admin.delete(f"{URL}/outside-lookup/approval", headers=csrf(admin))
    assert revoked.status_code == 204
    assert await _names(analyst) == ["registrable-domain"]
    again = await admin.delete(f"{URL}/outside-lookup/approval", headers=csrf(admin))
    assert again.status_code == 404

    events = await _events(infra)
    assert [(e.action, e.target_type, e.target_id) for e in events] == [
        ("shuttle.approve", "shuttle", "outside-lookup"),
        ("shuttle.revoke", "shuttle", "outside-lookup"),
    ]
    assert events[0].details == {
        "package": "nightloom_shuttle_outside",
        "version": "1.0.0",
        "reason": REASON,
    }


async def test_built_in_and_unknown_shuttles_cannot_be_approved(admin: AsyncClient) -> None:
    built_in = await admin.post(
        f"{URL}/registrable-domain/approve", json={"reason": REASON}, headers=csrf(admin)
    )
    missing = await admin.post(
        f"{URL}/no-such-shuttle/approve", json={"reason": REASON}, headers=csrf(admin)
    )
    assert built_in.status_code == 409
    assert missing.status_code == 404


async def test_an_uploaded_index_is_listed(admin: AsyncClient, infra: Infra) -> None:
    other = {**ENTRY, "name": "another", "package": "nightloom-shuttle-another"}
    body = json.dumps({"format": 1, "shuttles": [ENTRY, other]})
    uploaded = await admin.put(
        f"{URL}/index",
        content=body,
        headers={**csrf(admin), "Content-Type": "application/json"},
    )
    assert uploaded.status_code == 200, uploaded.text
    index = uploaded.json()["index"]
    assert (index["status"], index["source"], index["error"]) == ("ok", "uploaded", None)
    listed = {entry["name"]: entry["installed_version"] for entry in index["entries"]}
    # Packages compare as pip compares them: the installed one is found.
    assert listed == {"another": None, "outside-lookup": "1.0.0"}

    bad = await admin.put(
        f"{URL}/index",
        content=json.dumps({"format": 1, "shuttles": [{**ENTRY, "homepage": "http://x"}]}),
        headers={**csrf(admin), "Content-Type": "application/json"},
    )
    assert bad.status_code == 422
    assert "https://" in bad.json()["detail"]
    kept = (await admin.get(URL)).json()["index"]["entries"]
    assert len(kept) == 2

    events = await _events(infra)
    assert [(e.action, e.details) for e in events] == [
        ("shuttle_index.update", {"source": "uploaded", "entries": 2})
    ]


async def test_refresh_asks_the_worker(
    admin: AsyncClient, infra: Infra, job_queue: RecordingJobQueue, db_app: FastAPI
) -> None:
    refreshed = await admin.post(f"{URL}/index/refresh", headers=csrf(admin))
    assert refreshed.status_code == 202
    index = refreshed.json()["index"]
    assert (index["status"], index["fetch_enabled"]) == ("fetching", True)
    assert index["source"].startswith("https://raw.githubusercontent.com/")
    assert job_queue.shuttle_index_fetches == 1

    job_queue.fail = True
    failed = await admin.post(f"{URL}/index/refresh", headers=csrf(admin))
    assert (failed.json()["index"]["status"], failed.json()["index"]["error"]) == (
        "failed",
        "queue_unavailable",
    )

    settings: Settings = db_app.dependency_overrides.get(get_settings, get_settings)()
    db_app.dependency_overrides[get_settings] = lambda: settings.model_copy(
        update={"shuttle_index_url": ""}
    )
    off = await admin.post(f"{URL}/index/refresh", headers=csrf(admin))
    assert off.status_code == 409
    assert (await admin.get(URL)).json()["index"]["fetch_enabled"] is False
    assert [e.action for e in await _events(infra)] == ["shuttle_index.update"] * 2
