"""Pushing to MISP without a database: addresses, keys, and talking to the server."""

import json
import ssl
import uuid
from collections.abc import Callable

import httpx
import pytest

from nightloom_api.ai.crypto import KeyDecryptionError, decrypt_misp_key, encrypt_misp_key
from nightloom_api.misp import service

SECRET = b"s" * 32
KEY = "abcdefghijklmnopqrstuvwxyz0123456789ABCD"
BASE = "https://misp.example.org"
EVENT_UUID = "5f0c7c2a-6d2b-4f6e-9a51-0d8f3b1c2a10"
BODY = json.dumps(
    {"Event": {"uuid": EVENT_UUID, "info": "Case", "Attribute": [{"value": "a"}, {"value": "b"}]}}
).encode()


@pytest.mark.parametrize(
    ("given", "cleaned"),
    [
        ("https://misp.example.org/", BASE),
        ("  https://MISP.example.org:8443  ", "https://misp.example.org:8443"),
        ("https://10.0.0.5/misp/", "https://10.0.0.5/misp"),
    ],
)
def test_urls_are_cleaned(given: str, cleaned: str) -> None:
    assert service.clean_url(given) == cleaned


@pytest.mark.parametrize(
    "url",
    [
        "http://misp.example.org",
        "https://user:pass@misp.example.org",
        "https://misp.example.org/?key=1",
        "https://misp.example.org/#x",
        "https://",
        "ftp://misp.example.org",
        "https://misp.example.org/a b",
        "",
    ],
)
def test_bad_urls_are_refused(url: str) -> None:
    with pytest.raises(service.MispError):
        service.clean_url(url)


def test_names_and_keys() -> None:
    assert service.clean_name("  Team \n MISP ") == "Team MISP"
    for name in ("", "   ", "x" * 61, "bad\x00name"):
        with pytest.raises(service.MispError):
            service.clean_name(name)
    assert service.clean_key(f" {KEY} ") == KEY
    for key in ("", "has space", "x" * 201):
        with pytest.raises(service.MispError):
            service.clean_key(key)


def test_keys_are_bound_to_their_server() -> None:
    server, other = uuid.uuid4(), uuid.uuid4()
    nonce, ciphertext = encrypt_misp_key(SECRET, server, KEY)
    assert KEY.encode() not in ciphertext
    assert decrypt_misp_key(SECRET, server, nonce, ciphertext) == KEY
    with pytest.raises(KeyDecryptionError):
        decrypt_misp_key(SECRET, other, nonce, ciphertext)
    with pytest.raises(KeyDecryptionError):
        decrypt_misp_key(b"t" * 32, server, nonce, ciphertext)


def test_pseudonyms_are_stable_per_case_and_server() -> None:
    server, case = uuid.uuid4(), uuid.uuid4()
    first = service.pseudonym_secret(SECRET, server, case)
    assert first == service.pseudonym_secret(SECRET, server, case)
    assert first != service.pseudonym_secret(SECRET, uuid.uuid4(), case)
    assert first != service.pseudonym_secret(SECRET, server, uuid.uuid4())


def test_links_and_hosts() -> None:
    assert service.event_link(BASE, "42") == f"{BASE}/events/view/42"
    assert service.event_link(BASE, None) is None
    assert service.host_of("https://misp.example.org:8443/misp") == "misp.example.org"


Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_a_new_event_is_added() -> None:
    seen: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.method == "GET":
            return httpx.Response(404, json={"message": "Invalid event"})
        assert json.loads(request.content)["Event"]["uuid"] == EVENT_UUID
        return httpx.Response(200, json={"Event": {"id": "17", "uuid": EVENT_UUID}})

    async with client(handler) as http:
        pushed = await service.send_event(http, BASE, KEY, BODY)
    assert pushed == service.Pushed("added", EVENT_UUID, "17", 2)
    assert seen == [
        ("GET", f"/events/view/{EVENT_UUID}", KEY),
        ("POST", "/events/add", KEY),
    ]


async def test_an_earlier_event_is_edited() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"Event": {"id": 17}})

    async with client(handler) as http:
        pushed = await service.send_event(http, BASE, KEY, BODY)
    assert (pushed.action, pushed.misp_event_id) == ("updated", "17")
    assert paths[-1] == f"/events/edit/{EVENT_UUID}"


@pytest.mark.parametrize(
    ("view", "write", "reason"),
    [
        (401, 200, "http_401"),
        (404, 403, "http_403"),
        (404, 500, "http_500"),
    ],
)
async def test_refusals_become_reasons(view: int, write: int, reason: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(view if request.method == "GET" else write, json={})

    async with client(handler) as http:
        with pytest.raises(service.PushFailedError) as caught:
            await service.send_event(http, BASE, KEY, BODY)
    assert caught.value.reason == reason


async def test_an_answer_that_is_not_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(404)
        return httpx.Response(200, text="<html>login</html>")

    async with client(handler) as http:
        with pytest.raises(service.PushFailedError) as caught:
            await service.send_event(http, BASE, KEY, BODY)
    assert caught.value.reason == "invalid_response"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (httpx.ConnectTimeout("slow"), "timeout"),
        (httpx.ConnectError("refused"), "connect"),
        (httpx.RemoteProtocolError("odd"), "network"),
    ],
)
async def test_network_errors_become_reasons(error: Exception, reason: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    async with client(handler) as http:
        with pytest.raises(service.PushFailedError) as caught:
            await service.send_event(http, BASE, KEY, BODY)
    assert caught.value.reason == reason


async def test_tls_errors_are_named() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        try:
            raise ssl.SSLCertVerificationError("self-signed certificate")
        except ssl.SSLError as cause:
            raise httpx.ConnectError("handshake failed") from cause

    async with client(handler) as http:
        with pytest.raises(service.PushFailedError) as caught:
            await service.send_event(http, BASE, KEY, BODY)
    assert caught.value.reason == "tls"
