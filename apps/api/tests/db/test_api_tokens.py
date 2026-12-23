"""Personal API tokens: managing them, and the few routes they may use."""

import uuid
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from nightloom_api.audit.models import AuditEvent
from nightloom_api.auth import clock, tokens
from nightloom_api.auth.models import ApiToken, Role, User
from nightloom_api.custody.models import CustodyEvent
from nightloom_api.infra import Infra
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
PNG = b"\x89PNG\r\n\x1a\nfake picture"


@pytest.fixture
async def ada(make_user: UserFactory, new_client: ClientFactory) -> AsyncClient:
    await make_user("ada@example.org", Role.ANALYST, display_name="Ada Analyst")
    client = new_client()
    assert (await login(client, email="ada@example.org")).status_code == 200
    return client


async def _token(client: AsyncClient, name: str = "Laptop browser", days: int = 90) -> str:
    made = await client.post(
        f"{PREFIX}/api-tokens", json={"name": name, "days": days}, headers=csrf(client)
    )
    assert made.status_code == 201, made.text
    secret = made.json()["token"]
    assert isinstance(secret, str)
    return secret


def bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


async def test_tokens_are_created_listed_and_deleted(ada: AsyncClient, infra: Infra) -> None:
    made = await ada.post(
        f"{PREFIX}/api-tokens", json={"name": "  Laptop browser ", "days": 30}, headers=csrf(ada)
    )
    assert made.status_code == 201
    body = made.json()
    secret, item = body["token"], body["item"]
    assert secret.startswith("nlt_") and len(secret) == 47
    assert item["name"] == "Laptop browser"
    assert item["prefix"] == secret[:10]
    assert item["last_used_at"] is None

    listed = (await ada.get(f"{PREFIX}/api-tokens")).json()
    assert listed["max_tokens"] == 10 and listed["lifetimes_days"] == [30, 90, 365]
    assert [t["id"] for t in listed["items"]] == [item["id"]]
    assert secret not in str(listed)
    async with infra.sessionmaker() as db:
        stored = await db.scalar(select(ApiToken.token_hash))
    assert stored == tokens.hash_token(secret) != secret

    refused = await ada.post(
        f"{PREFIX}/api-tokens", json={"name": "x", "days": 7}, headers=csrf(ada)
    )
    assert refused.status_code == 422

    gone = await ada.delete(f"{PREFIX}/api-tokens/{item['id']}", headers=csrf(ada))
    assert gone.status_code == 204
    assert (
        await ada.get(f"{PREFIX}/api-tokens/current", headers=bearer(secret))
    ).status_code == 401
    assert (
        await ada.delete(f"{PREFIX}/api-tokens/{item['id']}", headers=csrf(ada))
    ).status_code == 404

    async with infra.sessionmaker() as db:
        events = (
            await db.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("api_token.%"))
                .order_by(AuditEvent.id)
            )
        ).all()
    assert [(e.action, e.details["prefix"]) for e in events] == [
        ("api_token.create", item["prefix"]),
        ("api_token.delete", item["prefix"]),
    ]
    assert secret not in str([e.details for e in events])


async def test_at_most_ten_tokens(ada: AsyncClient) -> None:
    for number in range(tokens.MAX_TOKENS_PER_USER):
        await _token(ada, f"Token {number}")
    full = await ada.post(
        f"{PREFIX}/api-tokens", json={"name": "One more", "days": 90}, headers=csrf(ada)
    )
    assert full.status_code == 409


async def test_a_token_works_only_where_the_extension_needs_it(
    ada: AsyncClient, new_client: ClientFactory, infra: Infra
) -> None:
    secret = await _token(ada)
    created = await ada.post(f"{PREFIX}/cases", json=CASE, headers=csrf(ada))
    case_id = created.json()["id"]
    extension = new_client()  # no cookies, no CSRF token

    me = await extension.get(f"{PREFIX}/api-tokens/current", headers=bearer(secret))
    assert me.status_code == 200
    assert me.json()["display_name"] == "Ada Analyst"
    assert me.json()["token"]["name"] == "Laptop browser"
    cases = await extension.get(f"{PREFIX}/cases", headers=bearer(secret))
    assert [c["id"] for c in cases.json()["items"]] == [case_id]

    found = await extension.post(
        f"{PREFIX}/cases/{case_id}/extractions",
        json={"text": "Phishing kit on examp1e-login.com, see https://examp1e-login.com/a"},
        headers=bearer(secret),
    )
    assert found.status_code == 201, found.text
    assert {f["type"] for f in found.json()["findings"]} >= {"domain", "url"}

    kept = await extension.post(
        f"{PREFIX}/cases/{case_id}/evidence-items",
        params={"filename": "screenshot.png", "description": "From the browser extension"},
        content=PNG,
        headers={**bearer(secret), "Content-Type": "application/octet-stream"},
    )
    assert kept.status_code == 201, kept.text
    async with infra.sessionmaker() as db:
        labels = (await db.scalars(select(CustodyEvent.actor_label))).all()
        used = await db.scalar(select(ApiToken.last_used_at))
    assert labels == [f"ada@example.org via token {secret[:10]}"]
    assert used is not None

    # Anything else: refused, even what the user could do when signed in.
    for method, path in [
        ("GET", f"/cases/{case_id}"),
        ("GET", f"/cases/{case_id}/members"),
        ("DELETE", f"/cases/{case_id}"),
    ]:
        refused = await extension.request(method, f"{PREFIX}{path}", headers=bearer(secret))
        assert refused.status_code == 403, (method, path, refused.text)
        assert "API token" in refused.json()["detail"]
    # Session-only routes (your account, your tokens) never look at the header.
    for method, path in [("GET", "/auth/me"), ("GET", "/api-tokens"), ("POST", "/api-tokens")]:
        refused = await extension.request(method, f"{PREFIX}{path}", headers=bearer(secret))
        assert refused.status_code == 401, (method, path)
    # Signed in with the cookie, "current" has no token to describe.
    assert (await ada.get(f"{PREFIX}/api-tokens/current")).status_code == 400


async def test_a_token_stops_working(ada: AsyncClient, infra: Infra) -> None:
    secret = await _token(ada)
    url = f"{PREFIX}/api-tokens/current"
    assert (await ada.get(url, headers=bearer("nlt_" + "x" * 43))).status_code == 401
    assert (await ada.get(url, headers=bearer("not-a-token"))).status_code == 401

    async with infra.sessionmaker() as db:
        await db.execute(update(User).values(must_change_password=True))
        await db.commit()
    blocked = await ada.get(url, headers=bearer(secret))
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "password_change_required"

    async with infra.sessionmaker() as db:
        await db.execute(update(User).values(must_change_password=False, is_active=False))
        await db.commit()
    assert (await ada.get(url, headers=bearer(secret))).status_code == 401

    async with infra.sessionmaker() as db:
        await db.execute(update(User).values(is_active=True))
        await db.execute(update(ApiToken).values(expires_at=clock.utcnow() - timedelta(seconds=1)))
        await db.commit()
    assert (await ada.get(url, headers=bearer(secret))).status_code == 401


async def test_someone_elses_token_cannot_be_deleted(
    ada: AsyncClient, make_user: UserFactory, new_client: ClientFactory
) -> None:
    await _token(ada)
    token_id = (await ada.get(f"{PREFIX}/api-tokens")).json()["items"][0]["id"]
    await make_user("bob@example.org", Role.ANALYST, display_name="Bob")
    bob = new_client()
    assert (await login(bob, email="bob@example.org")).status_code == 200
    assert (await bob.get(f"{PREFIX}/api-tokens")).json()["items"] == []
    refused = await bob.delete(f"{PREFIX}/api-tokens/{token_id}", headers=csrf(bob))
    assert refused.status_code == 404
    assert uuid.UUID(token_id)


@pytest.mark.graph
async def test_a_token_adds_entities(
    ada: AsyncClient, new_client: ClientFactory, infra: Infra
) -> None:
    secret = await _token(ada)
    case_id = (await ada.post(f"{PREFIX}/cases", json=CASE, headers=csrf(ada))).json()["id"]
    added = await new_client().post(
        f"{PREFIX}/cases/{case_id}/entities",
        json={"type": "domain", "value": "Example.org", "note": "Seen at https://example.org/"},
        headers=bearer(secret),
    )
    assert added.status_code == 201, added.text
    assert added.json()["key"] == "domain:example.org"
    async with infra.sessionmaker() as db:
        event = await db.scalar(select(AuditEvent).where(AuditEvent.action == "entity.create"))
    assert event is not None
    assert event.actor_label == f"ada@example.org via token {secret[:10]}"
