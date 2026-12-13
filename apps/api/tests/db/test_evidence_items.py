"""Evidence items and their chain of custody, against PostgreSQL.

The object storage is the API tests' in-memory one (db_fixtures.MemoryStorage),
and the graph a stand-in: case deletion and screenshots need nothing more.
"""

import hashlib
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from db_fixtures import MemoryStorage
from nightloom_api import evidence
from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth.models import Role, User
from nightloom_api.custody import files
from nightloom_api.custody import service as custody
from nightloom_api.custody.models import CustodyEvent, EvidenceItem
from nightloom_api.infra import Infra
from nightloom_api.infra.graph import get_graph_repository
from nightloom_api.infra.storage import get_storage
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

CASE: dict[str, Any] = {
    "title": "Phishing campaign",
    "purpose": "Collect evidence of a phishing campaign against our customers.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
PDF = b"%PDF-1.7\n1 0 obj << >> endobj\n%%EOF\n"
PDF_SHA = hashlib.sha256(PDF).hexdigest()
PNG = b"\x89PNG\r\n\x1a\nfake picture"


class NoGraph:
    async def delete_case_graph(self, case_id: uuid.UUID, **_: Any) -> int:
        return 0


@dataclass
class World:
    owner: AsyncClient
    case_id: uuid.UUID
    storage: MemoryStorage

    @property
    def url(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}/evidence-items"


@pytest.fixture
async def world(db_app: FastAPI, make_user: UserFactory, new_client: ClientFactory) -> World:
    storage = MemoryStorage()
    db_app.dependency_overrides[get_storage] = lambda: storage
    db_app.dependency_overrides[get_graph_repository] = lambda: NoGraph()
    await make_user("ada@example.org", Role.ANALYST, display_name="Ada Analyst")
    owner = new_client()
    assert (await login(owner, email="ada@example.org")).status_code == 200
    response = await owner.post(f"{PREFIX}/cases", json=CASE, headers=csrf(owner))
    assert response.status_code == 201, response.text
    return World(owner, uuid.UUID(response.json()["id"]), storage)


async def member(
    world: World, make_user: UserFactory, new_client: ClientFactory, email: str, role: str
) -> AsyncClient:
    await make_user(email, Role.ANALYST)
    response = await world.owner.put(
        f"{PREFIX}/cases/{world.case_id}/members",
        json={"email": email, "role": role},
        headers=csrf(world.owner),
    )
    assert response.status_code in {200, 201}, response.text
    client = new_client()
    assert (await login(client, email=email)).status_code == 200
    return client


async def upload(
    client: AsyncClient, world: World, data: bytes = PDF, filename: str = "report.pdf", **query: str
) -> Any:
    return await client.post(
        world.url,
        params={"filename": filename, **query},
        content=data,
        headers={**csrf(client), "Content-Type": "application/octet-stream"},
    )


async def test_an_upload_is_kept_by_its_hash_and_its_custody_starts(
    world: World, infra: Infra
) -> None:
    response = await upload(
        world.owner,
        world,
        entity_key="domain:example.org",
        description="Phishing report from the CERT",
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["kind"], body["sha256"], body["filename"], body["size"]) == (
        "upload",
        PDF_SHA,
        "report.pdf",
        len(PDF),
    )
    assert (body["content_type"], body["inline"], body["added_by_name"]) == (
        "application/pdf",
        False,
        "Ada Analyst",
    )
    assert body["entity_key"] == "domain:example.org"
    key = evidence.object_key(world.case_id, f"{PDF_SHA}.pdf")
    assert world.storage.s3.objects[key][0] == PDF
    [event] = body["events"]
    assert (event["action"], event["actor_name"], event["sha256"]) == (
        "uploaded",
        "Ada Analyst",
        PDF_SHA,
    )
    assert event["details"] == {
        "filename": "report.pdf",
        "size": len(PDF),
        "content_type": "application/pdf",
        "entity_key": "domain:example.org",
    }
    async with infra.sessionmaker() as db:
        audit_event = await db.scalar(
            select(AuditEvent).where(AuditEvent.action == "evidence.upload")
        )
    assert audit_event is not None
    assert audit_event.case_id == world.case_id
    listed = (await world.owner.get(world.url)).json()["items"]
    assert [item["id"] for item in listed] == [body["id"]]
    attached = await world.owner.get(world.url, params={"entity": "domain:example.org"})
    assert len(attached.json()["items"]) == 1


async def test_the_same_file_is_kept_once(world: World) -> None:
    first = (await upload(world.owner, world)).json()
    again = await upload(world.owner, world, filename="copy.pdf")
    assert again.status_code == 409
    assert again.json()["detail"]["id"] == first["id"]


async def test_files_that_are_not_what_they_say_are_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = await upload(world.owner, world, b"<html>hi</html>", "invoice.pdf")
    assert (refused.status_code, refused.json()["detail"]) == (
        415,
        "This is not a valid .pdf file.",
    )
    assert (await upload(world.owner, world, b"MZ", "tool.exe")).status_code == 415
    monkeypatch.setattr(files, "MAX_UPLOAD_BYTES", 10)
    assert (await upload(world.owner, world)).status_code == 413
    bad_key = await upload(world.owner, world, entity_key="not a key")
    assert bad_key.status_code == 422
    assert world.storage.s3.objects == {}


async def test_opening_a_file_is_recorded_once_in_a_while(world: World) -> None:
    pdf = (await upload(world.owner, world)).json()
    png = (await upload(world.owner, world, PNG, "shot.png")).json()
    first = await world.owner.get(f"{world.url}/{pdf['id']}/file")
    assert first.status_code == 200
    assert first.content == PDF
    assert first.headers["content-disposition"] == 'attachment; filename="report.pdf"'
    assert first.headers["x-content-type-options"] == "nosniff"
    picture = await world.owner.get(f"{world.url}/{png['id']}/file")
    assert picture.headers["content-disposition"].startswith("inline;")
    await world.owner.get(f"{world.url}/{pdf['id']}/file")
    detail = (await world.owner.get(f"{world.url}/{pdf['id']}")).json()
    assert [e["action"] for e in detail["events"]] == ["accessed", "uploaded"]


async def test_attaching_describing_and_verifying(world: World) -> None:
    item = (await upload(world.owner, world)).json()
    url = f"{world.url}/{item['id']}"
    response = await world.owner.patch(
        url,
        json={"entity_key": "domain:example.org", "description": "  The kit's invoice.  "},
        headers=csrf(world.owner),
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"] == "The kit's invoice."
    detached = await world.owner.patch(url, json={"entity_key": None}, headers=csrf(world.owner))
    assert detached.json()["entity_key"] is None
    check = await world.owner.post(f"{url}/verify", headers=csrf(world.owner))
    assert check.json() == {"matches": True}
    # The stored file changes behind Nightloom's back.
    key = evidence.object_key(world.case_id, f"{PDF_SHA}.pdf")
    world.storage.s3.objects[key] = (b"%PDF-1.7 tampered", "application/pdf")
    check = await world.owner.post(f"{url}/verify", headers=csrf(world.owner))
    assert check.json() == {"matches": False}
    events = (await world.owner.get(url)).json()["events"]
    assert [(e["action"], e["details"]) for e in events] == [
        ("verified", {"matches": False, "problem": "different"}),
        ("verified", {"matches": True}),
        ("detached", {"entity_key": "domain:example.org"}),
        ("described", {"description": "The kit's invoice."}),
        ("attached", {"entity_key": "domain:example.org"}),
        (
            "uploaded",
            {"filename": "report.pdf", "size": len(PDF), "content_type": "application/pdf"},
        ),
    ]


async def test_only_owners_remove_and_the_custody_log_keeps_it(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    item = (await upload(world.owner, world)).json()
    url = f"{world.url}/{item['id']}"
    editor = await member(world, make_user, new_client, "bo@example.org", "editor")
    refused = await editor.post(f"{url}/remove", json={"reason": "x"}, headers=csrf(editor))
    assert refused.status_code == 403
    response = await world.owner.post(
        f"{url}/remove", json={"reason": "Uploaded to the wrong case."}, headers=csrf(world.owner)
    )
    assert response.status_code == 200, response.text
    assert response.json()["removed_at"] is not None
    assert response.json()["events"][0]["details"] == {"reason": "Uploaded to the wrong case."}
    assert world.storage.s3.objects == {}
    assert (await world.owner.get(f"{url}/file")).status_code == 404
    assert (await world.owner.get(world.url)).json()["items"] == []
    removed = await world.owner.get(world.url, params={"include_removed": "true"})
    assert len(removed.json()["items"]) == 1
    # The file may be kept again, as a new item.
    assert (await upload(world.owner, world)).status_code == 201


async def test_viewers_read_and_verify_but_do_not_upload(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    item = (await upload(world.owner, world)).json()
    viewer = await member(world, make_user, new_client, "cy@example.org", "viewer")
    assert len((await viewer.get(world.url)).json()["items"]) == 1
    verified = await viewer.post(f"{world.url}/{item['id']}/verify", headers=csrf(viewer))
    assert verified.json() == {"matches": True}
    assert (await upload(viewer, world, PNG, "x.png")).status_code == 403
    outsider = new_client()
    await make_user("di@example.org", Role.ANALYST)
    assert (await login(outsider, email="di@example.org")).status_code == 200
    assert (await outsider.get(world.url)).status_code == 404


async def test_a_closed_case_takes_no_new_evidence(world: World) -> None:
    response = await world.owner.patch(
        f"{PREFIX}/cases/{world.case_id}", json={"status": "closed"}, headers=csrf(world.owner)
    )
    assert response.status_code == 200, response.text
    assert (await upload(world.owner, world)).status_code == 409


async def test_the_chain_is_intact_and_tampering_shows(world: World, infra: Infra) -> None:
    item = (await upload(world.owner, world)).json()
    await world.owner.post(f"{world.url}/{item['id']}/verify", headers=csrf(world.owner))
    await upload(world.owner, world, PNG, "shot.png")
    chain_url = f"{PREFIX}/cases/{world.case_id}/custody"
    assert (await world.owner.get(f"{chain_url}/verify")).json() == {
        "ok": True,
        "events": 3,
        "first_broken_id": None,
    }
    listed = (await world.owner.get(chain_url, params={"limit": 2})).json()["items"]
    assert [(e["action"], e["evidence_label"]) for e in listed] == [
        ("uploaded", "shot.png"),
        ("verified", "report.pdf"),
    ]
    older = await world.owner.get(chain_url, params={"before": listed[-1]["id"]})
    assert [e["action"] for e in older.json()["items"]] == ["uploaded"]
    # The log is append-only for the application...
    async with infra.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("UPDATE custody_events SET action = 'x'"))
        await conn.rollback()
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("DELETE FROM custody_events"))
        await conn.rollback()
    # ...and someone able to switch the trigger off still leaves a trace.
    async with infra.engine.begin() as conn:
        await conn.execute(
            text("ALTER TABLE custody_events DISABLE TRIGGER custody_events_append_only")
        )
        await conn.execute(
            text(
                'UPDATE custody_events SET details = \'{"matches": true, "note": "edited"}\' '
                "WHERE action = 'verified'"
            )
        )
        await conn.execute(
            text("ALTER TABLE custody_events ENABLE TRIGGER custody_events_append_only")
        )
    check = (await world.owner.get(f"{chain_url}/verify")).json()
    assert (check["ok"], check["events"]) == (False, 2)
    assert check["first_broken_id"] == listed[-1]["id"]


async def test_screenshots_become_evidence_once(world: World, infra: Infra) -> None:
    name = f"{hashlib.sha256(PNG).hexdigest()}.png"
    async with infra.sessionmaker() as db:
        item = await custody.register_capture(
            db,
            case_id=world.case_id,
            name=name,
            entity_key="url:https://example.org/login",
            job_id=None,
            shuttle="screenshot",
        )
        again = await custody.register_capture(
            db,
            case_id=world.case_id,
            name=name,
            entity_key="url:https://example.org/login",
            job_id=None,
            shuttle="screenshot",
        )
        assert (
            await custody.register_capture(
                db,
                case_id=world.case_id,
                name="not-a-name",
                entity_key="url:https://example.org/",
                job_id=None,
                shuttle="screenshot",
            )
            is None
        )
        await db.commit()
    assert item is not None
    assert again is None
    world.storage.s3.objects[evidence.object_key(world.case_id, name)] = (PNG, "image/png")
    # Opening it where the side panel does is recorded in its custody log.
    shown = await world.owner.get(f"{PREFIX}/cases/{world.case_id}/evidence/{name}")
    assert shown.status_code == 200
    detail = (await world.owner.get(f"{world.url}/{item.id}")).json()
    assert (detail["kind"], detail["inline"]) == ("screenshot", True)
    assert [(e["action"], e["actor_name"]) for e in detail["events"]] == [
        ("accessed", "Ada Analyst"),
        ("captured", "system:shuttle:screenshot"),
    ]


async def test_deleting_the_case_takes_its_evidence_and_log(world: World, infra: Infra) -> None:
    await upload(world.owner, world)
    response = await world.owner.request(
        "DELETE",
        f"{PREFIX}/cases/{world.case_id}",
        json={"confirm_title": CASE["title"]},
        headers=csrf(world.owner),
    )
    assert response.status_code == 204, response.text
    async with infra.sessionmaker() as db:
        assert list(await db.scalars(select(EvidenceItem.id))) == []
        assert list(await db.scalars(select(CustodyEvent.id))) == []
    assert world.storage.s3.objects == {}
