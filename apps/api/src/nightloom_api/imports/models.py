"""A STIX bundle a member uploaded, kept until they choose what to add."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.infra.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class StixImport(Base):
    """What one uploaded bundle holds, as entities and relationships to review.

    Private to the member who uploaded it. The bundle itself is not kept: only
    what was read from it (``entities``, ``relationships``) and what was left
    out (``summary``). ``applied_at`` is set once the member has added their
    choice; an import is added at most once. Deleted with the case or member.
    """

    __tablename__ = "stix_imports"
    __table_args__ = (
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        Index("ix_stix_imports_case_id_user_id", "case_id", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # The uploaded file's name, cleaned.
    name: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    entities: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    relationships: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entities_added: Mapped[int | None] = mapped_column()
    relationships_added: Mapped[int | None] = mapped_column()
