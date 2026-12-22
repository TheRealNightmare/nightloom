"""Patterns: playbooks of steps, each running Shuttles on what came before.

A pattern is a list of 1 to :data:`MAX_STEPS` **steps**. Each step names 1 to
:data:`MAX_STEP_SHUTTLES` Shuttles and what they run **on**:

- ``start``: the entities the pattern was started on (always the first step's);
- ``previous``: what the previous step's jobs found;
- ``found``: what every earlier step's jobs found.

A step may also name **types**: only entities of these types are taken
(otherwise every type one of its Shuttles accepts). "Found" means the
entities a job created or updated (``stats.entities_touched``), never the
starting entities, and never person-related types: patterns follow
infrastructure, organizations and repositories, not people.

Steps on found entities run only passive Shuttles that do not look for
people (checked when the pattern is saved). Person-related and website-visit
Shuttles may run on the starting entities, where the case's settings decide
as for any run. Active Shuttles are never in a pattern.

Three patterns are **built in** (code, the same everywhere); every analyst
or admin saves their own (table ``patterns``, at most :data:`MAX_PATTERNS_PER_USER`)
and may **share** them with everyone on the instance. Only the owner changes
a pattern; admins may also delete a shared one. A pattern names Shuttles, not
versions; one that is not installed is left out of a run and reported.
"""

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.scans.models import PatternRow
from nightloom_core.entities import EntityType, Sensitivity, sensitivity_of
from nightloom_sdk.meta import Mode
from nightloom_sdk.registry import ShuttleRegistry

NAME_MAX_LENGTH = 60
DESCRIPTION_MAX_LENGTH = 300
MAX_STEPS = 5
MAX_STEP_SHUTTLES = 15
MAX_PATTERNS_PER_USER = 50
# A pattern run: at most this many planned jobs, and entities taken per step.
MAX_PATTERN_JOBS = 200
MAX_STEP_ENTITIES = 100

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class StepInput(StrEnum):
    START = "start"
    PREVIOUS = "previous"
    FOUND = "found"


@dataclass(frozen=True)
class Step:
    shuttles: tuple[str, ...]
    on: StepInput
    # Empty: every type one of the step's Shuttles accepts.
    types: tuple[EntityType, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "shuttles": list(self.shuttles),
            "on": self.on.value,
            "types": [entity_type.value for entity_type in self.types],
        }

    @classmethod
    def from_json(cls, value: dict[str, Any]) -> "Step":
        return cls(
            shuttles=tuple(str(name) for name in value.get("shuttles", [])),
            on=StepInput(value.get("on", StepInput.START.value)),
            types=tuple(EntityType(item) for item in value.get("types", [])),
        )


@dataclass(frozen=True)
class Pattern:
    id: str
    name: str
    description: str
    steps: tuple[Step, ...]
    built_in: bool
    shared: bool = False
    owner_id: uuid.UUID | None = None
    owner_name: str | None = None
    updated_at: datetime | None = None

    @property
    def shuttles(self) -> tuple[str, ...]:
        """Every Shuttle of every step, once, in order."""
        return tuple(dict.fromkeys(name for step in self.steps for name in step.shuttles))


BUILT_IN_PATTERNS: tuple[Pattern, ...] = (
    Pattern(
        id="domain-to-infrastructure",
        name="Domain to infrastructure",
        description=(
            "A domain's DNS records, certificates and registration; then the DNS of the names "
            "found; then where the addresses found sit and what is open on them."
        ),
        steps=(
            Step(("dns", "crtsh", "rdap"), StepInput.START, (EntityType.DOMAIN,)),
            Step(("dns",), StepInput.PREVIOUS, (EntityType.DOMAIN,)),
            Step(("ripestat", "internetdb"), StepInput.FOUND, (EntityType.IP_ADDRESS,)),
        ),
        built_in=True,
        shared=True,
    ),
    Pattern(
        id="address-neighbourhood",
        name="Address neighbourhood",
        description=(
            "An address's names, network and open ports; then the DNS records and registration "
            "of the names found."
        ),
        steps=(
            Step(("reverse-dns", "ripestat", "internetdb"), StepInput.START),
            Step(("dns", "rdap"), StepInput.PREVIOUS, (EntityType.DOMAIN,)),
        ),
        built_in=True,
        shared=True,
    ),
    Pattern(
        id="organization-code-exposure",
        name="Organization code exposure",
        description=(
            "An organization's public GitHub repositories, then secrets exposed in them. "
            "Nightloom records where a secret is, never the secret."
        ),
        steps=(
            Step(("github-repos",), StepInput.START, (EntityType.ORGANIZATION,)),
            Step(("github-secrets",), StepInput.PREVIOUS, (EntityType.REPOSITORY,)),
        ),
        built_in=True,
        shared=True,
    ),
)
_BUILT_IN = {pattern.id: pattern for pattern in BUILT_IN_PATTERNS}


class PatternError(Exception):
    """``str(error)`` is safe to return to the client."""

    status_code = 422

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


def clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not 1 <= len(cleaned) <= NAME_MAX_LENGTH or _CONTROL.search(cleaned):
        raise PatternError(f"name must be 1 to {NAME_MAX_LENGTH} characters of plain text.")
    return cleaned


def clean_description(description: str) -> str:
    cleaned = " ".join(description.split())
    if len(cleaned) > DESCRIPTION_MAX_LENGTH or _CONTROL.search(cleaned):
        raise PatternError(
            f"description must be at most {DESCRIPTION_MAX_LENGTH} characters of plain text."
        )
    return cleaned


def follows(entity_type: EntityType) -> bool:
    """Whether a pattern may take found entities of this type into a later step."""
    return sensitivity_of(entity_type) != Sensitivity.PERSON


def check_steps(steps: Sequence[Step], registry: ShuttleRegistry) -> tuple[Step, ...]:
    """The steps, Shuttles de-duplicated per step; 422 with a plain message otherwise."""
    if not 1 <= len(steps) <= MAX_STEPS:
        raise PatternError(f"A pattern has 1 to {MAX_STEPS} steps.")
    cleaned: list[Step] = []
    for number, step in enumerate(steps, start=1):
        where = f"Step {number}"
        if number == 1 and step.on != StepInput.START:
            raise PatternError("Step 1 runs on the entities the pattern starts on.")
        shuttles = tuple(dict.fromkeys(step.shuttles))
        if not 1 <= len(shuttles) <= MAX_STEP_SHUTTLES:
            raise PatternError(f"{where} runs 1 to {MAX_STEP_SHUTTLES} Shuttles.")
        accepted: set[EntityType] = set()
        for name in shuttles:
            shuttle = registry.get(name)
            if shuttle is None:
                raise PatternError(f"{where}: unknown Shuttle {name[:63]}.")
            meta = shuttle.meta
            if meta.mode == Mode.ACTIVE:
                raise PatternError(
                    f"{where}: {name} is an active Shuttle; patterns hold passive Shuttles only "
                    "(active ones run one at a time, on verified targets)."
                )
            if step.on != StepInput.START:
                if meta.mode == Mode.VISIT:
                    raise PatternError(
                        f"{where}: {name} visits the website, so it can only run on the "
                        "entities the pattern starts on."
                    )
                if meta.sensitivity == Sensitivity.PERSON:
                    raise PatternError(
                        f"{where}: {name} looks for people, so it can only run on the "
                        "entities the pattern starts on."
                    )
            accepted |= set(meta.input_types)
        types = tuple(dict.fromkeys(step.types))
        for entity_type in types:
            if entity_type not in accepted:
                raise PatternError(f"{where}: none of its Shuttles takes {entity_type.value}.")
            if step.on != StepInput.START and not follows(entity_type):
                raise PatternError(
                    f"{where}: patterns never take found {entity_type.value} entities further."
                )
        cleaned.append(Step(shuttles=shuttles, on=step.on, types=types))
    return tuple(cleaned)


def input_types(pattern: Pattern, registry: ShuttleRegistry) -> list[EntityType]:
    """What the pattern can start on: the types its first step takes."""
    first = pattern.steps[0]
    accepted: set[EntityType] = set()
    for name in first.shuttles:
        shuttle = registry.get(name)
        if shuttle is not None and shuttle.meta.mode != Mode.ACTIVE:
            accepted |= set(shuttle.meta.input_types)
    if first.types:
        accepted &= set(first.types)
    return sorted(accepted)


def missing_shuttles(pattern: Pattern, registry: ShuttleRegistry) -> list[str]:
    return [name for name in pattern.shuttles if registry.get(name) is None]


def _from_row(row: PatternRow, owner_name: str | None) -> Pattern:
    return Pattern(
        id=str(row.id),
        name=row.name,
        description=row.description,
        steps=tuple(Step.from_json(step) for step in row.steps),
        built_in=False,
        shared=row.shared,
        owner_id=row.owner_id,
        owner_name=owner_name,
        updated_at=row.updated_at,
    )


async def _owner_names(db: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    from nightloom_api.auth.models import User

    wanted = set(ids)
    if not wanted:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))
    return {user_id: name for user_id, name in rows.all()}


async def list_patterns(db: AsyncSession, user_id: uuid.UUID) -> list[Pattern]:
    """Built-in patterns, then the user's own and the ones others shared, by name."""
    rows = list(
        (
            await db.execute(
                select(PatternRow)
                .where(or_(PatternRow.owner_id == user_id, PatternRow.shared.is_(True)))
                .order_by(func.lower(PatternRow.name), PatternRow.created_at)
            )
        ).scalars()
    )
    names = await _owner_names(db, (row.owner_id for row in rows))
    return [*BUILT_IN_PATTERNS, *(_from_row(row, names.get(row.owner_id)) for row in rows)]


async def get_row(db: AsyncSession, pattern_id: str, *, lock: bool = False) -> PatternRow | None:
    try:
        parsed = uuid.UUID(pattern_id)
    except ValueError:
        return None
    statement = select(PatternRow).where(PatternRow.id == parsed)
    if lock:
        statement = statement.with_for_update()
    return (await db.execute(statement)).scalar_one_or_none()


async def get_pattern(db: AsyncSession, pattern_id: str, user_id: uuid.UUID) -> Pattern | None:
    """A built-in pattern, the user's own, or one shared with everyone; else None."""
    if pattern_id in _BUILT_IN:
        return _BUILT_IN[pattern_id]
    row = await get_row(db, pattern_id)
    if row is None or not (row.shared or row.owner_id == user_id):
        return None
    names = await _owner_names(db, [row.owner_id])
    return _from_row(row, names.get(row.owner_id))


def is_built_in(pattern_id: str) -> bool:
    return pattern_id in _BUILT_IN


async def name_taken(
    db: AsyncSession, owner_id: uuid.UUID, name: str, *, other_than: uuid.UUID | None = None
) -> bool:
    statement = select(PatternRow.id).where(
        PatternRow.owner_id == owner_id, func.lower(PatternRow.name) == name.lower()
    )
    if other_than is not None:
        statement = statement.where(PatternRow.id != other_than)
    return (await db.execute(statement.limit(1))).first() is not None


async def count_owned(db: AsyncSession, owner_id: uuid.UUID) -> int:
    count = await db.scalar(
        select(func.count()).select_from(PatternRow).where(PatternRow.owner_id == owner_id)
    )
    return int(count or 0)


__all__ = [
    "BUILT_IN_PATTERNS",
    "DESCRIPTION_MAX_LENGTH",
    "MAX_PATTERNS_PER_USER",
    "MAX_PATTERN_JOBS",
    "MAX_STEPS",
    "MAX_STEP_ENTITIES",
    "MAX_STEP_SHUTTLES",
    "NAME_MAX_LENGTH",
    "Pattern",
    "PatternError",
    "Step",
    "StepInput",
    "check_steps",
    "clean_description",
    "clean_name",
    "count_owned",
    "follows",
    "get_pattern",
    "get_row",
    "input_types",
    "is_built_in",
    "list_patterns",
    "missing_shuttles",
    "name_taken",
]
