"""Scheduled monitoring: profile runs that repeat daily or weekly.

An owner of an open case picks a scan profile, 1 to 25 of the case's entities
and how often. The worker's sweep (every minute, in the reaper's thread,
under the monitoring lock) starts a run when one is due, as a run requested
by that owner: their limits apply (two runs in progress, the per-user job
limit), they must still own the case and be able to run Shuttles, and the
case must be open; otherwise nothing runs and ``last_problem`` says why.
Runs skip the result cache, so each one sees the sources as they are now;
what they add or change shows in the change log, counted per run.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.audit.service import Actor
from nightloom_api.auth.models import User
from nightloom_api.cases.access import Capability, can, effective_role
from nightloom_api.cases.models import CaseMember
from nightloom_api.changes.models import ChangeKind, GraphChange
from nightloom_api.jobs import service as jobs
from nightloom_api.jobs.models import Job
from nightloom_api.jobs.queue import JobQueue
from nightloom_api.scans import profiles
from nightloom_api.scans import service as runs
from nightloom_api.scans.models import ScanRun, ScanSchedule, ScheduleEvery
from nightloom_core.entities import EntityType
from nightloom_core.normalize import NormalizationError, parse_key
from nightloom_sdk.registry import ShuttleRegistry

logger = logging.getLogger(__name__)

MAX_PER_CASE = 10
INTERVALS: dict[ScheduleEvery, timedelta] = {
    ScheduleEvery.DAILY: timedelta(days=1),
    ScheduleEvery.WEEKLY: timedelta(days=7),
}
# After a run the owner's limits refused, try again this much later.
RETRY_SOON = timedelta(hours=1)
SWEEP_LIMIT = 50
SYSTEM_ACTOR = Actor.system("scan-schedule")

# Why a due schedule started no run.
PROBLEMS = frozenset(
    {
        "case_closed",
        "owner_cannot_run",
        "profile_missing",
        "nothing_to_run",
        "too_many_jobs",
        "run_limit",
    }
)


class ScheduleError(Exception):
    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


def interval(schedule: ScanSchedule) -> timedelta:
    return INTERVALS[ScheduleEvery(schedule.every)]


async def list_schedules(db: AsyncSession, case_id: uuid.UUID) -> list[ScanSchedule]:
    rows = await db.execute(
        select(ScanSchedule)
        .where(ScanSchedule.case_id == case_id)
        .order_by(ScanSchedule.created_at, ScanSchedule.id)
    )
    return list(rows.scalars())


async def get_schedule(
    db: AsyncSession, case_id: uuid.UUID, schedule_id: uuid.UUID, *, lock: bool = False
) -> ScanSchedule | None:
    query = select(ScanSchedule).where(
        ScanSchedule.id == schedule_id, ScanSchedule.case_id == case_id
    )
    if lock:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


def _details(schedule: ScanSchedule) -> dict[str, object]:
    return {
        "profile": schedule.profile_id,
        "profile_name": schedule.profile_name,
        "every": schedule.every,
        "entities": len(schedule.entity_keys),
    }


async def create_schedule(
    db: AsyncSession,
    *,
    case_id: uuid.UUID,
    profile: profiles.Profile,
    entity_keys: Sequence[str],
    every: ScheduleEvery,
    user_id: uuid.UUID,
    actor: Actor,
    now: datetime,
) -> ScanSchedule:
    """Add a schedule (its first run starts at the next sweep) and audit it; no commit."""
    count = await db.scalar(
        select(func.count()).select_from(ScanSchedule).where(ScanSchedule.case_id == case_id)
    )
    if int(count or 0) >= MAX_PER_CASE:
        raise ScheduleError(
            f"A case may have at most {MAX_PER_CASE} scheduled runs.", status_code=409
        )
    schedule = ScanSchedule(
        case_id=case_id,
        profile_id=profile.id,
        profile_name=profile.name,
        entity_keys=list(dict.fromkeys(entity_keys)),
        every=every.value,
        enabled=True,
        created_by=user_id,
        next_run_at=now,
    )
    db.add(schedule)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.SCAN_SCHEDULE_CREATE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor,
        target_type=TargetType.SCAN_SCHEDULE,
        target_id=schedule.id,
        case_id=case_id,
        details=_details(schedule),
    )
    return schedule


async def set_enabled(
    db: AsyncSession, schedule: ScanSchedule, *, enabled: bool, actor: Actor, now: datetime
) -> None:
    """Pause or resume (resumed: due at once if its time passed meanwhile); no commit."""
    if schedule.enabled == enabled:
        return
    schedule.enabled = enabled
    if enabled:
        schedule.next_run_at = max(schedule.next_run_at, now)
        schedule.last_problem = None
    await audit.record(
        db,
        action=AuditAction.SCAN_SCHEDULE_UPDATE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor,
        target_type=TargetType.SCAN_SCHEDULE,
        target_id=schedule.id,
        case_id=schedule.case_id,
        details={**_details(schedule), "enabled": enabled},
    )


async def delete_schedule(db: AsyncSession, schedule: ScanSchedule, *, actor: Actor) -> None:
    """Delete it (the runs it started stay); no commit."""
    await audit.record(
        db,
        action=AuditAction.SCAN_SCHEDULE_DELETE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor,
        target_type=TargetType.SCAN_SCHEDULE,
        target_id=schedule.id,
        case_id=schedule.case_id,
        details=_details(schedule),
    )
    await db.delete(schedule)


# --- what the last run did -------------------------------------------------------------------


@dataclass(frozen=True)
class LastRun:
    run: ScanRun
    # What its jobs added or changed, by kind (from the change log).
    changes: dict[ChangeKind, int]


async def last_runs(
    db: AsyncSession, schedules: Sequence[ScanSchedule]
) -> dict[uuid.UUID, LastRun]:
    """Each schedule's latest run and the changes its jobs recorded."""
    run_ids = [row.last_run_id for row in schedules if row.last_run_id is not None]
    if not run_ids:
        return {}
    found = {
        run.id: run
        for run in (await db.execute(select(ScanRun).where(ScanRun.id.in_(run_ids)))).scalars()
    }
    counts: dict[uuid.UUID, dict[ChangeKind, int]] = {
        run_id: dict.fromkeys(ChangeKind, 0) for run_id in found
    }
    rows = await db.execute(
        select(Job.run_id, GraphChange.kind, func.count())
        .join(Job, Job.id == GraphChange.job_id)
        .where(Job.run_id.in_(list(found)))
        .group_by(Job.run_id, GraphChange.kind)
    )
    for run_id, kind, count in rows.all():
        if run_id is not None:
            counts[run_id][ChangeKind(kind)] = count
    return {
        row.id: LastRun(run=found[row.last_run_id], changes=counts[row.last_run_id])
        for row in schedules
        if row.last_run_id is not None and row.last_run_id in found
    }


# --- the sweep (worker) --------------------------------------------------------------------


async def owner_may_run(db: AsyncSession, case_id: uuid.UUID, user_id: uuid.UUID | None) -> bool:
    """Whether the user still owns the case, is active, and may run Shuttles in it."""
    if user_id is None:
        return False
    row = (
        await db.execute(
            select(User.role, CaseMember.role)
            .join(CaseMember, CaseMember.user_id == User.id)
            .where(CaseMember.case_id == case_id, User.id == user_id, User.is_active)
        )
    ).first()
    if row is None:
        return False
    role = effective_role(row[0], row[1])
    return can(role, Capability.MANAGE) and can(role, Capability.RUN_SHUTTLES)


def _entities(keys: Sequence[str]) -> list[tuple[str, EntityType]]:
    entities: list[tuple[str, EntityType]] = []
    for key in keys:
        try:
            entity_type, _value = parse_key(key)
        except NormalizationError:
            continue
        entities.append((key, entity_type))
    return entities


async def _start_one(
    db: AsyncSession,
    schedule_id: uuid.UUID,
    now: datetime,
    *,
    registry: ShuttleRegistry,
) -> uuid.UUID | None:
    """Start the run of one due schedule (commits). Returns the requester to release for."""
    schedule = (
        await db.execute(
            select(ScanSchedule)
            .where(
                ScanSchedule.id == schedule_id,
                ScanSchedule.enabled,
                ScanSchedule.next_run_at <= now,
            )
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if schedule is None:
        await db.rollback()
        return None
    # Whatever happens, the next attempt is one interval away unless said otherwise.
    schedule.next_run_at = now + interval(schedule)
    schedule.last_attempt_at = now
    case = await jobs.lock_case_for_job(db, schedule.case_id)
    if case is None:
        await db.rollback()
        return None
    problem: str | None = None
    user = await db.get(User, schedule.created_by) if schedule.created_by is not None else None
    profile = await profiles.get_profile(db, schedule.profile_id)
    if not jobs.case_is_open(case):
        problem = "case_closed"
    elif user is None or not await owner_may_run(db, case.id, user.id):
        problem = "owner_cannot_run"
    elif profile is None:
        problem = "profile_missing"
    if problem is not None or user is None or profile is None:
        schedule.last_problem = problem
        await db.commit()
        return None
    plan = runs.plan_run(
        profile,
        _entities(schedule.entity_keys),
        registry,
        allow_person_entities=case.allow_person_entities,
        allow_site_visits=case.allow_site_visits,
    )
    # A rollback expires loaded rows: keep what is needed after one.
    user_id, schedule_key = user.id, schedule.id
    try:
        run = await runs.create_run(
            db,
            case=case,
            profile=profile,
            plan=plan,
            entities=len(schedule.entity_keys),
            user=user,
            actor=SYSTEM_ACTOR,
            use_cache=False,
            schedule_id=schedule.id,
        )
    except runs.RunError as error:
        await db.rollback()
        again = (
            await db.execute(
                select(ScanSchedule).where(ScanSchedule.id == schedule_key).with_for_update()
            )
        ).scalar_one_or_none()
        if again is not None:
            limited = isinstance(error, runs.TooManyRunsError)
            again.last_problem = (
                "run_limit"
                if limited
                else "too_many_jobs"
                if error.reason == "too_many_jobs"
                else "nothing_to_run"
            )
            again.last_attempt_at = now
            again.next_run_at = now + (RETRY_SOON if limited else interval(again))
            await db.commit()
        return None
    # create_run committed the run together with the schedule's new times.
    schedule.last_run_id = run.id
    schedule.last_problem = None
    await db.commit()
    return user_id


async def start_due(
    db: AsyncSession,
    now: datetime,
    *,
    registry: ShuttleRegistry,
    sweep_limit: int = SWEEP_LIMIT,
) -> tuple[int, list[uuid.UUID]]:
    """Start the runs that are due. Returns how many, and the requesters whose jobs to release."""
    due = list(
        (
            await db.execute(
                select(ScanSchedule.id)
                .where(ScanSchedule.enabled, ScanSchedule.next_run_at <= now)
                .order_by(ScanSchedule.next_run_at)
                .limit(sweep_limit)
            )
        ).scalars()
    )
    await db.rollback()
    started = 0
    users: list[uuid.UUID] = []
    for schedule_id in due:
        user_id = await _start_one(db, schedule_id, now, registry=registry)
        if user_id is None:
            continue
        started += 1
        if user_id not in users:
            users.append(user_id)
    return started, users


async def sweep(
    sessionmaker: async_sessionmaker[AsyncSession],
    queue: JobQueue,
    now: datetime,
    *,
    registry: ShuttleRegistry,
    limit: int,
) -> int:
    """Start the due runs and queue their first jobs. Returns how many runs started."""
    async with sessionmaker() as db:
        started, users = await start_due(db, now, registry=registry)
    for user_id in users:
        try:
            await runs.release_and_enqueue(
                sessionmaker, queue, user_id=user_id, limit=limit, registry=registry
            )
        except Exception as error:
            # The run stays running; the reaper releases its jobs at its next pass.
            logger.error("Could not release a scheduled run's jobs: %s", type(error).__name__)
    return started


__all__ = [
    "INTERVALS",
    "MAX_PER_CASE",
    "PROBLEMS",
    "RETRY_SOON",
    "SYSTEM_ACTOR",
    "LastRun",
    "ScheduleError",
    "create_schedule",
    "delete_schedule",
    "get_schedule",
    "interval",
    "last_runs",
    "list_schedules",
    "owner_may_run",
    "set_enabled",
    "start_due",
    "sweep",
]
