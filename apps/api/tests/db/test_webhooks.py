"""Webhooks against PostgreSQL: the API, events from runs and CT alerts, and delivering."""

import hashlib
import hmac
import json
import uuid
from collections import Counter
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text, update

from nightloom_api.audit.models import AuditEvent
from nightloom_api.audit.service import Actor
from nightloom_api.auth import clock
from nightloom_api.auth.models import Role, User
from nightloom_api.cases.models import Case
from nightloom_api.changes.models import GraphChange
from nightloom_api.config import Settings, get_settings
from nightloom_api.infra import Infra
from nightloom_api.jobs.models import Job
from nightloom_api.scans import service as scans
from nightloom_api.scans.models import ScanRun, ScanSchedule
from nightloom_api.scans.profiles import Profile
from nightloom_api.webhooks import service
from nightloom_api.webhooks.models import Webhook, WebhookDelivery
from nightloom_api.webhooks.service import Outcome
from support import PREFIX, csrf, login

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]
ClientFactory = Callable[[], AsyncClient]

CASE: dict[str, Any] = {
    "title": "Example exposure review",
    "purpose": "Map the public attack surface of example.org for its owner.",
    "legal_basis": "owned_assets",
    "ethics_acknowledged": True,
}
SLACK = "https://hooks.slack.com/services/T000/B000/abcdefSECRETPATH"
PROFILE = Profile(id="test", name="Test", description="", shuttles=("lookup",), built_in=False)


@dataclass
class Sent:
    """A fake receiver: answers with ``statuses`` in turn (then the last), records requests."""

    statuses: list[int | str] = field(default_factory=lambda: [200])
    requests: list[tuple[str, bytes, dict[str, str]]] = field(default_factory=list)

    async def __call__(self, url: str, body: bytes, headers: dict[str, str]) -> Outcome:
        self.requests.append((url, body, headers))
        answer = self.statuses[min(len(self.requests) - 1, len(self.statuses) - 1)]
        return Outcome(error=answer) if isinstance(answer, str) else Outcome(status=answer)


@dataclass
class World:
    infra: Infra
    case_id: uuid.UUID
    users: dict[str, User]
    clients: dict[str, AsyncClient]

    @property
    def url(self) -> str:
        return f"{PREFIX}/cases/{self.case_id}/webhooks"

    async def add(self, **body: Any) -> dict[str, Any]:
        owner = self.clients["owner"]
        values = {"url": SLACK, "events": ["scan_run.ended"], "format": "slack", **body}
        response = await owner.post(self.url, json=values, headers=csrf(owner))
        assert response.status_code == 201, response.text
        created: dict[str, Any] = response.json()
        return created

    async def deliveries(self) -> list[WebhookDelivery]:
        async with self.infra.sessionmaker() as db:
            rows = await db.execute(
                select(WebhookDelivery).order_by(WebhookDelivery.created_at, WebhookDelivery.id)
            )
            return list(rows.scalars())

    async def hook(self, webhook_id: str) -> Webhook:
        async with self.infra.sessionmaker() as db:
            row = await db.get(Webhook, uuid.UUID(webhook_id))
            assert row is not None
            return row

    async def events(self, prefix: str) -> list[AuditEvent]:
        async with self.infra.sessionmaker() as db:
            rows = await db.execute(
                select(AuditEvent)
                .where(AuditEvent.action.startswith(prefix))
                .order_by(AuditEvent.id)
            )
            return list(rows.scalars())

    async def deliver(self, receiver: Sent, *, later: timedelta = timedelta(0)) -> int:
        return await service.deliver_due(self.infra.sessionmaker, receiver, clock.utcnow() + later)


@pytest.fixture
async def world(infra: Infra, make_user: UserFactory, new_client: ClientFactory) -> World:
    users = {
        "owner": await make_user("owner@example.org", Role.ANALYST),
        "editor": await make_user("editor@example.org", Role.ANALYST),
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
        json={"email": users["editor"].email, "role": "editor"},
        headers=csrf(owner),
    )
    assert added.status_code == 201, added.text
    return World(infra, case_id, users, clients)


# --- the API -----------------------------------------------------------------------------------


async def test_owners_add_a_webhook_and_see_its_secret_once(world: World) -> None:
    created = await world.add()
    assert created["secret"].startswith("whsec_") and len(created["secret"]) > 40
    # The path of a Slack URL is a secret: never shown again, never audited.
    assert (created["url"], created["host"]) == ("https://hooks.slack.com/…", "hooks.slack.com")
    assert (created["format"], created["events"], created["enabled"]) == (
        "slack",
        ["scan_run.ended"],
        True,
    )
    owner = world.clients["owner"]
    listed = (await owner.get(world.url)).json()
    assert (listed["max_webhooks"], listed["allow_private"]) == (5, False)
    [item] = listed["items"]
    assert "secret" not in item and "SECRETPATH" not in json.dumps(listed)
    [event] = await world.events("webhook.create")
    assert event.details == {
        "host": "hooks.slack.com",
        "format": "slack",
        "events": ["scan_run.ended"],
    }

    replaced = await owner.post(f"{world.url}/{created['id']}/secret", headers=csrf(owner))
    assert replaced.status_code == 200
    assert replaced.json()["secret"] != created["secret"]
    assert (await world.hook(created["id"])).secret == replaced.json()["secret"]


async def test_only_owners_manage_webhooks(world: World) -> None:
    editor = world.clients["editor"]
    assert (await editor.get(world.url)).status_code == 403
    body = {"url": SLACK, "events": ["scan_run.ended"]}
    assert (await editor.post(world.url, json=body, headers=csrf(editor))).status_code == 403
    created = await world.add()
    one = f"{world.url}/{created['id']}"
    assert (await editor.delete(one, headers=csrf(editor))).status_code == 403
    owner = world.clients["owner"]
    assert (
        await owner.delete(f"{world.url}/{uuid.uuid4()}", headers=csrf(owner))
    ).status_code == 404


async def test_urls_and_limits_are_checked(world: World) -> None:
    owner = world.clients["owner"]
    bad = [
        ("http://hooks.example.org/x", "https://"),
        ("https://user:pass@hooks.example.org/x", "user name and password"),
        ("https://127.0.0.1/hook", "public addresses only"),
        ("https://10.0.0.5/hook", "public addresses only"),
        ("https://[::1]/hook", "public addresses only"),
        ("https://n8n.local/hook", "public addresses only"),
        ("ftp://example.org/x", "https://"),
        ("https:///nohost", "no host"),
    ]
    for url, message in bad:
        response = await owner.post(
            world.url, json={"url": url, "events": ["scan_run.ended"]}, headers=csrf(owner)
        )
        assert response.status_code == 422, url
        assert message in response.text, (url, response.text)
    for body in (
        {"url": SLACK, "events": []},
        {"url": SLACK, "events": ["webhook.test"]},
        {"url": SLACK, "events": ["scan_run.ended"], "format": "teams"},
    ):
        response = await owner.post(world.url, json=body, headers=csrf(owner))
        assert response.status_code == 422, body
    for _ in range(service.MAX_WEBHOOKS_PER_CASE):
        await world.add()
    full = await owner.post(
        world.url, json={"url": SLACK, "events": ["scan_run.ended"]}, headers=csrf(owner)
    )
    assert full.status_code == 409


async def test_private_receivers_when_the_operator_allows_them(
    world: World, db_app: FastAPI, db_settings: Settings
) -> None:
    db_app.dependency_overrides[get_settings] = lambda: db_settings.model_copy(
        update={"webhooks_allow_private": True}
    )
    created = await world.add(url="http://n8n.local:5678/webhook/abc", format="json")
    assert created["url"] == "http://n8n.local:5678/…"
    listed = (await world.clients["owner"].get(world.url)).json()
    assert listed["allow_private"] is True


async def test_pausing_editing_and_deleting(world: World) -> None:
    created = await world.add()
    owner = world.clients["owner"]
    one = f"{world.url}/{created['id']}"
    paused = await owner.patch(
        one, json={"enabled": False, "events": ["ct_alert.created"]}, headers=csrf(owner)
    )
    assert paused.status_code == 200, paused.text
    assert (paused.json()["enabled"], paused.json()["events"]) == (False, ["ct_alert.created"])
    [update_event] = await world.events("webhook.update")
    assert update_event.details["changed"] == ["events", "enabled"]

    # A closed case keeps its webhooks, cannot get new ones, and can delete them.
    async with world.infra.sessionmaker() as db:
        await db.execute(
            update(Case)
            .where(Case.id == world.case_id)
            .values(status="closed", closed_at=text("now()"))
        )
        await db.commit()
    refused = await owner.post(
        world.url, json={"url": SLACK, "events": ["scan_run.ended"]}, headers=csrf(owner)
    )
    assert refused.status_code == 409
    assert (await owner.delete(one, headers=csrf(owner))).status_code == 204
    assert (await owner.get(world.url)).json()["items"] == []
    assert len(await world.events("webhook.delete")) == 1


# --- events ------------------------------------------------------------------------------------


async def _run(world: World, *, schedule_id: uuid.UUID | None = None) -> ScanRun:
    user = world.users["owner"]
    plan = scans.Plan(
        items=[{"shuttle": "lookup", "entity_key": "domain:example.org"}], skipped=Counter()
    )
    async with world.infra.sessionmaker() as db:
        case = await db.get(Case, world.case_id)
        assert case is not None
        return await scans.create_run(
            db,
            case=case,
            profile=PROFILE,
            plan=plan,
            entities=1,
            user=user,
            actor=Actor.for_user(user, None),
            use_cache=True,
            schedule_id=schedule_id,
        )


async def _schedule(world: World) -> uuid.UUID:
    async with world.infra.sessionmaker() as db:
        row = ScanSchedule(
            case_id=world.case_id,
            profile_id="test",
            profile_name="Test",
            entity_keys=["domain:example.org"],
            every="daily",
            next_run_at=clock.utcnow() + timedelta(days=1),
        )
        db.add(row)
        await db.commit()
        return row.id


async def _cancel(world: World, run_id: uuid.UUID) -> None:
    async with world.infra.sessionmaker() as db:
        run = await scans.get_run(db, world.case_id, run_id, lock=True)
        await scans.cancel_run(db, run, actor=Actor.system("test"))


async def test_a_run_that_ends_sends_counts_and_a_link(world: World) -> None:
    await world.add(format="json", events=["scan_run.ended"])
    await world.add(format="json", events=["ct_alert.created"])  # not subscribed
    run = await _run(world)
    await _cancel(world, run.id)
    [delivery] = await world.deliveries()
    body = delivery.payload
    assert (delivery.event, body["type"]) == ("scan_run.ended", "scan_run.ended")
    assert body["case"] == {
        "id": str(world.case_id),
        "title": "Example exposure review",
        "link": f"/cases/{world.case_id}/changes",
    }
    assert body["data"] == {
        "run_id": str(run.id),
        "name": "Test",
        "pattern": False,
        "scheduled": False,
        "status": "cancelled",
        "stop_reason": None,
        "entities": 1,
        "jobs": {"succeeded": 0, "failed": 0, "cancelled": 0},
        "changes": {"entity_added": 0, "relationship_added": 0, "property_changed": 0},
    }
    assert body["text"] == (
        "Nightloom · Example exposure review: Test was cancelled on 1 entity: 0 entities added, "
        f"0 relationships added, 0 properties changed. /cases/{world.case_id}/changes"
    )
    # Never an entity key or value.
    assert "domain:example.org" not in json.dumps(body)


async def test_scheduled_runs_that_changed_something_send_their_own_event(world: World) -> None:
    await world.add(format="json", events=["scheduled_run.changed"])
    unchanged = await _run(world, schedule_id=await _schedule(world))
    await _cancel(world, unchanged.id)
    assert await world.deliveries() == []

    changed = await _run(world, schedule_id=await _schedule(world))
    async with world.infra.sessionmaker() as db:
        job = Job(
            case_id=world.case_id,
            shuttle_name="lookup",
            shuttle_version="1.0.0",
            input_key="domain:example.org",
            requested_by=world.users["owner"].id,
            status="succeeded",
            stats={},
            run_id=changed.id,
            started_at=clock.utcnow(),
            finished_at=clock.utcnow(),
        )
        db.add(job)
        await db.flush()
        relationship = {
            "rel_type": "HAS_SUBDOMAIN",
            "target_key": "domain:www.example.org",
            "target_type": "domain",
        }
        for kind, extra in (
            ("entity_added", {}),
            ("entity_added", {}),
            ("relationship_added", relationship),
        ):
            db.add(
                GraphChange(
                    case_id=world.case_id,
                    kind=kind,
                    observed_at=clock.utcnow(),
                    entity_key="domain:example.org",
                    entity_type="domain",
                    sensitivity="infrastructure",
                    source="shuttle:lookup@1.0.0",
                    job_id=job.id,
                    **extra,
                )
            )
        await db.commit()
    await _cancel(world, changed.id)
    [delivery] = await world.deliveries()
    assert delivery.event == "scheduled_run.changed"
    assert delivery.payload["data"]["scheduled"] is True
    assert delivery.payload["data"]["changes"]["entity_added"] == 2
    assert delivery.payload["data"]["jobs"]["succeeded"] == 1
    assert "2 entities added, 1 relationship added" in delivery.payload["text"]


async def test_ct_alerts_and_paused_webhooks(world: World) -> None:
    created = await world.add(format="discord", events=["ct_alert.created"])
    async with world.infra.sessionmaker() as db:
        await service.emit_ct_alert(
            db,
            world.case_id,
            domain="example.org",
            kind="domain",
            certificates=3,
            names=5,
            alert_id=uuid.uuid4(),
        )
        await service.emit_ct_alert(
            db,
            world.case_id,
            domain="example.org",
            kind="keyword",
            certificates=0,
            names=1,
            alert_id=uuid.uuid4(),
        )
        await db.commit()
    first, second = await world.deliveries()
    assert first.payload["text"].startswith(
        "Nightloom · Example exposure review: 3 new certificates and 5 new names for example.org."
    )
    assert "1 new look-alike domain of example.org" in second.payload["text"]

    owner = world.clients["owner"]
    await owner.patch(f"{world.url}/{created['id']}", json={"enabled": False}, headers=csrf(owner))
    async with world.infra.sessionmaker() as db:
        sent = await service.emit_ct_alert(
            db,
            world.case_id,
            domain="example.org",
            kind="domain",
            certificates=1,
            names=0,
            alert_id=uuid.uuid4(),
        )
        await db.commit()
    assert sent == 0
    # Pending deliveries of a paused webhook are given up, not sent later by surprise.
    receiver = Sent()
    assert await world.deliver(receiver) == 0
    assert receiver.requests == []
    assert {item.error for item in await world.deliveries()} == {"paused"}


# --- delivering --------------------------------------------------------------------------------


async def test_deliveries_are_signed_and_sent_as_the_format_asks(world: World) -> None:
    created = await world.add(format="slack")
    await _cancel(world, (await _run(world)).id)
    receiver = Sent()
    assert await world.deliver(receiver) == 1
    [(url, body, headers)] = receiver.requests
    assert url == SLACK
    assert list(json.loads(body)) == ["text"]
    [delivery] = await world.deliveries()
    assert headers["X-Nightloom-Event"] == "scan_run.ended"
    assert headers["X-Nightloom-Delivery"] == str(delivery.id)
    expected = hmac.new(
        created["secret"].encode(),
        headers["X-Nightloom-Timestamp"].encode() + b"." + body,
        hashlib.sha256,
    ).hexdigest()
    assert headers["X-Nightloom-Signature"] == f"v1={expected}"
    assert (delivery.status, delivery.attempts, delivery.response_status) == ("delivered", 1, 200)
    # Nothing is due any more.
    assert await world.deliver(receiver) == 0


async def test_failed_deliveries_are_retried_then_given_up(world: World) -> None:
    created = await world.add()
    await _cancel(world, (await _run(world)).id)
    receiver = Sent(statuses=[500, "timeout", 503, 404, 410])
    assert await world.deliver(receiver) == 1
    [delivery] = await world.deliveries()
    assert (delivery.status, delivery.attempts, delivery.response_status) == ("pending", 1, 500)
    assert await world.deliver(receiver) == 0  # not yet due
    waits = [timedelta(minutes=m) for m in (1, 6, 36, 156)]
    for wait in waits:
        assert await world.deliver(receiver, later=wait + timedelta(seconds=1)) == 1
    [delivery] = await world.deliveries()
    assert (delivery.status, delivery.attempts, delivery.response_status) == ("failed", 5, 410)
    assert [request[2]["X-Nightloom-Delivery"] for request in receiver.requests] == [
        str(delivery.id)
    ] * 5
    assert (await world.hook(created["id"])).consecutive_failures == 1


async def test_a_webhook_that_keeps_failing_is_paused(world: World) -> None:
    created = await world.add()
    async with world.infra.sessionmaker() as db:
        await db.execute(
            update(Webhook)
            .where(Webhook.id == uuid.UUID(created["id"]))
            .values(consecutive_failures=service.DISABLE_AFTER - 1)
        )
        await db.commit()
    await _cancel(world, (await _run(world)).id)
    async with world.infra.sessionmaker() as db:
        await db.execute(update(WebhookDelivery).values(attempts=service.MAX_ATTEMPTS - 1))
        await db.commit()
    await world.deliver(Sent(statuses=["not_public"]))
    hook = await world.hook(created["id"])
    assert (hook.enabled, hook.disabled_reason) == (False, "failing")
    listed = (await world.clients["owner"].get(world.url)).json()["items"][0]
    assert listed["last_delivery"]["error"] == "not_public"

    # Turning it on again starts the count again; a success also resets it.
    owner = world.clients["owner"]
    resumed = await owner.patch(
        f"{world.url}/{created['id']}", json={"enabled": True}, headers=csrf(owner)
    )
    assert (resumed.json()["enabled"], resumed.json()["disabled_reason"]) == (True, None)
    assert resumed.json()["consecutive_failures"] == 0


async def test_a_test_is_sent_once_even_to_a_paused_webhook(world: World) -> None:
    created = await world.add(format="json")
    owner = world.clients["owner"]
    one = f"{world.url}/{created['id']}"
    await owner.patch(one, json={"enabled": False}, headers=csrf(owner))
    queued = await owner.post(f"{one}/test", headers=csrf(owner))
    assert queued.status_code == 202
    assert (queued.json()["event"], queued.json()["status"]) == ("webhook.test", "pending")
    receiver = Sent(statuses=[502])
    assert await world.deliver(receiver) == 1
    body = json.loads(receiver.requests[0][1])
    assert body["type"] == "webhook.test"
    assert "Your webhook works." in body["text"]
    deliveries = (await owner.get(f"{one}/deliveries")).json()["items"]
    assert [(d["status"], d["response_status"]) for d in deliveries] == [("failed", 502)]
    # A test never counts towards pausing.
    assert (await world.hook(created["id"])).consecutive_failures == 0


async def test_old_deliveries_are_pruned(world: World) -> None:
    created = await world.add()
    owner = world.clients["owner"]
    for _ in range(service.KEEP_DELIVERIES + 3):
        await owner.post(f"{world.url}/{created['id']}/test", headers=csrf(owner))
    assert len(await world.deliveries()) == service.KEEP_DELIVERIES
