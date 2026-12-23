"""Approvals of third-party Shuttles, and the last registry index read."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.auth import clock
from nightloom_api.infra.db import Base


def _now() -> datetime:
    return clock.utcnow()


class ShuttleApproval(Base):
    """An admin let a third-party Shuttle run, for one installed package version."""

    __tablename__ = "shuttle_approvals"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    package: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ShuttleIndex(Base):
    """The community index as last read (one row, id 1)."""

    __tablename__ = "shuttle_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    # "fetching", "ok" or "failed".
    status: Mapped[str] = mapped_column(String(16))
    # The URL it was fetched from, or "uploaded".
    source: Mapped[str] = mapped_column(String(500))
    entries: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    error: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
