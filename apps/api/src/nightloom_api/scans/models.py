"""ORM models for scan profiles, patterns, scan runs and scheduled runs."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nightloom_api.auth import clock
from nightloom_api.infra.db import Base


def _now() -> datetime:
    return clock.utcnow()


class ScanProfile(Base):
    """A profile an admin defined (the built-in ones live in code, see .profiles)."""

    __tablename__ = "scan_profiles"
    __table_args__ = (Index("uq_scan_profiles_lower_name", text("lower(name)"), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # Shuttle names, in the order they run.
    shuttles: Mapped[list[str]] = mapped_column(JSONB)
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
        return f"ScanProfile(id={self.id!s})"


class PatternRow(Base):
    """A pattern a user saved (the built-in ones live in code, see .patterns).

    ``steps`` is ``[{"shuttles": [...], "on": "start" | "previous" | "found",
    "types": [...]}, ...]``. Deleted with its owner.
    """

    __tablename__ = "patterns"
    __table_args__ = (
        Index("uq_patterns_owner_id_lower_name", "owner_id", text("lower(name)"), unique=True),
        Index("ix_patterns_shared", "shared", postgresql_where=text("shared")),
        CheckConstraint("jsonb_array_length(steps) BETWEEN 1 AND 5", name="step_count"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    shared: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"PatternRow(id={self.id!s})"


class RunStatus(StrEnum):
    # Releasing jobs, or waiting for released ones to finish.
    RUNNING = "running"
    # Every job was released and has finished.
    FINISHED = "finished"
    CANCELLED = "cancelled"
    # Ended early: the case closed, or the requester may no longer run Shuttles.
    STOPPED = "stopped"


class ScanRun(Base):
    """One profile run on one or more entities of a case. Deleted with the case.

    ``plan`` lists every job of the run in order; the first ``released`` of
    them exist as jobs (``jobs.run_id``). The rest are released as the
    requester's earlier jobs finish, so a run never exceeds the per-user
    limit of queued and running jobs.
    """

    __tablename__ = "scan_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'finished', 'cancelled', 'stopped')", name="status"),
        CheckConstraint(
            "(status = 'running') = (finished_at IS NULL)", name="finished_at_matches_status"
        ),
        CheckConstraint("released >= 0 AND skipped >= 0 AND entities >= 1", name="counts"),
        Index("ix_scan_runs_case_id_created_at_id", "case_id", "created_at", "id"),
        Index(
            "ix_scan_runs_requested_by_running",
            "requested_by",
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    # A built-in profile's slug or a custom profile's UUID, and its name then.
    profile_id: Mapped[str] = mapped_column(Text)
    profile_name: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(Text, default=RunStatus.RUNNING.value)
    # [{"shuttle": name, "entity_key": key}, ...]
    plan: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    released: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Pairs left out when the run was planned (type not accepted, person gate,
    # not installed) or released (no longer installed).
    skipped: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    entities: Mapped[int] = mapped_column(Integer)
    use_cache: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    stop_reason: Mapped[str | None] = mapped_column(Text)
    # The profile's Shuttles when the run started (later hops of a pivot use them).
    profile_shuttles: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # A pivot continues from the infrastructure entities its jobs find, up to
    # max_depth hops, max_jobs planned jobs and max_entities new entities.
    pivot: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    max_depth: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    max_jobs: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    max_entities: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Entity keys already planned (seeds included), and how many new ones a pivot found.
    seen: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    discovered: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Which limit a pivot or a pattern reached, if any: "jobs" or "entities".
    capped: Mapped[str | None] = mapped_column(Text)
    # A pattern run: the pattern's steps when it started (see .patterns.Step),
    # and the step whose jobs are planned last (0-based). Empty for a profile run.
    pattern_steps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    step: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # The schedule that started it, if any (for webhooks: scheduled_run.changed).
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scan_schedules.id", ondelete="SET NULL", use_alter=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def total(self) -> int:
        return len(self.plan)

    @property
    def is_pattern(self) -> bool:
        return bool(self.pattern_steps)

    def __repr__(self) -> str:
        return f"ScanRun(id={self.id!s}, status={self.status})"


class ScheduleEvery(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"


class ScanSchedule(Base):
    """A profile run an owner set to repeat on some entities of a case.

    The worker's sweep starts a run when ``next_run_at`` passes, as a run
    requested by ``created_by``: their job and run limits apply, and they must
    still own the case (else ``last_problem``). Runs skip the result cache,
    so each one sees the sources as they are. Deleted with the case.
    """

    __tablename__ = "scan_schedules"
    __table_args__ = (
        CheckConstraint("every IN ('daily', 'weekly')", name="every"),
        CheckConstraint("jsonb_array_length(entity_keys) BETWEEN 1 AND 25", name="entity_count"),
        Index("ix_scan_schedules_case_id_created_at", "case_id", "created_at"),
        Index("ix_scan_schedules_due", "next_run_at", postgresql_where=text("enabled")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    # A built-in profile's slug or a custom profile's UUID, and its name then.
    profile_id: Mapped[str] = mapped_column(Text)
    profile_name: Mapped[str] = mapped_column(Text)
    entity_keys: Mapped[list[str]] = mapped_column(JSONB)
    every: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The latest run it started, and when it tried last (started or not).
    last_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scan_runs.id", ondelete="SET NULL")
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the last attempt started no run (see schedules.PROBLEMS); None when it did.
    last_problem: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:
        return f"ScanSchedule(id={self.id!s}, every={self.every})"
