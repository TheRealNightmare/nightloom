"""Evidence items and their chain of custody, against PostgreSQL.

The object storage is the API tests' in-memory one (db_fixtures.MemoryStorage),
and the graph a stand-in: case deletion and screenshots need nothing more.
"""

import hashlib
import io
import json
import subprocess
import sys
import uuid
import zipfile
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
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


# --- evidence bundles ------------------------------------------------------------------------


def _bundle_url(world: World) -> str:
    return f"{PREFIX}/cases/{world.case_id}/evidence-bundle"


def _unpack(body: bytes, where: Path) -> Path:
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = archive.namelist()
        archive.extractall(where)
    folders = {name.split("/", 1)[0] for name in names}
    assert len(folders) == 1
    return where / folders.pop()


def _verify(folder: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - our own script, on files we wrote
        [sys.executable, "-I", str(folder / "verify.py")],
        capture_output=True,
        text=True,
        check=False,
        cwd=folder.parent,
    )


async def test_owners_download_a_bundle_that_checks_itself(
    world: World, infra: Infra, tmp_path: Path
) -> None:
    pdf = (await upload(world.owner, world, entity_key="domain:example.org")).json()
    png = (await upload(world.owner, world, PNG, "shot.png", description="Login page")).json()

    check = await world.owner.get(f"{_bundle_url(world)}/check")
    assert check.status_code == 200, check.text
    assert check.json()["items"] == 2
    assert check.json()["bytes"] == len(PDF) + len(PNG)

    response = await world.owner.get(_bundle_url(world))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].startswith(
        'attachment; filename="nightloom-evidence-phishing-campaign-'
    )
    bundle_sha = hashlib.sha256(response.content).hexdigest()
    assert response.headers["x-bundle-sha256"] == bundle_sha

    folder = _unpack(response.content, tmp_path)
    assert sorted(p.name for p in folder.iterdir()) == [
        "README.txt",
        "SHA256SUMS",
        "custody.jsonl",
        "files",
        "manifest.json",
        "verify.py",
    ]
    assert (folder / "files" / f"{PDF_SHA}.pdf").read_bytes() == PDF
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["format"] == "nightloom-evidence-bundle"
    assert manifest["case"]["title"] == "Phishing campaign"
    assert manifest["exported_by"] == "Ada Analyst"
    first, second = manifest["items"]
    assert first["id"] == pdf["id"] and first["file"] == f"files/{PDF_SHA}.pdf"
    assert first["check"] == "matches" and first["entity_key"] == "domain:example.org"
    assert first["added_by"] == "Ada Analyst" and first["filename"] == "report.pdf"
    assert second["id"] == png["id"] and second["description"] == "Login page"
    assert manifest["custody"]["events"] == 2
    assert len((folder / "custody.jsonl").read_text().splitlines()) == 2

    result = _verify(folder)
    assert result.returncode == 0, result.stdout
    assert result.stdout.startswith("OK: 6 checksums, 2 files and 2 custody events match.")

    # The bundle's own hash is in the custody log and the audit log.
    async with infra.sessionmaker() as db:
        exported = list(
            await db.scalars(select(CustodyEvent).where(CustodyEvent.action == "exported"))
        )
        assert len(exported) == 2
        assert {e.details["bundle_sha256"] for e in exported} == {bundle_sha}
        assert all(e.details["included"] for e in exported)
        event = await db.scalar(select(AuditEvent).where(AuditEvent.action == "evidence.export"))
        assert event is not None
        assert event.details["bundle_sha256"] == bundle_sha
        assert event.details["items"] == 2 and event.details["chosen"] is False
    chain = (await world.owner.get(f"{PREFIX}/cases/{world.case_id}/custody/verify")).json()
    assert chain == {"ok": True, "events": 4, "first_broken_id": None}


async def test_a_changed_bundle_does_not_check_out(world: World, tmp_path: Path) -> None:
    await upload(world.owner, world)
    await upload(world.owner, world, PNG, "shot.png")
    body = (await world.owner.get(_bundle_url(world))).content

    changed_file = _unpack(body, tmp_path / "a")
    (changed_file / "files" / f"{PDF_SHA}.pdf").write_bytes(PDF + b"x")
    result = _verify(changed_file)
    assert result.returncode == 1
    assert f"files/{PDF_SHA}.pdf: does not match SHA256SUMS" in result.stdout

    changed_log = _unpack(body, tmp_path / "b")
    log = changed_log / "custody.jsonl"
    lines = log.read_text().splitlines()
    first = json.loads(lines[0])
    first["actor_label"] = "someone else"
    log.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
    result = _verify(changed_log)
    assert result.returncode == 1
    assert f"custody event {first['id']}: was changed" in result.stdout

    shortened = _unpack(body, tmp_path / "c")
    log = shortened / "custody.jsonl"
    log.write_text(log.read_text().splitlines()[0] + "\n")
    # Rewrite SHA256SUMS too, as someone hiding it would.
    sums = (shortened / "SHA256SUMS").read_text().splitlines()
    digest = hashlib.sha256(log.read_bytes()).hexdigest()
    (shortened / "SHA256SUMS").write_text(
        "\n".join(f"{digest}  custody.jsonl" if s.endswith("custody.jsonl") else s for s in sums)
        + "\n"
    )
    result = _verify(shortened)
    assert result.returncode == 1
    assert "custody.jsonl does not end where manifest.json says it ends" in result.stdout


async def test_a_bundle_of_chosen_files(world: World, tmp_path: Path) -> None:
    pdf = (await upload(world.owner, world)).json()
    png = (await upload(world.owner, world, PNG, "shot.png")).json()
    url = _bundle_url(world)

    only = await world.owner.get(url, params={"item": png["id"]})
    assert only.status_code == 200, only.text
    names = zipfile.ZipFile(io.BytesIO(only.content)).namelist()
    assert [n.split("/", 1)[1] for n in names if "/files/" in n] == [f"files/{png['sha256']}.png"]
    manifest = json.loads(
        _unpack(only.content, tmp_path / "a").joinpath("manifest.json").read_text()
    )
    assert [i["id"] for i in manifest["items"]] == [png["id"]]
    # The custody log is always the whole case's, so its chain still checks out.
    assert manifest["custody"]["events"] == 2
    assert _verify(tmp_path / "a" / names[0].split("/", 1)[0]).returncode == 0

    rest = await world.owner.get(f"{url}/check", params={"exclude": png["id"]})
    assert rest.json()["items"] == 1

    both = await world.owner.get(url, params={"item": pdf["id"], "exclude": png["id"]})
    assert both.status_code == 422
    unknown = await world.owner.get(f"{url}/check", params={"item": str(uuid.uuid4())})
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "Some of the chosen files are not kept in this case."


async def test_a_missing_file_is_listed_not_included(
    world: World, infra: Infra, tmp_path: Path
) -> None:
    pdf = (await upload(world.owner, world)).json()
    await upload(world.owner, world, PNG, "shot.png")
    await world.storage.s3.delete_object(
        Bucket=world.storage.bucket, Key=evidence.object_key(world.case_id, f"{PDF_SHA}.pdf")
    )

    response = await world.owner.get(_bundle_url(world))
    assert response.status_code == 200, response.text
    folder = _unpack(response.content, tmp_path)
    manifest = json.loads((folder / "manifest.json").read_text())
    missing = next(i for i in manifest["items"] if i["id"] == pdf["id"])
    assert missing["check"] == "missing" and missing["file"] is None
    assert not (folder / "files" / f"{PDF_SHA}.pdf").exists()
    assert "1 could not be included" in (folder / "README.txt").read_text()
    assert _verify(folder).returncode == 0
    async with infra.sessionmaker() as db:
        event = await db.scalar(
            select(CustodyEvent).where(
                CustodyEvent.action == "exported", CustodyEvent.evidence_id == uuid.UUID(pdf["id"])
            )
        )
        assert event is not None
        assert event.details["included"] is False and event.details["problem"] == "missing"


async def test_only_owners_download_bundles(
    world: World, make_user: UserFactory, new_client: ClientFactory
) -> None:
    url = _bundle_url(world)
    assert (await world.owner.get(url)).status_code == 409  # nothing kept yet
    await upload(world.owner, world)
    editor = await member(world, make_user, new_client, "eve@example.org", "editor")
    assert (await editor.get(url)).status_code == 403
    assert (await editor.get(f"{url}/check")).status_code == 403
    item = (await world.owner.get(world.url)).json()["items"][0]
    removed = await world.owner.post(
        f"{world.url}/{item['id']}/remove", json={"reason": "Wrong file"}, headers=csrf(world.owner)
    )
    assert removed.status_code == 200
    assert (await world.owner.get(f"{url}/check")).status_code == 409


# --- what a PDF report loads -----------------------------------------------------------


async def test_a_report_shows_evidence_without_names_unless_person_data_is_in(
    world: World, infra: Infra
) -> None:
    from nightloom_api.ai.models import AiSummary
    from nightloom_api.report.context import load_context

    await upload(world.owner, world, description="Sent by Alice Example")
    await upload(world.owner, world, PNG, "alice-desk.png")
    async with infra.sessionmaker() as db:
        db.add_all(
            [
                AiSummary(
                    case_id=world.case_id,
                    preset="local",
                    model="old",
                    status="done",
                    body="## Overview\nOlder.",
                    finished_at=datetime(2026, 12, 1, tzinfo=UTC),
                ),
                AiSummary(
                    case_id=world.case_id,
                    preset="local",
                    model="qwen3:8b",
                    local=True,
                    status="done",
                    body="## Overview\nNewest.",
                    finished_at=datetime(2026, 12, 20, tzinfo=UTC),
                ),
                AiSummary(case_id=world.case_id, preset="local", model="x", status="failed"),
            ]
        )
        await db.commit()

    async with infra.sessionmaker() as db:
        redacted = await load_context(
            db, world.case_id, "Check the phishing kit.", include_person_data=False
        )
        included = await load_context(
            db, world.case_id, "Check the phishing kit.", include_person_data=True
        )
    assert redacted.purpose == "Check the phishing kit."
    assert [(row.name, row.description, row.sha256) for row in redacted.evidence] == [
        (None, None, PDF_SHA),
        (None, None, hashlib.sha256(PNG).hexdigest()),
    ]
    assert [(row.name, row.description) for row in included.evidence] == [
        ("report.pdf", "Sent by Alice Example"),
        ("alice-desk.png", None),
    ]
    assert redacted.evidence_total == 2
    assert redacted.custody is not None and redacted.custody.ok and redacted.custody.events == 2
    assert redacted.summary is not None
    assert (redacted.summary.body, redacted.summary.model, redacted.summary.local) == (
        "## Overview\nNewest.",
        "qwen3:8b",
        True,
    )


async def test_a_report_of_a_case_without_evidence(world: World, infra: Infra) -> None:
    from nightloom_api.report.context import load_context

    async with infra.sessionmaker() as db:
        context = await load_context(db, world.case_id, "", include_person_data=False)
    assert (context.evidence, context.evidence_total, context.custody, context.summary) == (
        [],
        0,
        None,
        None,
    )
