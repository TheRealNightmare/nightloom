"""What the admin Shuttles page reads and sends."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from nightloom_api.jobs.schemas import ShuttleOut
from nightloom_api.shuttle_registry.service import REASON_MIN_LENGTH


class ApprovalOut(BaseModel):
    version: str
    reason: str
    approved_by: str | None
    approved_at: datetime


class InstalledOut(BaseModel):
    shuttle: ShuttleOut
    # The Python package it came from (None: added without one).
    package: str | None
    package_version: str | None
    built_in: bool
    # Built in, or enabled by an admin for the installed version.
    usable: bool
    # The last approval, even one for an older version.
    approval: ApprovalOut | None


class ListedOut(BaseModel):
    """An index entry, as the index describes it (not checked against the package)."""

    name: str
    package: str
    version: str
    summary: str
    author: str
    license: str
    homepage: str
    mode: str
    accepts: list[str]
    network: bool
    # The version of the same package installed here, if any.
    installed_version: str | None

    @classmethod
    def build(cls, entry: dict[str, Any], installed_version: str | None) -> "ListedOut":
        return cls(**entry, installed_version=installed_version)


class IndexOut(BaseModel):
    status: str | None
    source: str | None
    error: str | None
    updated_at: datetime | None
    # Whether the worker may fetch it (NIGHTLOOM_SHUTTLE_INDEX_URL is set).
    fetch_enabled: bool
    entries: list[ListedOut]


class ShuttlesOut(BaseModel):
    installed: list[InstalledOut]
    index: IndexOut


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Why this Shuttle is trusted (kept with the approval and in the audit log).
    reason: str = Field(min_length=REASON_MIN_LENGTH, max_length=500)

    @field_validator("reason")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        value = value.strip()
        if len(value) < REASON_MIN_LENGTH:
            raise ValueError(f"Give a reason of at least {REASON_MIN_LENGTH} characters.")
        return value
