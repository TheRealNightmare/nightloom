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
