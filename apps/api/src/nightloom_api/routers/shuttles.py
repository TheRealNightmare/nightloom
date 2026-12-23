"""The Shuttles that may run, as metadata."""

from typing import Annotated

from fastapi import APIRouter, Query

from nightloom_api.auth.deps import CurrentUser
from nightloom_api.jobs.schemas import ShuttleOut
from nightloom_api.shuttle_registry.deps import UsableRegistry
from nightloom_core.entities import EntityType

router = APIRouter(prefix="/shuttles", tags=["shuttles"])


@router.get("", response_model=list[ShuttleOut])
async def list_shuttles(
    _user: CurrentUser,
    registry: UsableRegistry,
    input_type: Annotated[EntityType | None, Query()] = None,
) -> list[ShuttleOut]:
    """Shuttles by name (any signed-in user); ``input_type`` keeps those accepting it.

    Lists every installed Shuttle that may run (third-party ones only once an
    admin has enabled them), including ones a case may refuse (active or
    person-related): whether one can run is decided per case when a job is
    created.
    """
    return [ShuttleOut.build(shuttle.meta) for shuttle in registry.list(input_type)]
