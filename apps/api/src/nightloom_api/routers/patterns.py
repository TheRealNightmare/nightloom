"""Patterns (``/patterns``): playbooks of steps, each running Shuttles on what came before.

Every signed-in user lists the built-in patterns, their own and the ones
others shared. Analysts and admins save their own (at most 50 each) and may
share them with everyone. Only the owner changes a pattern; the owner, or an
admin for a shared one, deletes it. Built-in patterns cannot be changed. A
pattern is run with ``pattern_id`` on ``POST /cases/{id}/scan-runs``; see
:mod:`nightloom_api.scans.patterns`.
"""

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.audit.service import Actor
from nightloom_api.auth.deps import CurrentUser, client_ip, require_role
from nightloom_api.auth.models import Role, User
from nightloom_api.infra.db import get_session
from nightloom_api.jobs.service import get_shuttle_registry
from nightloom_api.scans import patterns
from nightloom_api.scans.models import PatternRow
from nightloom_api.scans.schemas import PatternCreate, PatternOut, PatternUpdate, StepBody
from nightloom_sdk.registry import ShuttleRegistry

router = APIRouter(prefix="/patterns", tags=["patterns"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
Registry = Annotated[ShuttleRegistry, Depends(get_shuttle_registry)]
Author = Annotated[User, Depends(require_role(Role.ADMIN, Role.ANALYST))]

BUILT_IN_READ_ONLY = "Built-in patterns cannot be changed or deleted. Save a copy to change it."
NOT_FOUND = "Pattern not found."
NOT_YOURS = "Only the person who saved this pattern can change it."
NAME_TAKEN = "You already have a pattern with this name."


def _raise(error: Exception, status_code: int) -> NoReturn:
    raise HTTPException(status_code, str(error)) from error


def _steps(body: list[StepBody], registry: ShuttleRegistry) -> tuple[patterns.Step, ...]:
    try:
        return patterns.check_steps([step.to_step() for step in body], registry)
    except patterns.PatternError as error:
        _raise(error, error.status_code)


def _details(row: PatternRow, **extra: object) -> dict[str, object]:
    shuttles = list(dict.fromkeys(name for step in row.steps for name in step["shuttles"]))
    return {
        "name": row.name,
        "shared": row.shared,
        "steps": len(row.steps),
        "shuttles": shuttles,
        **extra,
    }


async def _lock_owner(db: AsyncSession, owner_id: uuid.UUID) -> None:
    """Serialize one owner's pattern changes for the transaction (name and count checks)."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"patterns:{owner_id}"},
    )


async def _commit_or_conflict(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN) from error


async def _out(
    db: AsyncSession, pattern_id: str, user: User, registry: ShuttleRegistry
) -> PatternOut:
    pattern = await patterns.get_pattern(db, pattern_id, user.id)
    assert pattern is not None  # noqa: S101 - it exists and is the caller's
    return PatternOut.build(pattern, registry, user.id)


@router.get("", response_model=list[PatternOut])
async def list_patterns(user: CurrentUser, db: DbSession, registry: Registry) -> list[PatternOut]:
    """Built-in patterns first, then the caller's own and shared ones by name."""
    return [
        PatternOut.build(pattern, registry, user.id)
        for pattern in await patterns.list_patterns(db, user.id)
    ]


@router.post("", response_model=PatternOut, status_code=status.HTTP_201_CREATED)
async def create_pattern(
    body: PatternCreate, request: Request, user: Author, db: DbSession, registry: Registry
) -> PatternOut:
    """Save a pattern (analysts and admins; at most 50 each)."""
    try:
        name = patterns.clean_name(body.name)
        description = patterns.clean_description(body.description)
    except patterns.PatternError as error:
        _raise(error, error.status_code)
    steps = _steps(body.steps, registry)
    await _lock_owner(db, user.id)
    if await patterns.name_taken(db, user.id, name):
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN)
    if await patterns.count_owned(db, user.id) >= patterns.MAX_PATTERNS_PER_USER:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"You already have {patterns.MAX_PATTERNS_PER_USER} patterns. Delete one first.",
        )
    row = PatternRow(
        owner_id=user.id,
        name=name,
        description=description,
        steps=[step.to_json() for step in steps],
        shared=body.shared,
    )
    db.add(row)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.PATTERN_CREATE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(user, client_ip(request)),
        target_type=TargetType.PATTERN,
        target_id=row.id,
        details=_details(row),
    )
    await _commit_or_conflict(db)
    return await _out(db, str(row.id), user, registry)


async def _visible_row(db: AsyncSession, pattern_id: str, user: User) -> PatternRow:
    if patterns.is_built_in(pattern_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, BUILT_IN_READ_ONLY)
    row = await patterns.get_row(db, pattern_id, lock=True)
    if row is None or not (row.shared or row.owner_id == user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return row


@router.patch("/{pattern_id}", response_model=PatternOut)
async def update_pattern(
    pattern_id: str,
    body: PatternUpdate,
    request: Request,
    user: CurrentUser,
    db: DbSession,
    registry: Registry,
) -> PatternOut:
    """Change one of your patterns: name, description, steps or whether it is shared.

    Runs already started keep the steps they started with.
    """
    await _lock_owner(db, user.id)
    row = await _visible_row(db, pattern_id, user)
    if row.owner_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_YOURS)
    changed: list[str] = []
    try:
        if body.name is not None:
            name = patterns.clean_name(body.name)
            if name != row.name:
                if await patterns.name_taken(db, user.id, name, other_than=row.id):
                    raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN)
                row.name = name
                changed.append("name")
        if body.description is not None:
            description = patterns.clean_description(body.description)
            if description != row.description:
                row.description = description
                changed.append("description")
    except patterns.PatternError as error:
        _raise(error, error.status_code)
    if body.steps is not None:
        steps = [step.to_json() for step in _steps(body.steps, registry)]
        if steps != row.steps:
            row.steps = steps
            changed.append("steps")
    if body.shared is not None and body.shared != row.shared:
        row.shared = body.shared
        changed.append("shared")
    if changed:
        await audit.record(
            db,
            action=AuditAction.PATTERN_UPDATE,
            outcome=AuditOutcome.SUCCESS,
            actor=Actor.for_user(user, client_ip(request)),
            target_type=TargetType.PATTERN,
            target_id=row.id,
            details=_details(row, changed=changed),
        )
    await _commit_or_conflict(db)
    return await _out(db, pattern_id, user, registry)


@router.delete("/{pattern_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pattern(
    pattern_id: str, request: Request, user: CurrentUser, db: DbSession
) -> Response:
    """Delete one of your patterns, or (admins) a shared one. Runs keep its name."""
    row = await _visible_row(db, pattern_id, user)
    if row.owner_id != user.id and user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_YOURS)
    await db.delete(row)
    await audit.record(
        db,
        action=AuditAction.PATTERN_DELETE,
        outcome=AuditOutcome.SUCCESS,
        actor=Actor.for_user(user, client_ip(request)),
        target_type=TargetType.PATTERN,
        target_id=row.id,
        details=_details(row, **({} if row.owner_id == user.id else {"owner": str(row.owner_id)})),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
