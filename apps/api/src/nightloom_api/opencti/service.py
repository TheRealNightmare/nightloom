"""Pushing a case to an OpenCTI server, and testing a server's connection.

Admins connect OpenCTI servers (URL, API token, whether to check TLS); case
owners push a case to one. A push builds the same bundle as the
:mod:`STIX 2.1 export <nightloom_api.export.stix>` (redaction, the 100,000-entity
limit and the export rate limit apply, and it is audited as ``case.push``),
then, in the worker, uploads it to OpenCTI's file import (the GraphQL
``uploadImport`` mutation, as *Data → Import* does in OpenCTI's own UI). An
import connector there, normally *ImportFileStix* run automatically, turns
it into OpenCTI's knowledge.

Pushing again updates rather than duplicates: the bundle's STIX IDs are
derived from the entities' keys, and OpenCTI merges objects with the same
ID. Redacted entities get **stable pseudonyms per case and server** (an HMAC
of the case and server with ``NIGHTLOOM_AI_SECRET``), so their IDs stay the
same too. Objects of entities removed from the case stay in OpenCTI.

Requests go from the worker with a plain HTTP client: the servers are set up
by admins and are often on the operator's own network. HTTPS only, no
redirects, the token as a bearer token and nowhere else.
"""

import hmac
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from neo4j.exceptions import DriverError, Neo4jError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api import __version__
from nightloom_api.ai.crypto import KeyDecryptionError, decrypt_server_key
from nightloom_api.auth import clock
from nightloom_api.auth.models import User
from nightloom_api.cases.models import Case
from nightloom_api.config import Settings
from nightloom_api.export.formats import ExportFormat, ExportHeader
from nightloom_api.export.redaction import Redactor
from nightloom_api.export.service import stream_export
from nightloom_api.graph.repository import GraphRepository
from nightloom_api.misp import service as misp
from nightloom_api.misp.models import PushStatus, TestStatus
from nightloom_api.opencti.models import OpenctiPush, OpenctiServer

KIND = "opencti"
NAME_MAX_LENGTH = misp.NAME_MAX_LENGTH
URL_MAX_LENGTH = misp.URL_MAX_LENGTH
KEY_MAX_LENGTH = misp.KEY_MAX_LENGTH
MAX_SERVERS = misp.MAX_SERVERS
# OpenCTI refuses request bodies over its APP__MAX_PAYLOAD_BODY_SIZE, 50 MB by default.
MAX_BUNDLE_BYTES = 48 * 1024 * 1024
PUSH_TIMEOUT_SECONDS = 120.0
TEST_TIMEOUT_SECONDS = 15.0

_VERSION = re.compile(r"^[0-9A-Za-z.\-+ ]{1,40}$")
_GRAPHQL = "/graphql"

TEST_QUERY = "query NightloomTest { about { version } me { name } }"
UPLOAD_QUERY = "mutation NightloomUpload($file: Upload!) { uploadImport(file: $file) { id name } }"

MispError = misp.MispError
PushFailedError = misp.PushFailedError
clean_name = misp.clean_name
host_of = misp.host_of


def clean_url(url: str) -> str:
    """The server's base URL (``https://…``, without ``/graphql`` or a trailing slash)."""
    cleaned = misp.clean_url(url)
    if cleaned.lower().endswith(_GRAPHQL):
        cleaned = cleaned[: -len(_GRAPHQL)].rstrip("/")
    return misp.clean_url(cleaned)


def clean_key(key: str) -> str:
    cleaned = key.strip()
    if not 1 <= len(cleaned) <= KEY_MAX_LENGTH or any(c.isspace() for c in cleaned):
        raise MispError(
            "Give the OpenCTI API token (from your profile in OpenCTI), without spaces."
        )
    return cleaned


def pseudonym_secret(secret: bytes, server_id: uuid.UUID, case_id: uuid.UUID) -> bytes:
    """The redaction key for pushes of a case to a server: the same on every push."""
    return hmac.new(secret, f"opencti-push:v1:{server_id}:{case_id}".encode(), "sha256").digest()


def imports_link(server_url: str) -> str:
    """Where OpenCTI lists uploaded files and their imports."""
    return f"{server_url}/dashboard/data/import"


# --- the worker's side -----------------------------------------------------------------------

HttpFactory = Callable[[OpenctiServer, float], httpx.AsyncClient]


def http_client(server: OpenctiServer, timeout: float) -> httpx.AsyncClient:
    """A client for one server: its TLS setting, no redirects, no proxies from the environment."""
    return httpx.AsyncClient(
        verify=server.verify_tls,
        timeout=httpx.Timeout(timeout),
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": f"Nightloom/{__version__}"},
    )


_ERROR_CODES = {
    "AUTH_REQUIRED": "unauthorized",
    "AuthRequired": "unauthorized",
    "FORBIDDEN_ACCESS": "forbidden",
    "ForbiddenAccess": "forbidden",
}


async def _graphql(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    *,
    json_body: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    data: dict[str, str] | None = None,
) -> dict[str, Any]:
    """POST to ``/graphql``; the ``data`` of the answer, or :class:`PushFailedError`."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        # OpenCTI's Apollo server refuses multipart requests without it (CSRF protection).
        "apollo-require-preflight": "true",
    }
    try:
        response = await client.post(
            base_url + _GRAPHQL, headers=headers, json=json_body, files=files, data=data
        )
    except httpx.HTTPError as error:
        raise PushFailedError(misp.failure_reason(error)) from None
    if response.status_code in (401, 403):
        raise PushFailedError("unauthorized" if response.status_code == 401 else "forbidden")
    if not 200 <= response.status_code < 300:
        raise PushFailedError(f"http_{response.status_code}")
    try:
        answer = response.json()
    except ValueError:
        raise PushFailedError("not_opencti") from None
    if not isinstance(answer, dict):
        raise PushFailedError("not_opencti")
    errors = answer.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0] if isinstance(errors[0], dict) else {}
        extensions = first.get("extensions")
        code = extensions.get("code") if isinstance(extensions, dict) else None
        raise PushFailedError(_ERROR_CODES.get(str(code), "refused"))
    result = answer.get("data")
    if not isinstance(result, dict):
        raise PushFailedError("not_opencti")
    return result


@dataclass(frozen=True)
class Uploaded:
    file_id: str
    objects: int


def _file_name(case: Case) -> str:
    return f"nightloom-{case.id}.stix.json"


async def send_bundle(
    client: httpx.AsyncClient, base_url: str, token: str, name: str, body: bytes
) -> Uploaded:
    """Upload the bundle to OpenCTI's file import (a GraphQL multipart request)."""
    objects = json.loads(body).get("objects", [])
    operations = {"query": UPLOAD_QUERY, "variables": {"file": None}}
    result = await _graphql(
        client,
        base_url,
        token,
        data={
            "operations": json.dumps(operations),
            "map": json.dumps({"0": ["variables.file"]}),
        },
        files={"0": (name, body, "application/json")},
    )
    upload = result.get("uploadImport")
    file_id = upload.get("id") if isinstance(upload, dict) else None
    if not isinstance(file_id, str) or not file_id:
        raise PushFailedError("not_opencti")
    return Uploaded(file_id=file_id[:500], objects=len(objects) if isinstance(objects, list) else 0)


async def build_bundle(
    graph: GraphRepository,
    case: Case,
    *,
    exported_by: str,
    include_person_data: bool,
    pseudonyms: bytes,
) -> bytes:
    """The case as a STIX 2.1 bundle, as the export writes it (at most 48 MB)."""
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
        async for chunk in stream_export(graph, case.id, ExportFormat.STIX, header, redactor):
            size += len(chunk)
            if size > MAX_BUNDLE_BYTES:
                raise PushFailedError("too_large")
            parts.append(chunk)
    except (Neo4jError, DriverError):
        raise PushFailedError("graph_unavailable") from None
    return b"".join(parts)


async def _finish(
    sessionmaker: async_sessionmaker[AsyncSession],
    push_id: uuid.UUID,
    *,
    uploaded: Uploaded | None = None,
    error: str | None = None,
) -> str:
    async with sessionmaker() as db, db.begin():
        push = await db.get(OpenctiPush, push_id, with_for_update=True)
        if push is None:
            return "gone"
        push.finished_at = clock.utcnow()
        if uploaded is not None:
            push.status = PushStatus.DONE.value
            push.file_id = uploaded.file_id
            push.objects = uploaded.objects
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
        push = await db.get(OpenctiPush, push_id)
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
        push = await db.get(OpenctiPush, push_id, with_for_update=True)
        if push is None or push.status != PushStatus.QUEUED.value:
            return "skipped"
        push.status = PushStatus.RUNNING.value
        server = await db.get(OpenctiServer, push.server_id) if push.server_id else None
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
        token = decrypt_server_key(secret, KIND, server.id, server.key_nonce, server.key_ciphertext)
    except KeyDecryptionError:
        return await _finish(sessionmaker, push_id, error="key_unreadable")
    try:
        body = await build_bundle(
            graph,
            case,
            exported_by=exported_by,
            include_person_data=include,
            pseudonyms=pseudonym_secret(secret, server.id, case.id),
        )
        async with http(server, PUSH_TIMEOUT_SECONDS) as client:
            uploaded = await send_bundle(client, server.url, token, _file_name(case), body)
    except PushFailedError as failure:
        return await _finish(sessionmaker, push_id, error=failure.reason)
    return await _finish(sessionmaker, push_id, uploaded=uploaded)


async def run_test(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    server_id: uuid.UUID,
    http: HttpFactory = http_client,
) -> str:
    """Read the server's version with its token (the worker's task). Returns the test's status."""
    async with sessionmaker() as db:
        server = await db.get(OpenctiServer, server_id)
        if server is None:
            return "gone"
        db.expunge(server)
    status, version, error = TestStatus.FAILED.value, None, None
    secret = settings.ai_secret_bytes
    try:
        if secret is None:
            raise PushFailedError("no_secret")
        try:
            token = decrypt_server_key(
                secret, KIND, server.id, server.key_nonce, server.key_ciphertext
            )
        except KeyDecryptionError:
            raise PushFailedError("key_unreadable") from None
        async with http(server, TEST_TIMEOUT_SECONDS) as client:
            result = await _graphql(client, server.url, token, json_body={"query": TEST_QUERY})
        about = result.get("about")
        found = about.get("version") if isinstance(about, dict) else None
        if not isinstance(found, str) or not _VERSION.match(found):
            raise PushFailedError("not_opencti")
        if not isinstance(result.get("me"), dict):
            raise PushFailedError("unauthorized")
        status, version = TestStatus.OK.value, found
    except PushFailedError as failure:
        error = failure.reason
    async with sessionmaker() as db, db.begin():
        row = await db.get(OpenctiServer, server_id, with_for_update=True)
        if row is None:
            return "gone"
        row.test_status = status
        row.test_error = error
        row.version = version if status == TestStatus.OK.value else row.version
        row.tested_at = clock.utcnow()
    return status


async def recent_pushes(db: AsyncSession, case_id: uuid.UUID, limit: int = 20) -> list[OpenctiPush]:
    return list(
        (
            await db.execute(
                select(OpenctiPush)
                .where(OpenctiPush.case_id == case_id)
                .order_by(OpenctiPush.created_at.desc(), OpenctiPush.id.desc())
                .limit(limit)
            )
        ).scalars()
    )


__all__ = [
    "KIND",
    "MAX_SERVERS",
    "MispError",
    "PushFailedError",
    "Uploaded",
    "build_bundle",
    "clean_key",
    "clean_name",
    "clean_url",
    "fail_unfinished_push",
    "host_of",
    "http_client",
    "imports_link",
    "pseudonym_secret",
    "recent_pushes",
    "run_push",
    "run_test",
    "send_bundle",
]
