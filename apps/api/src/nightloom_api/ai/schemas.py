"""Request and response bodies for ``/me/ai-providers``, ``/me/ai-usage`` and case summaries."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nightloom_api.ai import summary
from nightloom_api.ai.models import AiProvider, AiSummary
from nightloom_api.ai.presets import PRESETS

Label = Annotated[str, StringConstraints(max_length=80)]
Model = Annotated[str, StringConstraints(max_length=200)]
# Keys are long opaque strings; 1 KB is far beyond any provider's.
Key = Annotated[str, StringConstraints(max_length=1024)]
Url = Annotated[str, StringConstraints(max_length=500)]


class PresetOut(BaseModel):
    slug: str
    title: str
    needs_key: bool
    # None: the user gives it (custom), or picks one of local_urls (local).
    base_url: str | None
    key_help: str | None


class PresetList(BaseModel):
    items: list[PresetOut]
    # The operator's local model servers (NIGHTLOOM_AI_LOCAL_URLS), for the "local" preset.
    local_urls: list[str]
    # False: NIGHTLOOM_AI_SECRET is unset and no provider can be added.
    enabled: bool


class ProviderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: str
    label: Label | None = None
    base_url: Url | None = None
    api_key: Key | None = None
    model: Model | None = None


class ProviderUpdate(BaseModel):
    """Omitted fields are left unchanged. ``api_key`` replaces the key (it is never shown)."""

    model_config = ConfigDict(extra="forbid")

    label: Label | None = None
    model: Model | None = None
    is_default: bool | None = None
    api_key: Key | None = None


class ProviderOut(BaseModel):
    id: uuid.UUID
    preset: str
    preset_title: str
    label: str
    base_url: str
    local: bool
    # "sk-…a91f", or None when no key is stored. The key itself is never returned.
    key_hint: str | None
    model: str | None
    is_default: bool
    test_status: str
    tested_at: datetime | None
    test_message: str | None
    models: list[str]
    created_at: datetime

    @classmethod
    def build(cls, row: AiProvider) -> "ProviderOut":
        preset = PRESETS.get(row.preset)
        return cls(
            id=row.id,
            preset=row.preset,
            preset_title=preset.title if preset else row.preset,
            label=row.label,
            base_url=row.base_url,
            local=row.local,
            key_hint=row.key_hint,
            model=row.model,
            is_default=row.is_default,
            test_status=row.test_status,
            tested_at=row.tested_at,
            test_message=row.test_message,
            models=[str(model) for model in row.models],
            created_at=row.created_at,
        )


class ProviderList(BaseModel):
    items: list[ProviderOut] = Field(default_factory=list)


# --- case summaries (``/cases/{id}/ai-summaries``) -----------------------------------------


class SummaryCreate(BaseModel):
    """``provider_id``: one of your providers; your default when omitted."""

    model_config = ConfigDict(extra="forbid")

    provider_id: uuid.UUID | None = None


class SummaryOut(BaseModel):
    id: uuid.UUID
    # queued, running, done or failed.
    status: str
    text: str | None
    error: str | None
    requested_by: uuid.UUID | None
    # The requester's display name; None once they are gone.
    requested_by_name: str | None
    preset: str
    preset_title: str
    model: str
    local: bool
    entities_sent: int
    relationships_sent: int
    person_skipped: int
    truncated: bool
    input_tokens: int | None
    output_tokens: int | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def build(cls, row: AiSummary, requested_by_name: str | None) -> "SummaryOut":
        preset = PRESETS.get(row.preset)
        stale = summary.is_stale(row)
        return cls(
            id=row.id,
            status="failed" if stale else row.status,
            text=row.body,
            error=summary.STALE_TEXT if stale else row.error,
            requested_by=row.requested_by,
            requested_by_name=requested_by_name,
            preset=row.preset,
            preset_title=preset.title if preset else row.preset,
            model=row.model,
            local=row.local,
            entities_sent=row.entities_sent,
            relationships_sent=row.relationships_sent,
            person_skipped=row.person_skipped,
            truncated=row.truncated,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )


class SummaryList(BaseModel):
    """Newest first (at most 5)."""

    items: list[SummaryOut] = Field(default_factory=list)


# --- usage (``/me/ai-usage``) --------------------------------------------------------------


class UsageRow(BaseModel):
    feature: str
    preset: str
    preset_title: str
    model: str
    requests: int
    input_tokens: int
    output_tokens: int


class UsageOut(BaseModel):
    """Your requests since ``since`` (the start of this month, UTC), by feature and model."""

    since: datetime
    items: list[UsageRow] = Field(default_factory=list)
