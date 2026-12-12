"""Talking to model providers: one small client per wire protocol.

Two protocols cover every preset: the OpenAI-compatible chat API (OpenAI,
Gemini, Mistral, Groq, DeepSeek, OpenRouter and local servers such as Ollama,
LM Studio and vLLM) and Anthropic's messages API. Nightloom uses no vendor
SDK and no gateway library: these clients send a handful of JSON requests
through the ``httpx`` client the caller passes (the worker's guarded client
for public providers), so every request is visible here.

Errors become :class:`LlmError` with a code and a message safe to show: the
key never appears in it, whatever the provider echoed.
"""

import json
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

from nightloom_api.ai.presets import Api
from nightloom_sdk.http import DestinationNotAllowedError, ResponseTooLargeError

ANTHROPIC_VERSION = "2023-06-01"
# The largest response read (a long model list, a long answer).
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
# The most models kept from a list.
MAX_MODELS = 500
# The most of a provider's own error message shown.
MAX_ERROR_CHARS = 300

ErrorCode = Literal["auth", "rate_limit", "unavailable", "bad_request", "bad_response"]


class LlmError(Exception):
    """A request to a provider failed. ``str()`` is safe to show and to store."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


class LlmClient(Protocol):
    async def list_models(self) -> list[str]:
        """The model IDs the key may use, sorted."""

    async def complete(
        self,
        model: str,
        messages: list[Message],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> Completion:
        """One answer to the messages (system messages first)."""


class _Base:
    def __init__(self, http: httpx.AsyncClient, base_url: str, key: str | None) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._key = key

    def _headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _scrub(self, text: str) -> str:
        if self._key:
            text = text.replace(self._key, "[key]")
        return text

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = f"{self._base}{path}"
        headers = {**self._headers(), "Accept": "application/json"}
        try:
            async with self._http.stream(
                method,
                url,
                headers=headers,
                content=None if body is None else json.dumps(body).encode(),
            ) as response:
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise LlmError("bad_response", "The provider's answer was too large.")
                status = response.status_code
        except LlmError:
            raise
        except DestinationNotAllowedError as error:
            raise LlmError(
                "unavailable", "The provider's address is not a public internet address."
            ) from error
        except ResponseTooLargeError as error:
            raise LlmError("bad_response", "The provider's answer was too large.") from error
        except httpx.TimeoutException as error:
            raise LlmError("unavailable", "The provider did not answer in time.") from error
        except httpx.HTTPError as error:
            raise LlmError(
                "unavailable", self._scrub(f"Could not reach the provider: {type(error).__name__}.")
            ) from error
        if status >= 400:
            raise self._error(status, bytes(data))
        try:
            return json.loads(data)
        except ValueError as error:
            raise LlmError("bad_response", "The provider's answer was not JSON.") from error

    def _error(self, status: int, data: bytes) -> LlmError:
        detail = _provider_message(data)
        said = f" The provider said: {self._scrub(detail)}" if detail else ""
        if status in {401, 403}:
            return LlmError("auth", f"The provider refused the key (HTTP {status}).{said}")
        if status == 429:
            return LlmError("rate_limit", f"The provider is rate-limiting this key.{said}")
        if status >= 500:
            return LlmError("unavailable", f"The provider had an error (HTTP {status}).{said}")
        return LlmError("bad_request", f"The provider refused the request (HTTP {status}).{said}")


def _provider_message(data: bytes) -> str:
    """The message in a provider's JSON error, shortened (empty if there is none)."""
    try:
        body = json.loads(data)
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    message = error.get("message") if isinstance(error, dict) else error
    if not isinstance(message, str):
        message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, str):
        return ""
    message = " ".join(message.split())
    return message[:MAX_ERROR_CHARS] + ("…" if len(message) > MAX_ERROR_CHARS else "")


def _model_ids(body: Any) -> list[str]:
    items = body.get("data") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise LlmError("bad_response", "The provider's model list was not understood.")
    ids = {
        item["id"] for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    return sorted(ids)[:MAX_MODELS]


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


class OpenAICompatibleClient(_Base):
    """``GET /models`` and ``POST /chat/completions``, bearer key (none for a local server)."""

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        return headers

    async def list_models(self) -> list[str]:
        return _model_ids(await self._request("GET", "/models"))

    async def complete(
        self,
        model: str,
        messages: list[Message],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> Completion:
        body = await self._request(
            "POST",
            "/chat/completions",
            {
                "model": model,
                "messages": [{"role": m.role, "content": m.content} for m in messages],
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        try:
            text = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise LlmError("bad_response", "The provider's answer was not understood.") from error
        if not isinstance(text, str):
            raise LlmError("bad_response", "The provider's answer held no text.")
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        return Completion(
            text=text,
            model=str(body.get("model") or model),
            input_tokens=_count(usage.get("prompt_tokens")),
            output_tokens=_count(usage.get("completion_tokens")),
        )


class AnthropicClient(_Base):
    """``GET /models`` and ``POST /messages``, with the ``x-api-key`` header."""

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-api-key": self._key or "",
            "anthropic-version": ANTHROPIC_VERSION,
        }

    async def list_models(self) -> list[str]:
        return _model_ids(await self._request("GET", "/models?limit=1000"))

    async def complete(
        self,
        model: str,
        messages: list[Message],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> Completion:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [
                {"role": m.role, "content": m.content} for m in messages if m.role != "system"
            ],
        }
        if system:
            body["system"] = system
        answer = await self._request("POST", "/messages", body)
        blocks = answer.get("content") if isinstance(answer, dict) else None
        if not isinstance(blocks, list):
            raise LlmError("bad_response", "The provider's answer was not understood.")
        text = "".join(
            block["text"]
            for block in blocks
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
        usage = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
        return Completion(
            text=text,
            model=str(answer.get("model") or model),
            input_tokens=_count(usage.get("input_tokens")),
            output_tokens=_count(usage.get("output_tokens")),
        )


def make_client(api: Api, http: httpx.AsyncClient, base_url: str, key: str | None) -> LlmClient:
    if api == "anthropic":
        return AnthropicClient(http, base_url, key)
    return OpenAICompatibleClient(http, base_url, key)


__all__ = [
    "ANTHROPIC_VERSION",
    "MAX_MODELS",
    "MAX_RESPONSE_BYTES",
    "AnthropicClient",
    "Completion",
    "ErrorCode",
    "LlmClient",
    "LlmError",
    "Message",
    "OpenAICompatibleClient",
    "make_client",
]
