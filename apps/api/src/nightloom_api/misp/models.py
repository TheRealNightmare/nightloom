"""ORM models for MISP servers (admins) and pushes of cases to them."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.auth import clock
from nightloom_api.infra.db import Base


def _now() -> datetime:
    return clock.utcnow()


class TestStatus(StrEnum):
    UNTESTED = "untested"
    TESTING = "testing"
    OK = "ok"
    FAILED = "failed"


class MispServer(Base):
    """A MISP instance an admin connected; case owners push cases to it.

    The API key is encrypted with ``NIGHTLOOM_AI_SECRET`` (AES-256-GCM, bound
    to the server's ID); only the worker decrypts it.
    """

    __tablename__ = "misp_servers"
    __table_args__ = (
        CheckConstraint(
            "test_status IN ('untested', 'testing', 'ok', 'failed')", name="test_status"
        ),
        Index("uq_misp_servers_lower_name", text("lower(name)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    key_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    key_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_hint: Mapped[str] = mapped_column(Text)
    # Off only for a MISP with a self-signed certificate on a network the operator trusts.
    verify_tls: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    test_status: Mapped[str] = mapped_column(Text, default=TestStatus.UNTESTED.value)
    test_error: Mapped[str | None] = mapped_column(Text)
    # The MISP version the last good test read.
    version: Mapped[str | None] = mapped_column(Text)
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"MispServer(id={self.id!s})"


class PushStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class MispPush(Base):
    """One push of a case to a MISP server, as a case owner asked. Deleted with the case."""

    __tablename__ = "misp_pushes"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="status"),
        Index("ix_misp_pushes_case_id_created_at", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("misp_servers.id", ondelete="SET NULL")
    )
    # The server's name then (it may be renamed or removed later).
    server_name: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    include_person_data: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(Text, default=PushStatus.QUEUED.value)
    # "added" (a new event) or "updated" (the same event as an earlier push).
    action: Mapped[str | None] = mapped_column(Text)
    event_uuid: Mapped[str | None] = mapped_column(Text)
    # MISP's own ID of the event, for a link to it.
    misp_event_id: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[int | None] = mapped_column(Integer)
    # Why it failed, in a word (http_403, timeout, tls, too_large, ...).
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"MispPush(id={self.id!s}, status={self.status})"
