"""Live updates for the signed-in user, as one server-sent event stream per browser tab.

``GET /live`` streams the user's own hints (their mentions changed); with
``?case=<id>`` it also streams the case's hints (the graph or an entity's
comments changed) and who else has the case open. The stream never holds a
database connection: it checks the session and the membership in short
transactions of its own, again every :data:`CHECK_SECONDS`, and ends when
either is gone.
"""

import json
import secrets
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any, cast

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.audit.service import Actor
from nightloom_api.auth import sessions
from nightloom_api.auth.deps import NOT_AUTHENTICATED, PasswordChangeRequiredError, client_ip
from nightloom_api.auth.models import Session, User
from nightloom_api.cases.access import CASE_NOT_FOUND, record_denial
from nightloom_api.cases.models import CaseMember
from nightloom_api.infra.cache import get_cache
from nightloom_api.infra.db import get_sessionmaker
from nightloom_api.live import presence
from nightloom_api.live.events import Kind, case_changed, case_channel, user_channel
from nightloom_api.live.hub import LiveHub, Subscriber, TooManyStreamsError

router = APIRouter(tags=["live"])

# A comment line this often keeps proxies from closing a quiet stream; the
# session, the membership and this stream's presence are checked as often.
CHECK_SECONDS = 15.0
# Hints that arrive this close together go out as one batch.
BATCH_SECONDS = 0.5
# How long the browser waits before reconnecting a dropped stream.
RETRY_MILLISECONDS = 5000
TOO_MANY_STREAMS = "Too many live update streams are open. Close a few tabs."

Sessionmaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker)]
Cache = Annotated[Redis, Depends(get_cache)]


def get_live_hub(request: Request, cache: Cache) -> LiveHub:
    """FastAPI dependency: the process's hub, created on first use."""
    hub = getattr(request.app.state, "live_hub", None)
    if hub is None:
        hub = LiveHub(cache)
        request.app.state.live_hub = hub
    return cast(LiveHub, hub)


Hub = Annotated[LiveHub, Depends(get_live_hub)]


@dataclass(frozen=True)
class Viewer:
    user_id: uuid.UUID
    display_name: str
    session_id: uuid.UUID
    case_id: uuid.UUID | None


async def _sign_in(
    request: Request, make_session: async_sessionmaker[AsyncSession], case_id: uuid.UUID | None
) -> Viewer:
    """The signed-in user (401/403 as elsewhere) and, with a case, their membership (404)."""
    token = request.cookies.get(sessions.SESSION_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    async with make_session() as db:
        ctx = await sessions.resolve(db, token)
        if ctx is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
        user = ctx.user
        if user.must_change_password:
            raise PasswordChangeRequiredError
        viewer = Viewer(
            user_id=user.id,
            display_name=user.display_name,
            session_id=ctx.session.id,
            case_id=case_id,
        )
        actor = Actor.for_user(user, client_ip(request))
        global_role = user.role
        member = case_id is None or await _is_member(db, case_id, user.id)
    if not member:
        assert case_id is not None  # noqa: S101 - only cases have members
        await record_denial(
            make_session,
            request,
            actor=actor,
            case_id=case_id,
            global_role=global_role,
            reason="not_a_member",
        )
        raise HTTPException(status.HTTP_404_NOT_FOUND, CASE_NOT_FOUND)
    return viewer


async def _is_member(db: AsyncSession, case_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    found = await db.scalar(
        select(CaseMember.user_id).where(
            CaseMember.case_id == case_id, CaseMember.user_id == user_id
        )
    )
    return found is not None


async def still_allowed(make_session: async_sessionmaker[AsyncSession], viewer: Viewer) -> bool:
    """The session is still valid (without refreshing its idle timer) and so is the membership."""
    async with make_session() as db:
        row = (
            await db.execute(
                select(Session, User.is_active)
                .join(User, Session.user_id == User.id)
                .where(Session.id == viewer.session_id)
            )
        ).first()
        if row is None or not row[1] or sessions.is_expired(row[0]):
            return False
        if viewer.case_id is not None:
            return await _is_member(db, viewer.case_id, viewer.user_id)
        return True


def frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def _present(cache: Redis, case_id: uuid.UUID) -> dict[str, Any]:
    people = await presence.present(cache, case_id)
    return {"presence": [{"user_id": p.user_id, "display_name": p.display_name} for p in people]}


async def event_stream(
    viewer: Viewer,
    subscriber: Subscriber,
    cache: Redis,
    allowed: Callable[[], Awaitable[bool]],
    *,
    check_seconds: float = CHECK_SECONDS,
    batch_seconds: float = BATCH_SECONDS,
) -> AsyncIterator[str]:
    """The stream's text: a ready event, then hints as they come, until access ends."""
    case_id = viewer.case_id
    stream_id = secrets.token_hex(8)
    joined = False
    try:
        ready: dict[str, Any] = {}
        if case_id is not None:
            await presence.touch(cache, case_id, stream_id, viewer.user_id, viewer.display_name)
            joined = True
            await _announce(cache, case_id, viewer.user_id)
            ready = await _present(cache, case_id)
        yield f"retry: {RETRY_MILLISECONDS}\n\n" + frame("ready", ready)
        next_check = anyio.current_time() + check_seconds
        while True:
            with anyio.move_on_after(max(0.0, next_check - anyio.current_time())):
                await subscriber.wake.wait()
            if subscriber.closed:
                return
            out: list[str] = []
            for hint in subscriber.take():
                kind = hint.get("kind")
                if kind == Kind.PRESENCE and case_id is not None:
                    out.append(frame("presence", await _present(cache, case_id)))
                elif kind in (Kind.GRAPH, Kind.COMMENTS, Kind.MENTIONS, "resync"):
                    body: dict[str, Any] = {
                        name: hint[name] for name in ("by", "entity") if name in hint
                    }
                    out.append(frame(str(kind), body))
            if anyio.current_time() >= next_check:
                if not await allowed():
                    yield frame("end", {})
                    return
                if case_id is not None:
                    await presence.touch(
                        cache, case_id, stream_id, viewer.user_id, viewer.display_name
                    )
                out.append(": keepalive\n\n")
                next_check = anyio.current_time() + check_seconds
            if out:
                yield "".join(out)
            await anyio.sleep(batch_seconds)
    finally:
        if joined and case_id is not None:
            # Runs on disconnect too, when the task is being cancelled: shield it.
            with anyio.move_on_after(2.0, shield=True):
                await presence.leave(cache, case_id, stream_id)
                await _announce(cache, case_id, viewer.user_id)


async def _announce(cache: Redis, case_id: uuid.UUID, user_id: uuid.UUID) -> None:
    await case_changed(cache, case_id, Kind.PRESENCE, by=user_id)


@router.get(
    "/live",
    response_class=StreamingResponse,
    responses={
        status.HTTP_200_OK: {"content": {"text/event-stream": {}}},
        status.HTTP_401_UNAUTHORIZED: {"description": NOT_AUTHENTICATED},
        status.HTTP_404_NOT_FOUND: {"description": CASE_NOT_FOUND},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": TOO_MANY_STREAMS},
    },
)
async def live(
    request: Request,
    make_session: Sessionmaker,
    cache: Cache,
    hub: Hub,
    case: Annotated[uuid.UUID | None, Query()] = None,
) -> StreamingResponse:
    """Live update hints as server-sent events (any signed-in user; members for a case).

    Events: ``ready`` (with ``presence`` for a case), ``graph``, ``comments``
    (with ``entity``), ``presence``, ``mentions``, ``resync`` (reload
    everything) and ``end`` (access ended; do not reconnect). ``by`` names the
    member whose request caused the change, when there was one.
    """
    viewer = await _sign_in(request, make_session, case)
    channels = {user_channel(viewer.user_id)}
    if case is not None:
        channels.add(case_channel(case))
    if not hub.has_room(viewer.user_id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_STREAMS)

    async def body() -> AsyncIterator[str]:
        # Subscribed only once the body is being sent, so a client that leaves
        # before then leaves nothing behind.
        try:
            async with hub.subscribe(viewer.user_id, frozenset(channels)) as subscriber:
                async for chunk in event_stream(
                    viewer, subscriber, cache, lambda: still_allowed(make_session, viewer)
                ):
                    yield chunk
        except TooManyStreamsError:
            yield frame("end", {"reason": "too_many_streams"})

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store",
            # nginx: pass each event on at once.
            "X-Accel-Buffering": "no",
        },
    )
