"""Webhook URLs, signing and formats, without a database."""

import hashlib
import hmac
import json

import pytest

from nightloom_api.webhooks import service
from nightloom_api.webhooks.service import WebhookError


@pytest.mark.parametrize(
    ("url", "allow_private", "ok"),
    [
        ("https://hooks.slack.com/services/T/B/x", False, True),
        ("  https://example.org/hook  ", False, True),
        ("https://203.0.113.5/hook", False, False),  # TEST-NET: not global
        ("https://8.8.8.8/hook", False, True),
        ("http://example.org/hook", False, False),
        ("http://example.org/hook", True, True),
        ("https://192.168.1.20:5678/webhook", False, False),
        ("https://192.168.1.20:5678/webhook", True, True),
        ("https://localhost/hook", False, False),
        ("https://api.localhost/hook", False, False),
        ("https://box.internal/hook", False, False),
        ("https://nas.lan/hook", False, False),
        ("https://n8n:5678/hook", False, False),
        ("http://n8n:5678/hook", True, True),
        ("https://[fd00::1]/hook", False, False),
        ("https://user@example.org/hook", True, False),
        ("javascript:alert(1)", True, False),
        ("https://exa mple.org/", False, False),
        ("https://example.org/" + "a" * service.URL_MAX_LENGTH, False, False),
    ],
)
def test_urls(url: str, allow_private: bool, ok: bool) -> None:
    if ok:
        assert service.check_url(url, allow_private=allow_private) == url.strip()
    else:
        with pytest.raises(WebhookError):
            service.check_url(url, allow_private=allow_private)


def test_masked_urls_hide_the_path() -> None:
    assert service.masked_url("https://hooks.slack.com/services/T/B/x") == (
        "https://hooks.slack.com/…"
    )
    assert service.masked_url("https://example.org") == "https://example.org/"
    assert service.masked_url("https://example.org/?token=x") == "https://example.org/…"
    assert service.host_of("https://Hooks.Example.org:8443/x") == "hooks.example.org"


def test_signatures_and_secrets() -> None:
    secret = service.new_secret()
    assert secret.startswith("whsec_") and secret != service.new_secret()
    body = b'{"a":1}'
    expected = hmac.new(secret.encode(), b"1700000000." + body, hashlib.sha256).hexdigest()
    assert service.sign(secret, 1700000000, body) == f"v1={expected}"
    assert service.sign(secret, 1700000001, body) != service.sign(secret, 1700000000, body)


def test_formats() -> None:
    payload = {"type": "webhook.test", "text": "Nightloom · Case: hello " + "x" * 3000}
    assert json.loads(service.render("json", payload)) == payload
    assert json.loads(service.render("slack", payload)) == {"text": payload["text"]}
    discord = json.loads(service.render("discord", payload))
    assert list(discord) == ["content"] and len(discord["content"]) == 2000


def test_outcomes() -> None:
    assert service.Outcome(status=204).ok
    assert not service.Outcome(status=301).ok
    assert not service.Outcome(error="timeout").ok
