"""AI providers without a database: key encryption, settings, locating providers, the client."""

import hashlib
import json
import uuid
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from nightloom_api.ai import service
from nightloom_api.ai.client import (
    ANTHROPIC_VERSION,
    MAX_RESPONSE_BYTES,
    AnthropicClient,
    LlmError,
    Message,
    OpenAICompatibleClient,
)
from nightloom_api.ai.crypto import KeyDecryptionError, decrypt_key, encrypt_key, key_hint
from nightloom_api.ai.presets import PRESETS
from nightloom_api.config import Settings, normalize_base_url

SECRET = bytes(range(32))
KEY = "sk-test-0123456789abcdefghij"


# --- keys at rest ------------------------------------------------------------------------


def test_a_key_round_trips_only_for_its_user_and_provider() -> None:
    user, provider = uuid.uuid4(), uuid.uuid4()
    nonce, ciphertext = encrypt_key(SECRET, user, provider, KEY)
    assert KEY.encode() not in ciphertext
    assert decrypt_key(SECRET, user, provider, nonce, ciphertext) == KEY
    # Copied to another user's or provider's row, or read with another secret: refused.
    with pytest.raises(KeyDecryptionError):
        decrypt_key(SECRET, uuid.uuid4(), provider, nonce, ciphertext)
    with pytest.raises(KeyDecryptionError):
        decrypt_key(SECRET, user, uuid.uuid4(), nonce, ciphertext)
    with pytest.raises(KeyDecryptionError):
        decrypt_key(bytes(32), user, provider, nonce, ciphertext)
    # A fresh nonce each time.
    assert encrypt_key(SECRET, user, provider, KEY)[0] != nonce


def test_a_key_is_shown_only_as_a_hint() -> None:
    assert key_hint(KEY) == "sk-…ghij"
    assert key_hint("short") == "…rt"


# --- settings ----------------------------------------------------------------------------


def test_the_ai_secret_is_long_hashed_and_never_echoed() -> None:
    good = "a" * 64
    assert (
        Settings(ai_secret=SecretStr(good)).ai_secret_bytes
        == hashlib.sha256(good.encode()).digest()
    )
    assert Settings(ai_secret=SecretStr("")).ai_secret_bytes is None
    with pytest.raises(ValidationError) as caught:
        Settings(ai_secret=SecretStr("too-short-secret"))
    assert "too-short-secret" not in str(caught.value)
    assert "at least 32 random characters" in str(caught.value)


def test_a_placeholder_ai_secret_is_refused_in_production() -> None:
    with pytest.raises(ValidationError, match="NIGHTLOOM_AI_SECRET"):
        Settings(
            env="production",
            database_url=SecretStr("postgresql+asyncpg://n:x@db/n"),
            neo4j_password=SecretStr("x"),
            valkey_url=SecretStr("redis://:x@valkey:6379/0"),
            s3_access_key=SecretStr("x"),
            s3_secret_key=SecretStr("x"),
            ai_secret=SecretStr("change-me-ai-secret-0000000000000000"),
        )


def test_local_model_servers_are_listed_and_normalized() -> None:
    settings = Settings(ai_local_urls=" http://Ollama:11434/v1/ , http://127.0.0.1:1234/v1")
    assert settings.ai_local_base_urls == {
        "http://ollama:11434/v1",
        "http://127.0.0.1:1234/v1",
    }
    with pytest.raises(ValidationError):
        Settings(ai_local_urls="ftp://ollama/v1")
    with pytest.raises(ValidationError):
        Settings(ai_local_urls="http://user:pass@ollama/v1")
    assert (
        normalize_base_url("HTTPS://API.Example.com:8443/v1/") == "https://api.example.com:8443/v1"
    )


# --- where requests go ------------------------------------------------------------------


def test_presets_have_fixed_addresses() -> None:
    location = service.locate(Settings(), PRESETS["anthropic"], "https://evil.example/")
    assert (location.api, location.base_url, location.local) == (
        "anthropic",
        "https://api.anthropic.com/v1",
        False,
    )


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://api.example.com/v1", "https://"),
        ("https://localhost:8000/v1", "public address"),
        ("https://10.0.0.5/v1", "public address"),
        ("https://[::1]/v1", "public address"),
        ("https://ollama/v1", "public address"),
        ("https://models.internal/v1", "public address"),
        ("https://user:pw@api.example.com/v1", "user name"),
        ("", "needs a base URL"),
    ],
)
def test_a_custom_provider_must_be_public_https(url: str, message: str) -> None:
    with pytest.raises(service.AiProviderError, match=message) as caught:
        service.locate(Settings(), PRESETS["custom"], url)
    assert caught.value.status == 422


def test_a_custom_provider_on_a_public_address() -> None:
    location = service.locate(Settings(), PRESETS["custom"], "https://API.Together.xyz/v1/")
    assert location.base_url == "https://api.together.xyz/v1"
    assert not location.local


def test_a_local_server_must_be_one_the_operator_allows() -> None:
    settings = Settings(ai_local_urls="http://ollama:11434/v1")
    location = service.locate(settings, PRESETS["local"], "http://ollama:11434/v1/")
    assert (location.base_url, location.local) == ("http://ollama:11434/v1", True)
    with pytest.raises(service.AiProviderError, match="http://ollama:11434/v1"):
        service.locate(settings, PRESETS["local"], "http://postgres:5432")
    with pytest.raises(service.AiProviderError, match="none are allowed"):
        service.locate(Settings(), PRESETS["local"], "http://ollama:11434/v1")


# --- the client --------------------------------------------------------------------------

Handler = Any


def client_for(handler: Handler, *, anthropic: bool = False, key: str | None = KEY) -> Any:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    if anthropic:
        return AnthropicClient(http, "https://api.anthropic.com/v1/", key)
    return OpenAICompatibleClient(http, "https://api.openai.com/v1", key)


async def test_openai_compatible_models_and_completion() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "gpt-b"}, {"id": "gpt-a"}, {}]})
        body = json.loads(request.content)
        assert body == {
            "model": "gpt-a",
            "messages": [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Hi"},
            ],
            "max_tokens": 50,
            "temperature": 0.0,
        }
        return httpx.Response(
            200,
            json={
                "model": "gpt-a-2026",
                "choices": [{"message": {"content": "Hello."}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 2},
            },
        )

    client = client_for(handler)
    assert await client.list_models() == ["gpt-a", "gpt-b"]
    answer = await client.complete(
        "gpt-a", [Message("system", "Be brief."), Message("user", "Hi")], max_tokens=50
    )
    assert (answer.text, answer.model, answer.input_tokens, answer.output_tokens) == (
        "Hello.",
        "gpt-a-2026",
        9,
        2,
    )
    assert all(request.headers["authorization"] == f"Bearer {KEY}" for request in seen)


async def test_a_local_server_gets_no_authorization_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": [{"id": "llama3.2"}]})

    assert await client_for(handler, key=None).list_models() == ["llama3.2"]


async def test_anthropic_models_and_messages() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == KEY
        assert request.headers["anthropic-version"] == ANTHROPIC_VERSION
        assert "authorization" not in request.headers
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": "claude-b"}, {"id": "claude-a"}]})
        body = json.loads(request.content)
        assert body["system"] == "Be brief."
        assert body["messages"] == [{"role": "user", "content": "Hi"}]
        return httpx.Response(
            200,
            json={
                "model": "claude-a",
                "content": [{"type": "text", "text": "Hel"}, {"type": "text", "text": "lo."}],
                "usage": {"input_tokens": 7, "output_tokens": 3},
            },
        )

    client = client_for(handler, anthropic=True)
    assert await client.list_models() == ["claude-a", "claude-b"]
    answer = await client.complete(
        "claude-a", [Message("system", "Be brief."), Message("user", "Hi")]
    )
    assert (answer.text, answer.input_tokens, answer.output_tokens) == ("Hello.", 7, 3)


@pytest.mark.parametrize(
    ("status", "code", "text"),
    [
        (401, "auth", "refused the key (HTTP 401)"),
        (429, "rate_limit", "rate-limiting"),
        (503, "unavailable", "HTTP 503"),
        (404, "bad_request", "HTTP 404"),
    ],
)
async def test_errors_are_named_and_never_hold_the_key(status: int, code: str, text: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, json={"error": {"message": f"Incorrect API key provided: {KEY}"}}
        )

    with pytest.raises(LlmError) as caught:
        await client_for(handler).list_models()
    assert caught.value.code == code
    assert text in str(caught.value)
    assert KEY not in str(caught.value)
    assert "[key]" in str(caught.value)


async def test_unreachable_slow_odd_and_huge_answers() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot connect with {KEY}")

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def odd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>")

    def shapeless(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": []})

    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 10))

    cases = [
        (refuse, "unavailable", "Could not reach the provider: ConnectError."),
        (slow, "unavailable", "did not answer in time"),
        (odd, "bad_response", "not JSON"),
        (shapeless, "bad_response", "model list was not understood"),
        (huge, "bad_response", "too large"),
    ]
    for handler, code, text in cases:
        with pytest.raises(LlmError) as caught:
            await client_for(handler).list_models()
        assert caught.value.code == code
        assert text in str(caught.value)
        assert KEY not in str(caught.value)
