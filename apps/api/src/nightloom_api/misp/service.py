"""Pushing a case to a MISP server, and testing a server's connection.

Admins connect MISP servers (URL, API key, whether to check TLS); case
owners push a case to one. A push builds the same event as the
:mod:`MISP export <nightloom_api.export.misp>` (redaction, the 100,000-entity
limit and the export rate limit apply, and it is audited as
``case.push``), then, in the worker:

1. ``GET /events/view/<uuid>``: the event's UUID is derived from the case,
   so a later push finds the event an earlier one made;
2. ``POST /events/edit/<uuid>`` when it exists, else ``POST /events/add``.

MISP updates attributes with the same UUID and adds new ones; attributes of
entities removed from the case stay in MISP until someone deletes them
there. Redacted entities get **stable pseudonyms per case and server**
(HMAC of the case and server with ``NIGHTLOOM_AI_SECRET``): a random key per
push, as downloads use, would add a new copy of every redacted attribute on
each push.

Requests go from the worker with a plain HTTP client: the servers are set
up by admins and are often on the operator's own network. HTTPS only, no
redirects, the key in MISP's ``Authorization`` header and nowhere else.
"""

import hmac
import json
import re
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from neo4j.exceptions import DriverError, Neo4jError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api import __version__
from nightloom_api.ai.crypto import KeyDecryptionError, decrypt_misp_key
from nightloom_api.auth import clock
from nightloom_api.auth.models import User
from nightloom_api.cases.models import Case
from nightloom_api.config import Settings
from nightloom_api.export.formats import ExportFormat, ExportHeader
from nightloom_api.export.redaction import Redactor
from nightloom_api.export.service import stream_export
from nightloom_api.graph.repository import GraphRepository
from nightloom_api.misp.models import MispPush, MispServer, PushStatus, TestStatus

NAME_MAX_LENGTH = 60
URL_MAX_LENGTH = 2000
KEY_MAX_LENGTH = 200
MAX_SERVERS = 20
# A pushed event larger than this is refused (MISP would struggle anyway).
MAX_EVENT_BYTES = 64 * 1024 * 1024
PUSH_TIMEOUT_SECONDS = 120.0
TEST_TIMEOUT_SECONDS = 15.0
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_VERSION = re.compile(r"^[0-9A-Za-z.\-+ ]{1,40}$")


class MispError(Exception):
    """``str(error)`` is safe to return to the client."""

    status_code = 422

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


def clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not 1 <= len(cleaned) <= NAME_MAX_LENGTH or _CONTROL.search(cleaned):
        raise MispError(f"name must be 1 to {NAME_MAX_LENGTH} characters of plain text.")
    return cleaned


def clean_url(url: str) -> str:
    """The server's base URL without a trailing slash: HTTPS, a host, no user name or password.

    Private addresses are allowed: admins set servers up, and MISP often runs
    on the operator's own network.
    """
    cleaned = url.strip().rstrip("/")
    if not cleaned or len(cleaned) > URL_MAX_LENGTH or any(c.isspace() for c in cleaned):
        raise MispError(f"Give a URL of at most {URL_MAX_LENGTH} characters, without spaces.")
    parts = urlsplit(cleaned)
    if parts.scheme.lower() != "https":
        raise MispError("The URL must start with https:// (the API key travels with each request).")
    if parts.username is not None or parts.password is not None:
        raise MispError("Leave the user name and password out of the URL.")
    if not parts.hostname:
        raise MispError("The URL has no host.")
    if parts.query or parts.fragment:
        raise MispError("Give the server's address without ? or #.")
    return f"https://{parts.netloc.lower()}{parts.path}"


def clean_key(key: str) -> str:
    cleaned = key.strip()
    if not 1 <= len(cleaned) <= KEY_MAX_LENGTH or any(c.isspace() for c in cleaned):
        raise MispError("Give the MISP API key (an authentication key), without spaces.")
    return cleaned


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def pseudonym_secret(secret: bytes, server_id: uuid.UUID, case_id: uuid.UUID) -> bytes:
    """The redaction key for pushes of a case to a server: the same on every push."""
    return hmac.new(secret, f"misp-push:v1:{server_id}:{case_id}".encode(), "sha256").digest()


def event_link(server_url: str, misp_event_id: str | None) -> str | None:
    if misp_event_id is None or not misp_event_id.isdigit():
        return None
    return f"{server_url}/events/view/{misp_event_id}"


# --- the worker's side -----------------------------------------------------------------------


class PushFailedError(Exception):
    """A push or test that failed; ``reason`` is one word (http_403, timeout, ...)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def failure_reason(error: BaseException) -> str:
    current: BaseException | None = error
    while current is not None:
        if isinstance(current, ssl.SSLError):
            return "tls"
        current = current.__cause__ or current.__context__
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    if isinstance(error, httpx.ConnectError):
        return "connect"
    return "network"


HttpFactory = Callable[[MispServer, float], httpx.AsyncClient]


def http_client(server: MispServer, timeout: float) -> httpx.AsyncClient:
    """A client for one server: its TLS setting, no redirects, no proxies from the environment."""
    return httpx.AsyncClient(
        verify=server.verify_tls,
        timeout=httpx.Timeout(timeout),
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": f"Nightloom/{__version__}"},
    )


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": key, "Accept": "application/json", "Content-Type": "application/json"}


async def _request(
    client: httpx.AsyncClient, method: str, url: str, key: str, body: bytes | None = None
) -> httpx.Response:
    try:
        return await client.request(method, url, content=body, headers=_headers(key))
    except httpx.HTTPError as error:
        raise PushFailedError(failure_reason(error)) from None


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        raise PushFailedError("invalid_response") from None


@dataclass(frozen=True)
class Pushed:
    action: str
    event_uuid: str
    misp_event_id: str | None
    attributes: int


async def send_event(client: httpx.AsyncClient, base_url: str, key: str, body: bytes) -> Pushed:
    """Add the event, or edit the one an earlier push made (same UUID)."""
    event = json.loads(body)["Event"]
    event_uuid = str(event["uuid"])
    attributes = len(event.get("Attribute", []))
    found = await _request(client, "GET", f"{base_url}/events/view/{event_uuid}", key)
    if found.status_code in (401, 405):
        raise PushFailedError(f"http_{found.status_code}")
    if found.status_code == 200:
        response = await _request(client, "POST", f"{base_url}/events/edit/{event_uuid}", key, body)
        action = "updated"
    else:
        # 404 (or 403: MISP hides events the key may not see).
        response = await _request(client, "POST", f"{base_url}/events/add", key, body)
        action = "added"
    if not 200 <= response.status_code < 300:
        raise PushFailedError(f"http_{response.status_code}")
    answer = _json(response)
    misp_event = answer.get("Event") if isinstance(answer, dict) else None
    event_id = misp_event.get("id") if isinstance(misp_event, dict) else None
    return Pushed(
        action=action,
        event_uuid=event_uuid,
        misp_event_id=str(event_id) if isinstance(event_id, (str, int)) else None,
        attributes=attributes,
    )


async def build_event(
    graph: GraphRepository,
    case: Case,
    *,
    exported_by: str,
    include_person_data: bool,
    pseudonyms: bytes,
) -> bytes:
    """The case as a MISP event, as the export writes it (at most :data:`MAX_EVENT_BYTES`)."""
    header = ExportHeader(
        case_id=str(case.id),
        title=case.title,
        legal_basis=case.legal_basis.value,
        exported_at=clock.utcnow(),
        exported_by_label=exported_by,
        nightloom_version=__version__,
        include_person_data=include_person_data,
    )
    redactor = Redactor(include_person_data=include_person_data, secret=pseudonyms)
    parts: list[bytes] = []
    size = 0
    try:
        async for chunk in stream_export(graph, case.id, ExportFormat.MISP, header, redactor):
            size += len(chunk)
            if size > MAX_EVENT_BYTES:
                raise PushFailedError("too_large")
            parts.append(chunk)
    except (Neo4jError, DriverError):
        raise PushFailedError("graph_unavailable") from None
    return b"".join(parts)


async def _finish(
    sessionmaker: async_sessionmaker[AsyncSession],
    push_id: uuid.UUID,
    *,
    pushed: Pushed | None = None,
    error: str | None = None,
) -> str:
    async with sessionmaker() as db, db.begin():
        push = await db.get(MispPush, push_id, with_for_update=True)
        if push is None:
            return "gone"
        push.finished_at = clock.utcnow()
        if pushed is not None:
            push.status = PushStatus.DONE.value
            push.action = pushed.action
            push.event_uuid = pushed.event_uuid
            push.misp_event_id = pushed.misp_event_id
            push.attributes = pushed.attributes
            push.error = None
        else:
            push.status = PushStatus.FAILED.value
            push.error = error
        return push.status


async def fail_unfinished_push(
    sessionmaker: async_sessionmaker[AsyncSession], push_id: uuid.UUID, reason: str
) -> str:
    """Mark a push that is still queued or running as failed (the worker ran out of time)."""
    async with sessionmaker() as db:
        push = await db.get(MispPush, push_id)
        if push is None or push.status in (PushStatus.DONE.value, PushStatus.FAILED.value):
            return push.status if push is not None else "gone"
    return await _finish(sessionmaker, push_id, error=reason)


async def run_push(
    sessionmaker: async_sessionmaker[AsyncSession],
    graph: GraphRepository,
    settings: Settings,
    push_id: uuid.UUID,
    http: HttpFactory = http_client,
) -> str:
    """Do one queued push (the worker's task). Returns its final status."""
    async with sessionmaker() as db, db.begin():
        push = await db.get(MispPush, push_id, with_for_update=True)
        if push is None or push.status != PushStatus.QUEUED.value:
            return "skipped"
        push.status = PushStatus.RUNNING.value
        server = await db.get(MispServer, push.server_id) if push.server_id else None
        case = await db.get(Case, push.case_id)
        requester = await db.get(User, push.requested_by) if push.requested_by else None
        include = push.include_person_data
        exported_by = requester.display_name if requester is not None else "Nightloom"
        if server is not None:
            db.expunge(server)
        if case is not None:
            db.expunge(case)
    if server is None or case is None:
        return await _finish(sessionmaker, push_id, error="server_removed")
    secret = settings.ai_secret_bytes
    if secret is None:
        return await _finish(sessionmaker, push_id, error="no_secret")
    try:
        key = decrypt_misp_key(secret, server.id, server.key_nonce, server.key_ciphertext)
    except KeyDecryptionError:
        return await _finish(sessionmaker, push_id, error="key_unreadable")
    try:
        body = await build_event(
            graph,
            case,
            exported_by=exported_by,
            include_person_data=include,
            pseudonyms=pseudonym_secret(secret, server.id, case.id),
        )
        async with http(server, PUSH_TIMEOUT_SECONDS) as client:
            pushed = await send_event(client, server.url, key, body)
    except PushFailedError as failure:
        return await _finish(sessionmaker, push_id, error=failure.reason)
    return await _finish(sessionmaker, push_id, pushed=pushed)


async def run_test(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    server_id: uuid.UUID,
    http: HttpFactory = http_client,
) -> str:
    """Read the server's version with its key (the worker's task). Returns the test's status."""
    async with sessionmaker() as db:
        server = await db.get(MispServer, server_id)
        if server is None:
            return "gone"
        db.expunge(server)
    status, version, error = TestStatus.FAILED.value, None, None
    secret = settings.ai_secret_bytes
    try:
        if secret is None:
            raise PushFailedError("no_secret")
        try:
            key = decrypt_misp_key(secret, server.id, server.key_nonce, server.key_ciphertext)
        except KeyDecryptionError:
            raise PushFailedError("key_unreadable") from None
        async with http(server, TEST_TIMEOUT_SECONDS) as client:
            response = await _request(client, "GET", f"{server.url}/servers/getVersion", key)
        if response.status_code != 200:
            raise PushFailedError(f"http_{response.status_code}")
        answer = _json(response)
        found = answer.get("version") if isinstance(answer, dict) else None
        if not isinstance(found, str) or not _VERSION.match(found):
            raise PushFailedError("not_misp")
        status, version = TestStatus.OK.value, found
    except PushFailedError as failure:
        error = failure.reason
    async with sessionmaker() as db, db.begin():
        row = await db.get(MispServer, server_id, with_for_update=True)
        if row is None:
            return "gone"
        row.test_status = status
        row.test_error = error
        row.version = version if status == TestStatus.OK.value else row.version
        row.tested_at = clock.utcnow()
    return status


async def recent_pushes(db: AsyncSession, case_id: uuid.UUID, limit: int = 20) -> list[MispPush]:
    return list(
        (
            await db.execute(
                select(MispPush)
                .where(MispPush.case_id == case_id)
                .order_by(MispPush.created_at.desc(), MispPush.id.desc())
                .limit(limit)
            )
        ).scalars()
    )


__all__ = [
    "MAX_SERVERS",
    "MispError",
    "PushFailedError",
    "Pushed",
    "build_event",
    "clean_key",
    "clean_name",
    "clean_url",
    "event_link",
    "fail_unfinished_push",
    "host_of",
    "http_client",
    "pseudonym_secret",
    "recent_pushes",
    "run_push",
    "run_test",
    "send_event",
]
