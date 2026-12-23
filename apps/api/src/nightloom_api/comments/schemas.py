"""Request and response bodies for comments and mentions."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nightloom_api.comments.models import BODY_MAX_LENGTH

MAX_MENTIONS = 20
KEY_MAX_LENGTH = 2048

Body = Annotated[str, StringConstraints(max_length=BODY_MAX_LENGTH * 2)]


class CommentCreate(BaseModel):
    """Body of ``POST /cases/{id}/comments``: a new thread, or a reply when ``thread_id`` is set."""

    model_config = ConfigDict(extra="forbid")

    entity_key: Annotated[str, StringConstraints(min_length=1, max_length=KEY_MAX_LENGTH)]
    body: Body
    # Case members named in the comment; each gets it in their mentions inbox.
    mentions: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_MENTIONS)
    thread_id: uuid.UUID | None = None


class CommentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Body
    mentions: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_MENTIONS)


class MemberOut(BaseModel):
    user_id: uuid.UUID
    display_name: str


class CommentOut(BaseModel):
    id: uuid.UUID
    author_id: uuid.UUID | None
    # None once the author's account is deleted.
    author_name: str | None
    # Empty once deleted.
    body: str
    mentions: list[MemberOut]
    created_at: datetime
    edited_at: datetime | None
    deleted: bool


class ThreadOut(BaseModel):
    id: uuid.UUID
    entity_key: str
    resolved: bool
    resolved_at: datetime | None
    resolved_by_name: str | None
    created_at: datetime
    updated_at: datetime
    comments: list[CommentOut]


class ThreadList(BaseModel):
    """An entity's threads (open first, then resolved), and who can be mentioned."""

    threads: list[ThreadOut]
    members: list[MemberOut]
    can_comment: bool
    # Owners may delete anyone's comment.
    can_moderate: bool


class OpenCounts(BaseModel):
    """Open threads per entity key, for the entities that have any."""

    counts: dict[str, int]


class MentionOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    case_title: str
    entity_key: str
    thread_id: uuid.UUID
    comment_id: uuid.UUID
    author_name: str | None
    # The start of the comment.
    excerpt: str
    created_at: datetime
    read_at: datetime | None


class MentionList(BaseModel):
    items: list[MentionOut]
    unread: int


class MentionsRead(BaseModel):
    """Body of ``POST /mentions/read``: some mentions, or ``all``."""

    model_config = ConfigDict(extra="forbid")

    ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    all: bool = False


class UnreadCount(BaseModel):
    unread: int
