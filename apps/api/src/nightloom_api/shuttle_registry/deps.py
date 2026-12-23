"""FastAPI dependency: the Shuttles that may run."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.infra.db import get_sessionmaker
from nightloom_api.jobs.service import get_shuttle_registry
from nightloom_api.shuttle_registry.service import usable_with
from nightloom_sdk.registry import ShuttleRegistry


async def get_usable_registry(
    installed: Annotated[ShuttleRegistry, Depends(get_shuttle_registry)],
    make_session: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker)],
) -> ShuttleRegistry:
    """The installed Shuttles less third-party ones no admin has enabled.

    Read in a session of its own, so the request's session stays untouched.
    """
    return await usable_with(make_session, installed)


UsableRegistry = Annotated[ShuttleRegistry, Depends(get_usable_registry)]
