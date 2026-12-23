"""Which installed Shuttles may run, and the index as last read."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.auth import clock
from nightloom_api.shuttle_registry.index import IndexEntry
from nightloom_api.shuttle_registry.models import ShuttleApproval, ShuttleIndex
from nightloom_sdk.registry import ShuttleRegistry
from nightloom_sdk.shuttle import Shuttle

# The Shuttle packages Nightloom ships: they always run.
BUILT_IN_PACKAGES = frozenset(
    {
        "nightloom-shuttle-active",
        "nightloom-shuttle-crtsh",
        "nightloom-shuttle-dns",
        "nightloom-shuttle-github",
        "nightloom-shuttle-gleif",
        "nightloom-shuttle-gravatar",
        "nightloom-shuttle-hibp",
        "nightloom-shuttle-internetdb",
        "nightloom-shuttle-rdap",
        "nightloom-shuttle-registrable-domain",
        "nightloom-shuttle-ripestat",
        "nightloom-shuttle-screenshot",
        "nightloom-shuttle-usernames",
        "nightloom-shuttle-wayback",
        "nightloom-shuttle-web",
        "nightloom-shuttle-wikidata",
    }
)
INDEX_ROW = 1
REASON_MIN_LENGTH = 10


def normal_package(package: str) -> str:
    """A package name as pip compares them (PEP 503)."""
    return "-".join(part for part in package.lower().replace("_", "-").replace(".", "-").split("-"))


def is_built_in(registry: ShuttleRegistry, name: str) -> bool:
    """Shipped with Nightloom, or added in-process without a package (tests)."""
    origin = registry.origin(name)
    return origin is None or normal_package(origin.package) in BUILT_IN_PACKAGES


async def approvals(db: AsyncSession) -> dict[str, ShuttleApproval]:
    rows = await db.scalars(select(ShuttleApproval))
    return {row.name: row for row in rows}


def is_approved(registry: ShuttleRegistry, name: str, approval: ShuttleApproval | None) -> bool:
    """An approval counts only for the package and version installed now."""
    origin = registry.origin(name)
    return (
        approval is not None
        and origin is not None
        and normal_package(approval.package) == normal_package(origin.package)
        and approval.version == origin.version
    )


def blocked(registry: ShuttleRegistry, approved: dict[str, ShuttleApproval]) -> list[str]:
    """Installed third-party Shuttles without an approval for their installed version."""
    return [
        shuttle.meta.name
        for shuttle in registry.list()
        if not is_built_in(registry, shuttle.meta.name)
        and not is_approved(registry, shuttle.meta.name, approved.get(shuttle.meta.name))
    ]


async def usable(db: AsyncSession, registry: ShuttleRegistry) -> ShuttleRegistry:
    """The Shuttles that may run: everything else is treated as not installed."""
    if all(is_built_in(registry, shuttle.meta.name) for shuttle in registry.list()):
        return registry
    left_out = blocked(registry, await approvals(db))
    return registry.without(left_out) if left_out else registry


async def usable_with(
    make_session: async_sessionmaker[AsyncSession], registry: ShuttleRegistry
) -> ShuttleRegistry:
    """:func:`usable` in a short transaction of its own (for the worker)."""
    async with make_session() as db:
        return await usable(db, registry)


@dataclass(frozen=True)
class Installed:
    shuttle: type[Shuttle]
    package: str | None
    version: str | None
    built_in: bool
    approval: ShuttleApproval | None
    usable: bool


def installed(registry: ShuttleRegistry, approved: dict[str, ShuttleApproval]) -> list[Installed]:
    """Every installed Shuttle, third-party ones first, then by name."""
    rows: list[Installed] = []
    for shuttle in registry.list():
        name = shuttle.meta.name
        origin = registry.origin(name)
        built_in = is_built_in(registry, name)
        approval = approved.get(name)
        rows.append(
            Installed(
                shuttle=shuttle,
                package=origin.package if origin else None,
                version=origin.version if origin else None,
                built_in=built_in,
                approval=approval,
                usable=built_in or is_approved(registry, name, approval),
            )
        )
    return sorted(rows, key=lambda row: (row.built_in, row.shuttle.meta.name))


async def approve(
    db: AsyncSession,
    registry: ShuttleRegistry,
    name: str,
    reason: str,
    user_id: uuid.UUID,
) -> ShuttleApproval:
    """Approve the installed version of a third-party Shuttle (replacing an older approval)."""
    origin = registry.origin(name)
    assert origin is not None  # noqa: S101 - callers check is_built_in first
    row = await db.get(ShuttleApproval, name)
    if row is None:
        row = ShuttleApproval(name=name, package=origin.package, version=origin.version)
        db.add(row)
    row.package = origin.package
    row.version = origin.version
    row.reason = reason
    row.approved_by = user_id
    row.approved_at = clock.utcnow()
    await db.flush()
    return row


async def index_row(db: AsyncSession) -> ShuttleIndex | None:
    return await db.get(ShuttleIndex, INDEX_ROW)


async def store_index(
    db: AsyncSession,
    *,
    status: str,
    source: str,
    entries: list[IndexEntry] | None = None,
    error: str | None = None,
) -> ShuttleIndex:
    """Record the index's state; entries are kept from before unless new ones are given."""
    row = await db.get(ShuttleIndex, INDEX_ROW, with_for_update=True)
    if row is None:
        row = ShuttleIndex(id=INDEX_ROW, status=status, source=source, entries=[])
        db.add(row)
    row.status = status
    row.source = source
    row.error = error
    if entries is not None:
        row.entries = [entry.model_dump(mode="json") for entry in entries]
    row.updated_at = clock.utcnow()
    await db.flush()
    return row


def entries_of(row: ShuttleIndex | None) -> list[dict[str, Any]]:
    return list(row.entries) if row is not None else []
