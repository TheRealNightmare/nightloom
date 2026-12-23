"""Comments on entities (``/cases/{id}/comments``) and the mentions inbox (``/mentions``).

Every member reads an entity's threads; editors and owners start threads,
reply, edit their own comments and resolve or reopen threads, while the case
is open. Authors delete their comments, owners any comment. Mentioned
members get the comment in their inbox. See :mod:`nightloom_api.comments.service`.
"""

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.auth import clock
from nightloom_api.auth.deps import CurrentUser
from nightloom_api.cases.access import Capability, CaseAccess, can, case_access
from nightloom_api.comments import service
from nightloom_api.comments.models import Comment, CommentThread
from nightloom_api.comments.schemas import (
    CommentCreate,
    CommentUpdate,
    MemberOut,
    MentionList,
    MentionsRead,
    OpenCounts,
    ThreadList,
    ThreadOut,
    UnreadCount,
)
from nightloom_api.infra.cache import get_cache
from nightloom_api.infra.db import get_session
from nightloom_api.live import events as live
from nightloom_api.routers.graph import canonical_key, ensure_open

router = APIRouter(prefix="/cases/{case_id}", tags=["comments"])
mentions_router = APIRouter(prefix="/mentions", tags=["comments"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Cache = Annotated[Redis, Depends(get_cache)]
Readable = Annotated[CaseAccess, Depends(case_access(Capability.READ))]
Editable = Annotated[CaseAccess, Depends(case_access(Capability.EDIT, lock=True))]

THREAD_NOT_FOUND = "Comment thread not found."
COMMENT_NOT_FOUND = "Comment not found."


def _raise(error: service.CommentError) -> NoReturn:
    raise HTTPException(error.status_code, str(error)) from error


async def _record(
    db: AsyncSession,
    access: CaseAccess,
    action: AuditAction,
    target_type: TargetType,
    target_id: uuid.UUID,
    details: dict[str, object],
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=AuditOutcome.SUCCESS,
        actor=access.actor,
        target_type=target_type,
        target_id=target_id,
        case_id=access.case.id,
        details=details,
    )


async def _changed(
    cache: Redis, access: CaseAccess, thread: CommentThread, inboxes: set[uuid.UUID]
) -> None:
    """Tell the case's open streams, and the members whose inbox changed."""
    await live.case_changed(
        cache, access.case.id, live.Kind.COMMENTS, by=access.user.id, entity=thread.entity_key
    )
    await live.users_changed(cache, inboxes, live.Kind.MENTIONS)


async def _thread_out(db: AsyncSession, thread: CommentThread) -> ThreadOut:
    (built,) = await service.build_threads(db, [thread])
    return built


async def _thread(db: AsyncSession, access: CaseAccess, thread_id: uuid.UUID) -> CommentThread:
    thread = await db.get(CommentThread, thread_id, with_for_update=True)
    if thread is None or thread.case_id != access.case.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, THREAD_NOT_FOUND)
    return thread


async def _comment(
    db: AsyncSession, access: CaseAccess, comment_id: uuid.UUID
) -> tuple[Comment, CommentThread]:
    comment = await db.get(Comment, comment_id, with_for_update=True)
    if comment is None or comment.case_id != access.case.id or comment.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, COMMENT_NOT_FOUND)
    thread = await db.get(CommentThread, comment.thread_id, with_for_update=True)
    assert thread is not None  # noqa: S101 - the foreign key holds it
    return comment, thread


@router.get("/comments", response_model=ThreadList)
async def list_threads(
    access: Readable,
    db: DbSession,
    entity_key: Annotated[str, Query(min_length=1, max_length=2048)],
) -> ThreadList:
    """An entity's comment threads, and the members who can be mentioned (every member)."""
    canonical_key(entity_key, "entity_key")
    threads = await service.entity_threads(db, access.case.id, entity_key)
    known = await service.members(db, access.case.id)
    return ThreadList(
        threads=await service.build_threads(db, threads),
        members=[MemberOut(user_id=user, display_name=name) for user, name in known.items()],
        can_comment=can(access.role, Capability.EDIT),
        can_moderate=can(access.role, Capability.MANAGE),
    )


@router.get("/comments/open", response_model=OpenCounts)
async def open_threads(access: Readable, db: DbSession) -> OpenCounts:
    """How many open threads each entity has, for the entities that have any (every member)."""
    return OpenCounts(counts=await service.open_counts(db, access.case.id))


@router.post("/comments", response_model=ThreadOut, status_code=status.HTTP_201_CREATED)
async def create_comment(
    body: CommentCreate, access: Editable, db: DbSession, cache: Cache
) -> ThreadOut:
    """Start a thread on an entity, or reply in one with ``thread_id`` (editors and owners).

    Replying in a resolved thread reopens it. Mentioned members must belong
    to the case; each gets the comment in their mentions inbox.
    """
    await ensure_open(db, access)
    try:
        text = service.clean_body(body.body)
        known = await service.members(db, access.case.id)
        mentioned = service.check_mentions(body.mentions, known, access.user.id)
    except service.CommentError as error:
        _raise(error)
    now = clock.utcnow()
    if body.thread_id is None:
        canonical_key(body.entity_key, "entity_key")
        if await service.thread_count(db, access.case.id) >= service.MAX_THREADS_PER_CASE:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"This case has {service.MAX_THREADS_PER_CASE:,} comment threads, the most it can.",
            )
        thread = CommentThread(
            case_id=access.case.id,
            entity_key=body.entity_key,
            created_by=access.user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(thread)
        await db.flush()
    else:
        thread = await _thread(db, access, body.thread_id)
        if await service.comment_count(db, thread.id) >= service.MAX_COMMENTS_PER_THREAD:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This thread is as long as it can be. Start a new one.",
            )
        thread.updated_at = now
        thread.resolved_at = None
        thread.resolved_by = None
    comment = Comment(
        thread_id=thread.id,
        case_id=access.case.id,
        author_id=access.user.id,
        body=text,
        created_at=now,
    )
    db.add(comment)
    await db.flush()
    inboxes = await service.set_mentions(db, comment, mentioned)
    await _record(
        db,
        access,
        AuditAction.COMMENT_CREATE,
        TargetType.COMMENT,
        comment.id,
        {"thread": str(thread.id), "reply": body.thread_id is not None, "mentions": len(mentioned)},
    )
    await db.commit()
    await _changed(cache, access, thread, inboxes)
    return await _thread_out(db, thread)


@router.patch("/comments/{comment_id}", response_model=ThreadOut)
async def update_comment(
    comment_id: uuid.UUID, body: CommentUpdate, access: Editable, db: DbSession, cache: Cache
) -> ThreadOut:
    """Edit your own comment (its text and mentions)."""
    await ensure_open(db, access)
    comment, thread = await _comment(db, access, comment_id)
    if comment.author_id != access.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only edit your own comments.")
    try:
        text = service.clean_body(body.body)
        known = await service.members(db, access.case.id)
        mentioned = service.check_mentions(body.mentions, known, access.user.id)
    except service.CommentError as error:
        _raise(error)
    comment.body = text
    comment.edited_at = clock.utcnow()
    inboxes = await service.set_mentions(db, comment, mentioned)
    await _record(
        db,
        access,
        AuditAction.COMMENT_UPDATE,
        TargetType.COMMENT,
        comment.id,
        {"thread": str(thread.id), "mentions": len(mentioned)},
    )
    await db.commit()
    await _changed(cache, access, thread, inboxes)
    return await _thread_out(db, thread)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID, access: Editable, db: DbSession, cache: Cache
) -> Response:
    """Delete a comment: your own, or any as an owner. A placeholder stays in the thread."""
    await ensure_open(db, access)
    comment, thread = await _comment(db, access, comment_id)
    own = comment.author_id == access.user.id
    if not own and not can(access.role, Capability.MANAGE):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only the author or a case owner can delete a comment."
        )
    comment.body = ""
    comment.deleted_at = clock.utcnow()
    inboxes = await service.set_mentions(db, comment, [])
    await _record(
        db,
        access,
        AuditAction.COMMENT_DELETE,
        TargetType.COMMENT,
        comment.id,
        {"thread": str(thread.id), "own": own},
    )
    await db.commit()
    await _changed(cache, access, thread, inboxes)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _set_resolved(
    thread_id: uuid.UUID, access: CaseAccess, db: AsyncSession, cache: Redis, *, resolved: bool
) -> ThreadOut:
    await ensure_open(db, access)
    thread = await _thread(db, access, thread_id)
    if (thread.resolved_at is not None) != resolved:
        thread.resolved_at = clock.utcnow() if resolved else None
        thread.resolved_by = access.user.id if resolved else None
        thread.updated_at = clock.utcnow()
        await _record(
            db,
            access,
            AuditAction.COMMENT_THREAD_RESOLVE if resolved else AuditAction.COMMENT_THREAD_REOPEN,
            TargetType.COMMENT_THREAD,
            thread.id,
            {},
        )
    await db.commit()
    await _changed(cache, access, thread, set())
    return await _thread_out(db, thread)


@router.post("/comment-threads/{thread_id}/resolve", response_model=ThreadOut)
async def resolve_thread(
    thread_id: uuid.UUID, access: Editable, db: DbSession, cache: Cache
) -> ThreadOut:
    """Mark a thread resolved (editors and owners)."""
    return await _set_resolved(thread_id, access, db, cache, resolved=True)


@router.post("/comment-threads/{thread_id}/reopen", response_model=ThreadOut)
async def reopen_thread(
    thread_id: uuid.UUID, access: Editable, db: DbSession, cache: Cache
) -> ThreadOut:
    """Reopen a resolved thread (editors and owners)."""
    return await _set_resolved(thread_id, access, db, cache, resolved=False)


# --- the mentions inbox ------------------------------------------------------------------------


@mentions_router.get("", response_model=MentionList)
async def list_mentions(
    user: CurrentUser, db: DbSession, unread: Annotated[bool, Query()] = False
) -> MentionList:
    """Your 100 newest mentions, in cases you are still a member of."""
    return MentionList(
        items=await service.list_mentions(db, user.id, unread_only=unread),
        unread=await service.unread_count(db, user.id),
    )


@mentions_router.get("/count", response_model=UnreadCount)
async def count_mentions(user: CurrentUser, db: DbSession) -> UnreadCount:
    """How many of your mentions are unread."""
    return UnreadCount(unread=await service.unread_count(db, user.id))


@mentions_router.post("/read", response_model=UnreadCount)
async def read_mentions(
    body: MentionsRead, user: CurrentUser, db: DbSession, cache: Cache
) -> UnreadCount:
    """Mark some of your mentions (``ids``), or ``all``, as read."""
    user_id = user.id
    await service.mark_read(db, user_id, body.ids, every=body.all)
    await db.commit()
    # Your other tabs update their count.
    await live.users_changed(cache, {user_id}, live.Kind.MENTIONS)
    return UnreadCount(unread=await service.unread_count(db, user.id))
