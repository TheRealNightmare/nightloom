"""ORM model for users' AI providers."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, LargeBinary, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.auth import clock
from nightloom_api.infra.db import Base


def _now() -> datetime:
    return clock.utcnow()


class AiProvider(Base):
    """One user's model provider: where to send requests, their key (encrypted) and model.

    The key is AES-256-GCM ciphertext (``key_nonce`` + ``key_ciphertext``)
    bound to the user and the provider's ID (:mod:`nightloom_api.ai.crypto`);
    ``key_hint`` is what is shown instead (``sk-…a91f``). A local model server
    may have no key. Deleted with the user.
    """

    __tablename__ = "ai_providers"
    __table_args__ = (
        CheckConstraint("api IN ('openai', 'anthropic')", name="api"),
        CheckConstraint(
            "test_status IN ('untested', 'testing', 'ok', 'failed')", name="test_status"
        ),
        CheckConstraint("(key_ciphertext IS NULL) = (key_nonce IS NULL)", name="key_parts"),
        Index("ix_ai_providers_user_id_created_at", "user_id", "created_at"),
        Index(
            "uq_ai_providers_one_default",
            "user_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # A preset's slug (openai, anthropic, …) or "local".
    preset: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    # Which wire protocol: OpenAI-compatible chat completions, or Anthropic messages.
    api: Mapped[str] = mapped_column(Text)
    base_url: Mapped[str] = mapped_column(Text)
    # Whether base_url is one of the operator's local model servers (NIGHTLOOM_AI_LOCAL_URLS).
    local: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    key_nonce: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_hint: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    test_status: Mapped[str] = mapped_column(Text, default="untested", server_default="untested")
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the last test failed, in words safe to show (never the key).
    test_message: Mapped[str | None] = mapped_column(Text)
    # The models the provider listed at the last successful test.
    models: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"AiProvider(id={self.id!s}, preset={self.preset})"


class AiSummary(Base):
    """An AI-written summary of a case, made with the requesting member's provider.

    Every member of the case sees it. Only what the case holds about
    infrastructure and organizations is sent: person-related entities and
    relationships never are (``person_skipped`` counts them). ``preset`` and
    ``model`` say which provider wrote it; the provider itself may be gone
    since. Deleted with the case; a case keeps its newest few.
    """

    __tablename__ = "ai_summaries"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="status"),
        Index("ix_ai_summaries_case_id_created_at", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # The requester's provider; null once they remove it.
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_providers.id", ondelete="SET NULL")
    )
    preset: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    local: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, default="queued", server_default="queued")
    # The summary as the model wrote it (headings and bullets in a tiny Markdown subset).
    body: Mapped[str | None] = mapped_column(Text)
    # Why it failed, in words safe to show (never the key).
    error: Mapped[str | None] = mapped_column(Text)
    entities_sent: Mapped[int] = mapped_column(default=0, server_default="0")
    relationships_sent: Mapped[int] = mapped_column(default=0, server_default="0")
    person_skipped: Mapped[int] = mapped_column(default=0, server_default="0")
    # Whether the case had more than fit in one request.
    truncated: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    input_tokens: Mapped[int | None] = mapped_column()
    output_tokens: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"AiSummary(id={self.id!s}, status={self.status})"


class AiUsage(Base):
    """One request a user's provider answered: tokens per feature, case and model.

    Private to the user, like their providers. Kept when the case is deleted
    (``case_id`` becomes null); deleted with the user.
    """

    __tablename__ = "ai_usage"
    __table_args__ = (Index("ix_ai_usage_user_id_created_at", "user_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cases.id", ondelete="SET NULL"))
    # Which AI feature: "case_summary" for now.
    feature: Mapped[str] = mapped_column(Text)
    preset: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    local: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    input_tokens: Mapped[int | None] = mapped_column()
    output_tokens: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )


class AgentConversation(Base):
    """One member's conversation with the AI agent about a case. Private to that member.

    Deleted with the case or the member's account.
    """

    __tablename__ = "agent_conversations"
    __table_args__ = (
        Index("ix_agent_conversations_case_id_user_id", "case_id", "user_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # The first question, shortened.
    title: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )


class AgentMessage(Base):
    """A question (``user``) or the agent's answer (``assistant``) in a conversation.

    An answer is written by the worker (``queued`` → ``running`` → ``done`` or
    ``failed``) and may hold ``proposals``: lookups the agent suggests, each
    run only when the member approves it (``status`` proposed, started or
    dismissed).
    """

    __tablename__ = "agent_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="status"),
        Index("ix_agent_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_conversations.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="done", server_default="done")
    content: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    proposals: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    # The provider that answers (assistant messages); null once it is removed.
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_providers.id", ondelete="SET NULL")
    )
    preset: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    local: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    entities_sent: Mapped[int] = mapped_column(default=0, server_default="0")
    person_skipped: Mapped[int] = mapped_column(default=0, server_default="0")
    truncated: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    input_tokens: Mapped[int | None] = mapped_column()
    output_tokens: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AiExtraction(Base):
    """Entities found in text a member pasted, waiting for them to choose which to add.

    Private to that member. Rules find addresses and domains at once; with
    ``use_ai`` the member's provider adds organizations (and people and
    places, where the case allows them) in the worker. ``source_text`` is kept
    only until the worker has read it. Deleted with the case or the member.
    """

    __tablename__ = "ai_extractions"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="status"),
        Index("ix_ai_extractions_case_id_user_id", "case_id", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    use_ai: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_providers.id", ondelete="SET NULL")
    )
    preset: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    local: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, default="done", server_default="done")
    # The text the model is to read; cleared once it has.
    source_text: Mapped[str | None] = mapped_column(Text)
    findings: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    person_skipped: Mapped[int] = mapped_column(default=0, server_default="0")
    # The text was longer than the model is sent.
    truncated: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column()
    output_tokens: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
