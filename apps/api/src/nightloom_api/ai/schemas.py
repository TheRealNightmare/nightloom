"""Request and response bodies for ``/me/ai-providers``."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nightloom_api.ai.models import AiProvider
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
