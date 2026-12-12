"""The providers a user can pick, and where each one is.

Every preset but Anthropic speaks the OpenAI-compatible chat API, so one
client covers them; ``local`` is a model server the operator allowed with
``NIGHTLOOM_AI_LOCAL_URLS`` (Ollama, LM Studio, vLLM).
"""

from dataclasses import dataclass
from typing import Literal

Api = Literal["openai", "anthropic"]


@dataclass(frozen=True, slots=True)
class Preset:
    slug: str
    title: str
    api: Api
    # None: the user gives it (custom: a public HTTPS URL; local: one of the
    # operator's NIGHTLOOM_AI_LOCAL_URLS).
    base_url: str | None
    needs_key: bool
    # Where a user gets a key (shown in the form).
    key_help: str | None = None


PRESETS: dict[str, Preset] = {
    preset.slug: preset
    for preset in (
        Preset(
            "openai",
            "OpenAI",
            "openai",
            "https://api.openai.com/v1",
            needs_key=True,
            key_help="https://platform.openai.com/api-keys",
        ),
        Preset(
            "anthropic",
            "Anthropic",
            "anthropic",
            "https://api.anthropic.com/v1",
            needs_key=True,
            key_help="https://console.anthropic.com/settings/keys",
        ),
        Preset(
            "gemini",
            "Google Gemini",
            "openai",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            needs_key=True,
            key_help="https://aistudio.google.com/apikey",
        ),
        Preset(
            "mistral",
            "Mistral",
            "openai",
            "https://api.mistral.ai/v1",
            needs_key=True,
            key_help="https://console.mistral.ai/api-keys",
        ),
        Preset(
            "groq",
            "Groq",
            "openai",
            "https://api.groq.com/openai/v1",
            needs_key=True,
            key_help="https://console.groq.com/keys",
        ),
        Preset(
            "deepseek",
            "DeepSeek",
            "openai",
            "https://api.deepseek.com/v1",
            needs_key=True,
            key_help="https://platform.deepseek.com/api_keys",
        ),
        Preset(
            "openrouter",
            "OpenRouter",
            "openai",
            "https://openrouter.ai/api/v1",
            needs_key=True,
            key_help="https://openrouter.ai/settings/keys",
        ),
        # Any other OpenAI-compatible API on a public HTTPS address.
        Preset("custom", "Other OpenAI-compatible API", "openai", None, needs_key=True),
        Preset("local", "Local model server", "openai", None, needs_key=False),
    )
}

__all__ = ["PRESETS", "Api", "Preset"]
