"""Request and response bodies of ``/cases/{id}/stix-imports``."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

from nightloom_api.imports.models import StixImport
from nightloom_api.imports.stix import MAX_ENTITIES


class ImportEntityOut(BaseModel):
    key: str
    type: str
    value: str
    person: bool
    admiralty: str
    confidence: float
    note: str | None


class ImportRelationshipOut(BaseModel):
    type: str
    source_key: str
    target_key: str


class ImportSummary(BaseModel):
    """What the bundle held that is not offered."""

    # STIX type → how many objects of it Nightloom does not keep (malware, campaign...).
    skipped: dict[str, int]
    # Values that could not be read as their type.
    unreadable: int
    # Person-related entities left out because the case does not allow them.
    person_skipped: int
    # Entities a Nightloom export had redacted.
    redacted: int
    # More than 1,000 entities or 3,000 relationships: the rest were left out.
    truncated: bool


class StixImportOut(BaseModel):
    id: uuid.UUID
    name: str
    sha256: str
    created_at: datetime
    applied_at: datetime | None
    entities: list[ImportEntityOut]
    relationships: list[ImportRelationshipOut]
    summary: ImportSummary
    entities_added: int | None
    relationships_added: int | None

    @classmethod
    def build(cls, row: StixImport) -> "StixImportOut":
        summary: dict[str, Any] = {
            "skipped": {},
            "unreadable": 0,
            "person_skipped": 0,
            "redacted": 0,
            "truncated": False,
            **row.summary,
        }
        return cls(
            id=row.id,
            name=row.name,
            sha256=row.sha256,
            created_at=row.created_at,
            applied_at=row.applied_at,
            entities=[ImportEntityOut.model_validate(e) for e in row.entities],
            relationships=[ImportRelationshipOut.model_validate(r) for r in row.relationships],
            summary=ImportSummary.model_validate(summary),
            entities_added=row.entities_added,
            relationships_added=row.relationships_added,
        )


Key = Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class ImportApply(BaseModel):
    """The keys of the entities to add (from the import's ``entities``)."""

    keys: list[Key] = Field(min_length=1, max_length=MAX_ENTITIES)
