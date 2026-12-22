"""Request and response bodies for scan profiles and scan runs."""

import uuid
from collections import Counter
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from nightloom_api.scans import patterns as pattern_rules
from nightloom_api.scans.models import ScanRun, ScanSchedule, ScheduleEvery
from nightloom_api.scans.patterns import Pattern, Step, StepInput
from nightloom_api.scans.profiles import (
    DESCRIPTION_MAX_LENGTH,
    MAX_SHUTTLES,
    NAME_MAX_LENGTH,
    Profile,
    accepted_types,
    missing_shuttles,
)
from nightloom_api.scans.schedules import LastRun
from nightloom_api.scans.service import MAX_RUN_ENTITIES
from nightloom_core.entities import EntityType
from nightloom_core.normalize import MAX_KEY_LENGTH
from nightloom_sdk.meta import NAME_MAX_LENGTH as SHUTTLE_NAME_MAX_LENGTH
from nightloom_sdk.registry import ShuttleRegistry

ShuttleName = Annotated[str, StringConstraints(min_length=1, max_length=SHUTTLE_NAME_MAX_LENGTH)]
# Checked again (and cleaned) by nightloom_api.scans.profiles.
ProfileName = Annotated[str, StringConstraints(max_length=NAME_MAX_LENGTH * 2)]
ProfileDescription = Annotated[str, StringConstraints(max_length=DESCRIPTION_MAX_LENGTH * 2)]


class ProfileOut(BaseModel):
    id: str
    name: str
    description: str
    # Shuttle names, in the order they run.
    shuttles: list[str]
    built_in: bool
    # Entity types at least one of its installed Shuttles accepts.
    input_types: list[EntityType]
    # Its Shuttles that are not installed (left out of runs).
    missing_shuttles: list[str]
    updated_at: datetime | None

    @classmethod
    def build(cls, profile: Profile, registry: ShuttleRegistry) -> "ProfileOut":
        return cls(
            id=profile.id,
            name=profile.name,
            description=profile.description,
            shuttles=list(profile.shuttles),
            built_in=profile.built_in,
            input_types=accepted_types(profile, registry),
            missing_shuttles=missing_shuttles(profile, registry),
            updated_at=profile.updated_at,
        )


class ProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ProfileName
    description: ProfileDescription = ""
    shuttles: list[ShuttleName] = Field(min_length=1, max_length=MAX_SHUTTLES * 2)


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ProfileName | None = None
    description: ProfileDescription | None = None
    shuttles: list[ShuttleName] | None = Field(
        default=None, min_length=1, max_length=MAX_SHUTTLES * 2
    )


# --- patterns ------------------------------------------------------------------------------


class StepBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shuttles: list[ShuttleName] = Field(
        min_length=1, max_length=pattern_rules.MAX_STEP_SHUTTLES * 2
    )
    on: StepInput
    types: list[EntityType] = Field(default_factory=list, max_length=len(EntityType))

    def to_step(self) -> Step:
        return Step(shuttles=tuple(self.shuttles), on=self.on, types=tuple(self.types))


class StepOut(BaseModel):
    shuttles: list[str]
    on: StepInput
    types: list[EntityType]


class PatternOut(BaseModel):
    id: str
    name: str
    description: str
    steps: list[StepOut]
    built_in: bool
    # Shared with everyone on the instance (built-in patterns always are).
    shared: bool
    # The user who saved it, and whether it is the caller's (who may change it).
    owner_id: uuid.UUID | None
    owner_name: str | None
    mine: bool
    # What the first step can start on.
    input_types: list[EntityType]
    # Its Shuttles that are not installed (left out of runs).
    missing_shuttles: list[str]
    updated_at: datetime | None

    @classmethod
    def build(cls, pattern: Pattern, registry: ShuttleRegistry, user_id: uuid.UUID) -> "PatternOut":
        return cls(
            id=pattern.id,
            name=pattern.name,
            description=pattern.description,
            steps=[
                StepOut(shuttles=list(step.shuttles), on=step.on, types=list(step.types))
                for step in pattern.steps
            ],
            built_in=pattern.built_in,
            shared=pattern.shared,
            owner_id=pattern.owner_id,
            owner_name=pattern.owner_name,
            mine=pattern.owner_id == user_id,
            input_types=pattern_rules.input_types(pattern, registry),
            missing_shuttles=pattern_rules.missing_shuttles(pattern, registry),
            updated_at=pattern.updated_at,
        )


PatternName = Annotated[str, StringConstraints(max_length=pattern_rules.NAME_MAX_LENGTH * 2)]
PatternDescription = Annotated[
    str, StringConstraints(max_length=pattern_rules.DESCRIPTION_MAX_LENGTH * 2)
]


class PatternCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PatternName
    description: PatternDescription = ""
    steps: list[StepBody] = Field(min_length=1, max_length=pattern_rules.MAX_STEPS)
    shared: bool = False


class PatternUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PatternName | None = None
    description: PatternDescription | None = None
    steps: list[StepBody] | None = Field(
        default=None, min_length=1, max_length=pattern_rules.MAX_STEPS
    )
    shared: bool | None = None


# --- runs ------------------------------------------------------------------------------------


class RunCreate(BaseModel):
    """Body of ``POST /cases/{id}/scan-runs``: a profile or a pattern."""

    model_config = ConfigDict(extra="forbid")

    profile_id: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None
    pattern_id: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None
    entity_keys: list[
        Annotated[str, StringConstraints(min_length=1, max_length=MAX_KEY_LENGTH)]
    ] = Field(min_length=1, max_length=MAX_RUN_ENTITIES)
    # Run every Shuttle even if its recent results are cached.
    fresh: bool = False
    # Also continue from the infrastructure entities it finds (the case must allow it).
    pivot: bool = False

    @model_validator(mode="after")
    def _one_kind(self) -> "RunCreate":
        if (self.profile_id is None) == (self.pattern_id is None):
            raise ValueError("Give either profile_id or pattern_id.")
        if self.pattern_id is not None and self.pivot:
            raise ValueError("A pattern run cannot also pivot.")
        return self


class RunJobs(BaseModel):
    """A run's released jobs by status."""

    queued: int = 0
    running: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0


class RunOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    profile_id: str
    profile_name: str
    requested_by: uuid.UUID | None
    # running, finished, cancelled or stopped.
    status: str
    # Why a stopped run stopped: case_not_open or requester_not_allowed.
    stop_reason: str | None
    entities: int
    # Jobs the run planned, how many have been queued so far, and how many
    # wait for a free job slot.
    total: int
    released: int
    waiting: int
    # (Shuttle, entity) pairs left out: not accepted, person gate, not installed.
    skipped: int
    jobs: RunJobs
    use_cache: bool
    # A pivot: its limits, how many new entities it found, the furthest hop
    # released so far, and which limit stopped its expansion ("jobs" or "entities").
    pivot: bool
    max_depth: int
    max_jobs: int
    max_entities: int
    discovered: int
    depth: int
    capped: str | None
    # A pattern run (profile_id and profile_name then name the pattern): how
    # many steps it has and the latest one planned so far (0-based).
    pattern: bool
    steps: int
    step: int
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def build(cls, run: ScanRun, counts: Counter[str]) -> "RunOut":
        return cls(
            id=run.id,
            case_id=run.case_id,
            profile_id=run.profile_id,
            profile_name=run.profile_name,
            requested_by=run.requested_by,
            status=run.status,
            stop_reason=run.stop_reason,
            entities=run.entities,
            total=run.total,
            released=run.released,
            waiting=max(0, run.total - run.released) if run.status == "running" else 0,
            skipped=run.skipped,
            jobs=RunJobs(**{status: counts.get(status, 0) for status in RunJobs.model_fields}),
            use_cache=run.use_cache,
            pivot=run.pivot,
            max_depth=run.max_depth,
            max_jobs=run.max_jobs,
            max_entities=run.max_entities,
            discovered=run.discovered,
            depth=max((int(item.get("depth", 0)) for item in run.plan[: run.released]), default=0),
            capped=run.capped,
            pattern=run.is_pattern,
            steps=len(run.pattern_steps),
            step=run.step,
            created_at=run.created_at,
            finished_at=run.finished_at,
        )


class RunPage(BaseModel):
    items: list[RunOut]


# --- schedules ---------------------------------------------------------------------------


class ScheduleCreate(BaseModel):
    """Body of ``POST /cases/{id}/scan-schedules``."""

    model_config = ConfigDict(extra="forbid")

    profile_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    entity_keys: list[
        Annotated[str, StringConstraints(min_length=1, max_length=MAX_KEY_LENGTH)]
    ] = Field(min_length=1, max_length=MAX_RUN_ENTITIES)
    every: ScheduleEvery


class ScheduleUpdate(BaseModel):
    """Body of ``PATCH /cases/{id}/scan-schedules/{schedule_id}``: pause or resume."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool


class ScheduleChanges(BaseModel):
    entity_added: int
    relationship_added: int
    property_changed: int


class ScheduleRun(BaseModel):
    """The latest run a schedule started, and what its jobs added or changed."""

    id: uuid.UUID
    status: str
    created_at: datetime
    finished_at: datetime | None
    changes: ScheduleChanges


class ScheduleOut(BaseModel):
    id: uuid.UUID
    profile_id: str
    profile_name: str
    entity_keys: list[str]
    every: ScheduleEvery
    enabled: bool
    created_by: uuid.UUID | None
    created_at: datetime
    next_run_at: datetime
    last_attempt_at: datetime | None
    # Why the last attempt started no run; null when it did.
    last_problem: str | None
    last_run: ScheduleRun | None

    @classmethod
    def build(cls, row: ScanSchedule, last: LastRun | None) -> "ScheduleOut":
        return cls(
            id=row.id,
            profile_id=row.profile_id,
            profile_name=row.profile_name,
            entity_keys=list(row.entity_keys),
            every=ScheduleEvery(row.every),
            enabled=row.enabled,
            created_by=row.created_by,
            created_at=row.created_at,
            next_run_at=row.next_run_at,
            last_attempt_at=row.last_attempt_at,
            last_problem=row.last_problem,
            last_run=None
            if last is None
            else ScheduleRun(
                id=last.run.id,
                status=last.run.status,
                created_at=last.run.created_at,
                finished_at=last.run.finished_at,
                changes=ScheduleChanges(
                    **{kind.value: count for kind, count in last.changes.items()}
                ),
            ),
        )


class ScheduleList(BaseModel):
    items: list[ScheduleOut]
