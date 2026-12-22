"""Pushing to OpenCTI without a database: addresses, tokens, and talking to the server."""

import json
import uuid
from collections.abc import Callable

import httpx
import pytest

from nightloom_api.ai.crypto import (
    KeyDecryptionError,
    decrypt_server_key,
    encrypt_misp_key,
    encrypt_server_key,
)
from nightloom_api.opencti import service

SECRET = b"s" * 32
TOKEN = "d7f8a3c2-1b4e-4f6a-9c8d-0e1f2a3b4c5d"
BASE = "https://opencti.example.org"
BUNDLE = json.dumps(
    {"type": "bundle", "id": "bundle--1", "objects": [{"type": "domain-name"}, {"type": "report"}]}
).encode()


@pytest.mark.parametrize(
    ("given", "cleaned"),
    [
        ("https://opencti.example.org/", BASE),
        ("https://OpenCTI.example.org/graphql", BASE),
        ("https://10.0.0.7:8080/graphql/", "https://10.0.0.7:8080"),
    ],
)
def test_urls_are_cleaned(given: str, cleaned: str) -> None:
    assert service.clean_url(given) == cleaned


@pytest.mark.parametrize("url", ["http://opencti.example.org", "https://u:p@x.example.org", ""])
def test_bad_urls_are_refused(url: str) -> None:
    with pytest.raises(service.MispError):
        service.clean_url(url)


def test_tokens() -> None:
    assert service.clean_key(f" {TOKEN} ") == TOKEN
    for token in ("", "a b"):
        with pytest.raises(service.MispError, match="OpenCTI API token"):
            service.clean_key(token)


def test_tokens_are_bound_to_their_kind_and_server() -> None:
    server = uuid.uuid4()
    nonce, ciphertext = encrypt_server_key(SECRET, "opencti", server, TOKEN)
    assert decrypt_server_key(SECRET, "opencti", server, nonce, ciphertext) == TOKEN
    with pytest.raises(KeyDecryptionError):
        decrypt_server_key(SECRET, "misp", server, nonce, ciphertext)
    with pytest.raises(KeyDecryptionError):
        decrypt_server_key(SECRET, "opencti", uuid.uuid4(), nonce, ciphertext)
    # MISP keys written before keep decrypting.
    nonce, ciphertext = encrypt_misp_key(SECRET, server, TOKEN)
    assert decrypt_server_key(SECRET, "misp", server, nonce, ciphertext) == TOKEN


def test_pseudonyms_differ_from_misp_pushes() -> None:
    server, case = uuid.uuid4(), uuid.uuid4()
    first = service.pseudonym_secret(SECRET, server, case)
    assert first == service.pseudonym_secret(SECRET, server, case)
    from nightloom_api.misp import service as misp

    assert first != misp.pseudonym_secret(SECRET, server, case)


Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_the_bundle_is_uploaded_to_the_file_import() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"data": {"uploadImport": {"id": "import/global/x.json", "name": "x.json"}}}
        )

    async with client(handler) as http:
        uploaded = await service.send_bundle(http, BASE, TOKEN, "x.stix.json", BUNDLE)
    assert uploaded == service.Uploaded(file_id="import/global/x.json", objects=2)
    (request,) = seen
    assert request.url == f"{BASE}/graphql"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["apollo-require-preflight"] == "true"
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.content
    assert b'"variables.file"' in body and b"uploadImport" in body
    assert b'filename="x.stix.json"' in body and BUNDLE in body


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx.Response(401), "unauthorized"),
        (httpx.Response(403), "forbidden"),
        (httpx.Response(502), "http_502"),
        (httpx.Response(200, text="<html>"), "not_opencti"),
        (
            httpx.Response(200, json={"errors": [{"extensions": {"code": "FORBIDDEN_ACCESS"}}]}),
            "forbidden",
        ),
        (
            httpx.Response(200, json={"errors": [{"extensions": {"code": "AUTH_REQUIRED"}}]}),
            "unauthorized",
        ),
        (httpx.Response(200, json={"errors": [{"message": "odd"}]}), "refused"),
        (httpx.Response(200, json={"data": {"uploadImport": None}}), "not_opencti"),
    ],
)
async def test_refusals_become_reasons(answer: httpx.Response, reason: str) -> None:
    async with client(lambda request: answer) as http:
        with pytest.raises(service.PushFailedError) as caught:
            await service.send_bundle(http, BASE, TOKEN, "x.stix.json", BUNDLE)
    assert caught.value.reason == reason


async def test_network_errors_become_reasons() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with client(handler) as http:
        with pytest.raises(service.PushFailedError) as caught:
            await service.send_bundle(http, BASE, TOKEN, "x.stix.json", BUNDLE)
    assert caught.value.reason == "connect"


def test_links() -> None:
    assert service.imports_link(BASE) == f"{BASE}/dashboard/data/import"
