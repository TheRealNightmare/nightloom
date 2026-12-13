"""Request and response bodies for ``/me/ai-providers``, ``/me/ai-usage`` and case summaries."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nightloom_api.ai import agent, extraction, summary
from nightloom_api.ai.models import (
    AgentConversation,
    AgentMessage,
    AiExtraction,
    AiProvider,
    AiSummary,
)
from nightloom_api.ai.presets import PRESETS
from nightloom_api.extraction.rules import MAX_TEXT_CHARS
from nightloom_core.entities import EntityType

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


# --- the agent (``/cases/{id}/agent/conversations``) ---------------------------------------

Question = Annotated[str, StringConstraints(min_length=1, max_length=agent.MAX_QUESTION_CHARS)]


class AgentAsk(BaseModel):
    """``provider_id``: one of your providers; your default when omitted."""

    model_config = ConfigDict(extra="forbid")

    question: Question
    provider_id: uuid.UUID | None = None


class ProposalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["started", "dismissed"]


class ProposalOut(BaseModel):
    kind: Literal["shuttle", "profile"]
    # The Shuttle's name, or the profile's ID.
    name: str
    title: str
    entities: list[str]
    values: list[str]
    reason: str
    status: Literal["proposed", "started", "dismissed"]


class AgentMessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    # queued, running, done or failed (questions are always done).
    status: str
    content: str | None
    error: str | None
    proposals: list[ProposalOut]
    preset_title: str | None
    model: str | None
    local: bool
    entities_sent: int
    person_skipped: int
    truncated: bool
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def build(cls, row: AgentMessage) -> "AgentMessageOut":
        stale = agent.is_stale(row)
        preset = PRESETS.get(row.preset) if row.preset else None
        return cls(
            id=row.id,
            role="assistant" if row.role == "assistant" else "user",
            status="failed" if stale else row.status,
            content=row.content,
            error=agent.STALE_TEXT if stale else row.error,
            proposals=[ProposalOut.model_validate(p) for p in row.proposals],
            preset_title=preset.title if preset else row.preset,
            model=row.model,
            local=row.local,
            entities_sent=row.entities_sent,
            person_skipped=row.person_skipped,
            truncated=row.truncated,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )


class ConversationSummaryOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, row: AgentConversation) -> "ConversationSummaryOut":
        return cls(id=row.id, title=row.title, created_at=row.created_at, updated_at=row.updated_at)


class ConversationList(BaseModel):
    """Your conversations in this case, most recent first (at most 20)."""

    items: list[ConversationSummaryOut] = Field(default_factory=list)


class ConversationOut(ConversationSummaryOut):
    messages: list[AgentMessageOut] = Field(default_factory=list)


# --- finding entities in text (``/cases/{id}/extractions``) --------------------------------

PastedText = Annotated[str, StringConstraints(min_length=1, max_length=MAX_TEXT_CHARS)]


class ExtractionCreate(BaseModel):
    """``use_ai``: also find names with your AI provider (``provider_id``, or your default)."""

    model_config = ConfigDict(extra="forbid")

    text: PastedText
    use_ai: bool = False
    provider_id: uuid.UUID | None = None


class FindingOut(BaseModel):
    type: EntityType
    # Normalized, as the graph would hold it, and its key.
    value: str
    key: str
    # As written in the text.
    written: str
    # The sentence it was found in.
    context: str
    # "rules" or "ai".
    source: Literal["rules", "ai"]
    # The name in English, when the model gave one.
    english: str | None = None


class ExtractionOut(BaseModel):
    id: uuid.UUID
    # done at once without AI; queued, running, done or failed with it.
    status: str
    use_ai: bool
    findings: list[FindingOut]
    # Person-related values left out: the case does not allow person entities.
    person_skipped: int
    # The model read only the start of a long text.
    truncated: bool
    error: str | None
    preset_title: str | None
    model: str | None
    local: bool
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def build(cls, row: AiExtraction) -> "ExtractionOut":
        stale = extraction.is_stale(row)
        preset = PRESETS.get(row.preset) if row.preset else None
        return cls(
            id=row.id,
            status="failed" if stale else row.status,
            use_ai=row.use_ai,
            findings=[FindingOut.model_validate(item) for item in row.findings],
            person_skipped=row.person_skipped,
            truncated=row.truncated,
            error=extraction.STALE_TEXT if stale else row.error,
            preset_title=preset.title if preset else row.preset,
            model=row.model,
            local=row.local,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )
