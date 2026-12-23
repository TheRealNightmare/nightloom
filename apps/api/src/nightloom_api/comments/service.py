"""Comment threads on entities, and the mentions inbox.

A thread belongs to one entity in a case (by its canonical key). Editors and
owners start threads, reply, edit their own comments and resolve or reopen
threads; every member can read them. A comment can name case members
(``mentions``): each gets an item in their mentions inbox, which lists only
cases they are still a member of. Deleting a comment keeps a placeholder
without its text; deleting the entity deletes its threads, as it deletes its
history; deleting the case deletes everything.

Comment bodies are never written to the audit log: it records who commented,
replied, edited, deleted or resolved, and how many members were mentioned.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.auth import clock
from nightloom_api.auth.models import User
from nightloom_api.cases.models import Case, CaseMember
from nightloom_api.comments.models import (
    BODY_MAX_LENGTH,
    Comment,
    CommentMention,
    CommentThread,
)
from nightloom_api.comments.schemas import (
    CommentOut,
    MemberOut,
    MentionOut,
    ThreadOut,
)

MAX_THREADS_PER_CASE = 5000
MAX_COMMENTS_PER_THREAD = 500
EXCERPT_LENGTH = 200
MENTIONS_LIMIT = 100


class CommentError(Exception):
    """A comment request that can't be done, with the status and message to answer."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def clean_body(body: str) -> str:
    """The comment's text: trimmed, 1 to 4,000 characters, no control characters but line breaks."""
    cleaned = body.replace("\r\n", "\n").strip()
    if not cleaned:
        raise CommentError(422, "Write something first.")
    if len(cleaned) > BODY_MAX_LENGTH:
        raise CommentError(422, f"Keep a comment under {BODY_MAX_LENGTH:,} characters.")
    if any(ord(c) < 32 and c not in "\n\t" for c in cleaned):
        raise CommentError(422, "A comment can't hold control characters.")
    return cleaned


async def members(db: AsyncSession, case_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """The case's members who can be mentioned (active accounts), by display name."""
    rows = await db.execute(
        select(User.id, User.display_name)
        .join(CaseMember, CaseMember.user_id == User.id)
        .where(CaseMember.case_id == case_id, User.is_active.is_(True))
        .order_by(func.lower(User.display_name))
    )
    return {row[0]: row[1] for row in rows}


def check_mentions(
    ids: Iterable[uuid.UUID], known: dict[uuid.UUID, str], author: uuid.UUID
) -> list[uuid.UUID]:
    """The members to notify: each mentioned once, never the author; 422 for non-members."""
    chosen: list[uuid.UUID] = []
    for user_id in ids:
        if user_id not in known:
            raise CommentError(422, "You can only mention members of this case.")
        if user_id != author and user_id not in chosen:
            chosen.append(user_id)
    return chosen


async def set_mentions(
    db: AsyncSession, comment: Comment, user_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """Make ``user_ids`` the comment's mentions; members still named keep their read state.

    Returns the members whose inbox changed (mentioned now, or no longer).
    """
    existing = {
        row.user_id: row
        for row in (
            await db.execute(select(CommentMention).where(CommentMention.comment_id == comment.id))
        ).scalars()
    }
    for user_id, row in existing.items():
        if user_id not in user_ids:
            await db.delete(row)
    for user_id in user_ids:
        if user_id not in existing:
            db.add(CommentMention(comment_id=comment.id, case_id=comment.case_id, user_id=user_id))
    return set(existing) ^ set(user_ids)


async def thread_count(db: AsyncSession, case_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(CommentThread).where(CommentThread.case_id == case_id)
        )
        or 0
    )


async def comment_count(db: AsyncSession, thread_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(Comment).where(Comment.thread_id == thread_id)
        )
        or 0
    )


async def _names(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return {row[0]: row[1] for row in rows}


async def build_threads(db: AsyncSession, threads: list[CommentThread]) -> list[ThreadOut]:
    """The threads with their comments, authors' names and mentions, oldest comment first."""
    if not threads:
        return []
    ids = [thread.id for thread in threads]
    comments = list(
        (
            await db.execute(
                select(Comment)
                .where(Comment.thread_id.in_(ids))
                .order_by(Comment.created_at, Comment.id)
            )
        ).scalars()
    )
    mentions: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if comments:
        rows = await db.execute(
            select(CommentMention.comment_id, CommentMention.user_id)
            .where(CommentMention.comment_id.in_([comment.id for comment in comments]))
            .order_by(CommentMention.created_at)
        )
        for comment_id, user_id in rows:
            mentions[comment_id].append(user_id)
    people = {comment.author_id for comment in comments if comment.author_id}
    people |= {thread.resolved_by for thread in threads if thread.resolved_by}
    people |= {user for users in mentions.values() for user in users}
    names = await _names(db, people)
    by_thread: dict[uuid.UUID, list[CommentOut]] = defaultdict(list)
    for comment in comments:
        deleted = comment.deleted_at is not None
        by_thread[comment.thread_id].append(
            CommentOut(
                id=comment.id,
                author_id=comment.author_id,
                author_name=names.get(comment.author_id) if comment.author_id else None,
                body="" if deleted else comment.body,
                mentions=[]
                if deleted
                else [
                    MemberOut(user_id=user, display_name=names[user])
                    for user in mentions[comment.id]
                    if user in names
                ],
                created_at=comment.created_at,
                edited_at=comment.edited_at,
                deleted=deleted,
            )
        )
    return [
        ThreadOut(
            id=thread.id,
            entity_key=thread.entity_key,
            resolved=thread.resolved_at is not None,
            resolved_at=thread.resolved_at,
            resolved_by_name=names.get(thread.resolved_by) if thread.resolved_by else None,
            created_at=thread.created_at,
            updated_at=thread.updated_at,
            comments=by_thread[thread.id],
        )
        for thread in threads
    ]


async def entity_threads(
    db: AsyncSession, case_id: uuid.UUID, entity_key: str
) -> list[CommentThread]:
    """An entity's threads: open ones first, then resolved, the most recently active first."""
    return list(
        (
            await db.execute(
                select(CommentThread)
                .where(CommentThread.case_id == case_id, CommentThread.entity_key == entity_key)
                .order_by(
                    CommentThread.resolved_at.is_not(None),
                    CommentThread.updated_at.desc(),
                    CommentThread.id,
                )
            )
        ).scalars()
    )


async def open_counts(db: AsyncSession, case_id: uuid.UUID) -> dict[str, int]:
    rows = await db.execute(
        select(CommentThread.entity_key, func.count())
        .where(CommentThread.case_id == case_id, CommentThread.resolved_at.is_(None))
        .group_by(CommentThread.entity_key)
    )
    return {key: int(count) for key, count in rows}


async def forget_entity(db: AsyncSession, case_id: uuid.UUID, entity_key: str) -> None:
    """Delete an entity's threads (with their comments and mentions), as the entity goes."""
    await db.execute(
        delete(CommentThread).where(
            CommentThread.case_id == case_id, CommentThread.entity_key == entity_key
        )
    )


def _visible_mentions(
    user_id: uuid.UUID,
) -> Select[CommentMention, Comment, CommentThread, str]:
    """Mentions of ``user_id`` in cases they are still a member of, on comments not deleted."""
    return (
        select(CommentMention, Comment, CommentThread, Case.title)
        .join(Comment, Comment.id == CommentMention.comment_id)
        .join(CommentThread, CommentThread.id == Comment.thread_id)
        .join(Case, Case.id == CommentMention.case_id)
        .join(
            CaseMember,
            (CaseMember.case_id == CommentMention.case_id) & (CaseMember.user_id == user_id),
        )
        .where(CommentMention.user_id == user_id, Comment.deleted_at.is_(None))
    )


async def unread_count(db: AsyncSession, user_id: uuid.UUID) -> int:
    statement = _visible_mentions(user_id).where(CommentMention.read_at.is_(None))
    return int(await db.scalar(select(func.count()).select_from(statement.subquery())) or 0)


async def list_mentions(
    db: AsyncSession, user_id: uuid.UUID, *, unread_only: bool
) -> list[MentionOut]:
    statement = _visible_mentions(user_id)
    if unread_only:
        statement = statement.where(CommentMention.read_at.is_(None))
    rows = (
        await db.execute(
            statement.order_by(CommentMention.created_at.desc(), CommentMention.id).limit(
                MENTIONS_LIMIT
            )
        )
    ).all()
    names = await _names(db, {comment.author_id for _, comment, _, _ in rows if comment.author_id})
    return [
        MentionOut(
            id=mention.id,
            case_id=mention.case_id,
            case_title=title,
            entity_key=thread.entity_key,
            thread_id=thread.id,
            comment_id=comment.id,
            author_name=names.get(comment.author_id) if comment.author_id else None,
            excerpt=_excerpt(comment.body),
            created_at=mention.created_at,
            read_at=mention.read_at,
        )
        for mention, comment, thread, title in rows
    ]


def _excerpt(body: str) -> str:
    flat = " ".join(body.split())
    return flat if len(flat) <= EXCERPT_LENGTH else flat[: EXCERPT_LENGTH - 1].rstrip() + "…"


async def mark_read(
    db: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID], *, every: bool
) -> None:
    statement = update(CommentMention).where(
        CommentMention.user_id == user_id, CommentMention.read_at.is_(None)
    )
    if not every:
        if not ids:
            return
        statement = statement.where(CommentMention.id.in_(ids))
    await db.execute(statement.values(read_at=clock.utcnow()))


__all__ = [
    "MAX_COMMENTS_PER_THREAD",
    "MAX_THREADS_PER_CASE",
    "CommentError",
    "build_threads",
    "check_mentions",
    "clean_body",
    "comment_count",
    "entity_threads",
    "forget_entity",
    "list_mentions",
    "mark_read",
    "members",
    "open_counts",
    "set_mentions",
    "thread_count",
    "unread_count",
]
