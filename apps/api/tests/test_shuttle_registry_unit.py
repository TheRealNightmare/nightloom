"""Which installed Shuttles may run: built-in ones always, others once approved."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from nightloom_api.shuttle_registry import service
from nightloom_api.shuttle_registry.models import ShuttleApproval
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_sdk import EntityInput, Finding, Shuttle, ShuttleContext, ShuttleMeta
from nightloom_sdk.registry import ShuttleOrigin, ShuttleRegistry


def _meta(name: str) -> ShuttleMeta:
    return ShuttleMeta.model_validate(
        {
            "name": name,
            "version": "1.0.0",
            "title": name.title(),
            "description": "A test Shuttle.",
            "input_types": {EntityType.DOMAIN},
            "output_entity_types": {EntityType.DOMAIN},
            "output_relationship_types": set(),
            "sensitivity": Sensitivity.INFRASTRUCTURE,
            "network": False,
        }
    )


class _Nothing(Shuttle):
    async def run(self, ctx: ShuttleContext, entity: EntityInput) -> AsyncIterator[Finding]:
        return
        yield


class Shipped(_Nothing):
    meta = _meta("shipped")


class Plain(_Nothing):
    meta = _meta("plain")


class Extra(_Nothing):
    meta = _meta("extra")


def _registry() -> ShuttleRegistry:
    registry = ShuttleRegistry()
    registry.add(Shipped, origin=ShuttleOrigin("Nightloom_Shuttle.DNS", "0.9.0"))
    registry.add(Plain)
    registry.add(Extra, origin=ShuttleOrigin("nightloom-shuttle-extra", "2.0.0"))
    return registry


def _approval(**overrides: Any) -> ShuttleApproval:
    values: dict[str, Any] = {
        "name": "extra",
        "package": "nightloom_shuttle_extra",
        "version": "2.0.0",
        "reason": "Read the code; it only calls example.org.",
        "approved_by": uuid.uuid4(),
        "approved_at": datetime(2026, 12, 23, tzinfo=UTC),
    }
    values.update(overrides)
    return ShuttleApproval(**values)


def test_built_in_means_a_shipped_package_or_no_package() -> None:
    registry = _registry()
    assert service.is_built_in(registry, "shipped")  # names compare as pip does
    assert service.is_built_in(registry, "plain")
    assert not service.is_built_in(registry, "extra")


def test_an_approval_counts_for_the_installed_version_only() -> None:
    registry = _registry()
    assert service.blocked(registry, {}) == ["extra"]
    assert service.blocked(registry, {"extra": _approval()}) == []
    assert service.blocked(registry, {"extra": _approval(version="1.9.0")}) == ["extra"]
    assert service.blocked(registry, {"extra": _approval(package="someone-else")}) == ["extra"]


def test_installed_lists_third_party_first() -> None:
    rows = service.installed(_registry(), {"extra": _approval(version="1.9.0")})
    assert [(row.shuttle.meta.name, row.built_in, row.usable) for row in rows] == [
        ("extra", False, False),
        ("plain", True, True),
        ("shipped", True, True),
    ]
    assert rows[0].approval is not None
    assert (rows[0].package, rows[0].version) == ("nightloom-shuttle-extra", "2.0.0")


async def test_usable_skips_the_database_when_everything_is_built_in() -> None:
    registry = ShuttleRegistry([Plain])

    class NoDatabase:
        async def scalars(self, *_args: object) -> object:
            raise AssertionError("queried the database")

    assert await service.usable(NoDatabase(), registry) is registry  # type: ignore[arg-type]


async def test_usable_leaves_out_unapproved_shuttles() -> None:
    class Approvals:
        def __init__(self, rows: list[ShuttleApproval]) -> None:
            self.rows = rows

        async def scalars(self, *_args: object) -> list[ShuttleApproval]:
            return self.rows

    registry = _registry()
    off = await service.usable(Approvals([]), registry)  # type: ignore[arg-type]
    assert off.get("extra") is None
    assert off.get("plain") is Plain
    on = await service.usable(Approvals([_approval()]), registry)  # type: ignore[arg-type]
    assert on.get("extra") is Extra
