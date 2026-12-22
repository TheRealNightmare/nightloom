"""OpenCTI servers (``/admin/opencti-servers``, admins) and pushes (``/cases/{id}/opencti-pushes``).

Admins connect OpenCTI servers: a name, the HTTPS address, an API token
(kept encrypted with ``NIGHTLOOM_AI_SECRET``, shown only as a hint) and
whether to check TLS; *Test* asks the worker to read the server's version.
Case owners push a case to one of them: the same bundle as the STIX 2.1
export, with the same redaction, entity limit and rate limit, audited as
``case.push``. See :mod:`nightloom_api.opencti.service`.
"""

import logging
import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from neo4j.exceptions import DriverError, Neo4jError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.ai.crypto import encrypt_server_key, key_hint
from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.audit.service import Actor
from nightloom_api.auth.deps import AdminUser, client_ip
from nightloom_api.cases.access import Capability, CaseAccess, can, case_access, deny_capability
from nightloom_api.config import Settings, get_settings
from nightloom_api.export import service as export_service
from nightloom_api.export.ratelimit import ExportRateLimiter
from nightloom_api.graph.repository import GraphRepository
from nightloom_api.infra.cache import get_cache
from nightloom_api.infra.db import get_session, get_sessionmaker
from nightloom_api.infra.graph import get_graph_repository
from nightloom_api.jobs.queue import JobQueue, get_job_queue
from nightloom_api.misp.models import PushStatus, TestStatus
from nightloom_api.opencti import service
from nightloom_api.opencti.models import OpenctiPush, OpenctiServer
from nightloom_api.opencti.schemas import (
    PushCreate,
    PushList,
    PushOut,
    ServerChoice,
    ServerCreate,
    ServerList,
    ServerOut,
    ServerUpdate,
)
from nightloom_api.routers.export import too_large_message, too_many_message

logger = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/admin/opencti-servers", tags=["opencti"])
case_router = APIRouter(prefix="/cases/{case_id}/opencti-pushes", tags=["opencti"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Sessionmaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
Owner = Annotated[CaseAccess, Depends(case_access(Capability.MANAGE))]

NOT_FOUND = "OpenCTI server not found."
NAME_TAKEN = "An OpenCTI server with this name already exists."
SETUP_NEEDED = (
    "Nightloom keeps API tokens encrypted with NIGHTLOOM_AI_SECRET, which is not set. "
    "Ask the operator to set it (`make secrets` writes one)."
)
WORKER_UNAVAILABLE = "The worker could not be reached. Try again in a moment."
BUSY = "A push of this case is already under way. Wait for it to finish."


def _raise(error: service.MispError) -> NoReturn:
    raise HTTPException(error.status_code, str(error)) from error


def _details(row: OpenctiServer, **extra: object) -> dict[str, object]:
    return {
        "name": row.name,
        "host": service.host_of(row.url),
        "verify_tls": row.verify_tls,
        **extra,
    }


async def _commit_or_conflict(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN) from error


async def _name_taken(db: AsyncSession, name: str, other_than: uuid.UUID | None = None) -> bool:
    statement = select(OpenctiServer.id).where(func.lower(OpenctiServer.name) == name.lower())
    if other_than is not None:
        statement = statement.where(OpenctiServer.id != other_than)
    return (await db.execute(statement.limit(1))).first() is not None


# --- servers (admins) --------------------------------------------------------------------------


@admin_router.get("", response_model=ServerList)
async def list_servers(_admin: AdminUser, db: DbSession, settings: AppSettings) -> ServerList:
    """The connected OpenCTI servers, by name (admins)."""
    rows = (
        await db.execute(select(OpenctiServer).order_by(func.lower(OpenctiServer.name)))
    ).scalars()
    return ServerList(
        items=[ServerOut.build(row) for row in rows], ready=settings.ai_secret_bytes is not None
    )


@admin_router.post("", response_model=ServerOut, status_code=status.HTTP_201_CREATED)
async def create_server(
    body: ServerCreate,
    request: Request,
    admin: AdminUser,
    db: DbSession,
    settings: AppSettings,
    queue: Queue,
) -> ServerOut:
    """Connect an OpenCTI server (admins; at most 20). Its connection is tested at once."""
    secret = settings.ai_secret_bytes
    if secret is None:
        raise HTTPException(status.HTTP_409_CONFLICT, SETUP_NEEDED)
    try:
        name = service.clean_name(body.name)
        url = service.clean_url(body.url)
        key = service.clean_key(body.api_key)
    except service.MispError as error:
        _raise(error)
    if await _name_taken(db, name):
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN)
    count = await db.scalar(select(func.count()).select_from(OpenctiServer))
    if (count or 0) >= service.MAX_SERVERS:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"There are already {service.MAX_SERVERS} OpenCTI servers. Remove one first.",
        )
    server_id = uuid.uuid4()
    nonce, ciphertext = encrypt_server_key(secret, service.KIND, server_id, key)
    row = OpenctiServer(
        id=server_id,
        name=name,
        url=url,
        key_nonce=nonce,
        key_ciphertext=ciphertext,
        key_hint=key_hint(key),
        verify_tls=body.verify_tls,
        test_status=TestStatus.TESTING.value,
        created_by=admin.id,
    )
    db.add(row)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.OPENCTI_SERVER_CREATE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(admin, client_ip(request)),
        target_type=TargetType.OPENCTI_SERVER,
        target_id=row.id,
        details=_details(row),
    )
    await _commit_or_conflict(db)
    await _queue_test(db, queue, row)
    return ServerOut.build(row)


async def _queue_test(db: AsyncSession, queue: JobQueue, row: OpenctiServer) -> None:
    try:
        await queue.enqueue_opencti_test(row.id)
    except Exception as error:
        logger.error("Could not queue an OpenCTI server test: %s", type(error).__name__)
        row.test_status = TestStatus.FAILED.value
        row.test_error = "queue_unavailable"
        await db.commit()


async def _server(db: AsyncSession, server_id: uuid.UUID) -> OpenctiServer:
    row = await db.get(OpenctiServer, server_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return row


@admin_router.patch("/{server_id}", response_model=ServerOut)
async def update_server(
    server_id: uuid.UUID,
    body: ServerUpdate,
    request: Request,
    admin: AdminUser,
    db: DbSession,
    settings: AppSettings,
    queue: Queue,
) -> ServerOut:
    """Rename a server, or change its address, key or TLS check (admins); then test it again."""
    row = await _server(db, server_id)
    changed: list[str] = []
    try:
        if body.name is not None:
            name = service.clean_name(body.name)
            if name != row.name:
                if await _name_taken(db, name, other_than=row.id):
                    raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN)
                row.name = name
                changed.append("name")
        if body.url is not None:
            url = service.clean_url(body.url)
            if url != row.url:
                row.url = url
                changed.append("url")
        if body.api_key is not None:
            key = service.clean_key(body.api_key)
            secret = settings.ai_secret_bytes
            if secret is None:
                raise HTTPException(status.HTTP_409_CONFLICT, SETUP_NEEDED)
            row.key_nonce, row.key_ciphertext = encrypt_server_key(
                secret, service.KIND, row.id, key
            )
            row.key_hint = key_hint(key)
            changed.append("api_key")
    except service.MispError as error:
        _raise(error)
    if body.verify_tls is not None and body.verify_tls != row.verify_tls:
        row.verify_tls = body.verify_tls
        changed.append("verify_tls")
    retest = bool({"url", "api_key", "verify_tls"} & set(changed))
    if retest:
        row.test_status = TestStatus.TESTING.value
        row.test_error = None
    if changed:
        await audit.record(
            db,
            action=AuditAction.OPENCTI_SERVER_UPDATE,
            outcome=AuditOutcome.SUCCESS,
            actor=Actor.for_user(admin, client_ip(request)),
            target_type=TargetType.OPENCTI_SERVER,
            target_id=row.id,
            details=_details(row, changed=changed),
        )
    await _commit_or_conflict(db)
    if retest:
        await _queue_test(db, queue, row)
    return ServerOut.build(row)


@admin_router.post(
    "/{server_id}/test", response_model=ServerOut, status_code=status.HTTP_202_ACCEPTED
)
async def test_server(
    server_id: uuid.UUID, _admin: AdminUser, db: DbSession, queue: Queue
) -> ServerOut:
    """Test the connection again (admins): the worker reads the server's version with its key."""
    row = await _server(db, server_id)
    row.test_status = TestStatus.TESTING.value
    row.test_error = None
    await db.commit()
    await _queue_test(db, queue, row)
    return ServerOut.build(row)


@admin_router.delete("/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server(
    server_id: uuid.UUID, request: Request, admin: AdminUser, db: DbSession
) -> Response:
    """Remove a server and its key (admins). Earlier pushes keep its name."""
    row = await _server(db, server_id)
    await db.delete(row)
    await audit.record(
        db,
        action=AuditAction.OPENCTI_SERVER_DELETE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(admin, client_ip(request)),
        target_type=TargetType.OPENCTI_SERVER,
        target_id=row.id,
        details=_details(row),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- pushes (case owners) ----------------------------------------------------------------------


async def _choices(db: AsyncSession) -> list[ServerChoice]:
    rows = (
        await db.execute(select(OpenctiServer).order_by(func.lower(OpenctiServer.name)))
    ).scalars()
    return [ServerChoice(id=row.id, name=row.name) for row in rows]


async def _urls(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(
        select(OpenctiServer.id, OpenctiServer.url).where(OpenctiServer.id.in_(ids))
    )
    return {server_id: url for server_id, url in rows.all()}


@case_router.get("", response_model=PushList)
async def list_pushes(access: Owner, db: DbSession) -> PushList:
    """The case's 20 newest pushes, and the servers it can be pushed to (owners)."""
    pushes = await service.recent_pushes(db, access.case.id)
    urls = await _urls(db, {push.server_id for push in pushes if push.server_id is not None})
    return PushList(
        items=[PushOut.build(push, urls.get(push.server_id)) for push in pushes],  # type: ignore[arg-type]
        servers=await _choices(db),
    )


@case_router.post("", response_model=PushOut, status_code=status.HTTP_202_ACCEPTED)
async def create_push(
    body: PushCreate,
    request: Request,
    access: Owner,
    db: DbSession,
    make_session: Sessionmaker,
    graph: Annotated[GraphRepository, Depends(get_graph_repository)],
    cache: Annotated[Redis, Depends(get_cache)],
    queue: Queue,
) -> PushOut:
    """Push the case to an OpenCTI server (owners): the STIX export's bundle, sent by the worker.

    Person-related data is redacted unless ``include_person_data`` with a
    ``reason`` of at least 10 characters. At most 100,000 entities (413),
    one push of a case at a time (409), and pushes count against the export
    limit of 10 every 10 minutes (429).
    """
    reason = body.reason.strip() if body.reason else None
    if body.include_person_data:
        if not can(access.role, Capability.EXPORT_PERSON_DATA):
            await deny_capability(db, make_session, request, access, Capability.EXPORT_PERSON_DATA)
        if reason is None or len(reason) < export_service.REASON_MIN_LENGTH:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Give a reason of at least {export_service.REASON_MIN_LENGTH} characters "
                "to include person-related data.",
            )
    server = await db.get(OpenctiServer, body.server_id)
    if server is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NOT_FOUND)
    busy = await db.scalar(
        select(func.count())
        .select_from(OpenctiPush)
        .where(
            OpenctiPush.case_id == access.case.id,
            OpenctiPush.status.in_([PushStatus.QUEUED.value, PushStatus.RUNNING.value]),
        )
    )
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY)
    try:
        counts = await graph.count_graph(access.case.id)
    except (Neo4jError, DriverError) as error:
        logger.error("Graph read failed: %s", type(error).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The graph database is unavailable."
        ) from error
    if counts.entities > export_service.MAX_EXPORT_ENTITIES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, too_large_message(counts.entities))
    try:
        retry_after = await ExportRateLimiter(cache).hit(access.user.id)
    except (RedisError, OSError) as error:
        logger.error("Export rate limit check failed: %s", type(error).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Pushes are unavailable right now."
        ) from error
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            too_many_message(retry_after),
            headers={"Retry-After": str(retry_after)},
        )
    push = OpenctiPush(
        case_id=access.case.id,
        server_id=server.id,
        server_name=server.name,
        requested_by=access.user.id,
        include_person_data=body.include_person_data,
    )
    db.add(push)
    await db.flush()
    details: dict[str, object] = {
        "platform": "opencti",
        "server": server.name,
        "host": service.host_of(server.url),
        "entities": counts.entities,
        "relationships": counts.relationships,
        "include_person_data": body.include_person_data,
    }
    if body.include_person_data:
        details["reason"] = reason
    else:
        details["redacted_entities"] = counts.person_entities
    await audit.record(
        db,
        action=AuditAction.CASE_PUSH,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=TargetType.CASE,
        target_id=access.case.id,
        case_id=access.case.id,
        details=details,
    )
    await db.commit()
    try:
        await queue.enqueue_opencti_push(push.id)
    except Exception as error:
        logger.error("Could not queue an OpenCTI push: %s", type(error).__name__)
        push.status = PushStatus.FAILED.value
        push.error = "queue_unavailable"
        await db.commit()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, WORKER_UNAVAILABLE) from error
    return PushOut.build(push, server.url)
