"""The community Shuttle index: its format, and the copy in this repository."""

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from nightloom_api.shuttle_registry.index import (
    MAX_INDEX_BYTES,
    IndexFileError,
    parse_index,
)
from nightloom_api.shuttle_registry.service import BUILT_IN_PACKAGES
from nightloom_sdk.registry import default_registry

ROOT = Path(__file__).resolve().parents[3]

ENTRY: dict[str, Any] = {
    "name": "example-lookup",
    "package": "nightloom-shuttle-example",
    "version": "1.2.0",
    "summary": "Looks up example.org records for a domain.",
    "homepage": "https://github.com/someone/nightloom-shuttle-example",
    "author": "Someone",
    "license": "Apache-2.0",
    "mode": "passive",
    "accepts": ["domain", "domain"],
    "network": True,
}


def _raw(*entries: dict[str, Any], **top: Any) -> bytes:
    return json.dumps({"format": 1, "shuttles": list(entries), **top}).encode()


def test_parses_entries_sorted_by_name() -> None:
    other = {**ENTRY, "name": "another-lookup", "version": "0.1.0rc1"}
    entries = parse_index(_raw(ENTRY, other))
    assert [entry.name for entry in entries] == ["another-lookup", "example-lookup"]
    assert [t.value for t in entries[1].accepts] == ["domain"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"homepage": "http://example.org"}, "https://"),
        ({"homepage": "https://example.org/a b"}, "https://"),
        ({"name": "Not A Name"}, "name"),
        ({"package": "bad package"}, "package"),
        ({"version": "latest"}, "version"),
        ({"mode": "aggressive"}, "mode"),
        ({"accepts": []}, "accepts"),
        ({"accepts": ["spaceship"]}, "accepts"),
        ({"summary": "x" * 301}, "summary"),
        ({"script": "curl example.org | sh"}, "script"),
    ],
)
def test_refuses_a_bad_entry(change: dict[str, Any], message: str) -> None:
    with pytest.raises(IndexFileError, match=message):
        parse_index(_raw({**ENTRY, **change}))


def test_refuses_the_whole_file() -> None:
    with pytest.raises(IndexFileError, match="not JSON"):
        parse_index(b"{nope")
    with pytest.raises(IndexFileError, match="format"):
        parse_index(json.dumps({"format": 2, "shuttles": []}).encode())
    with pytest.raises(IndexFileError, match="same name"):
        parse_index(_raw(ENTRY, ENTRY))
    with pytest.raises(IndexFileError, match="larger than 1 MB"):
        parse_index(b" " * (MAX_INDEX_BYTES + 1))


def test_the_repository_index_is_valid() -> None:
    entries = parse_index((ROOT / "registry" / "index.json").read_bytes())
    built_in = {shuttle.meta.name for shuttle in default_registry().list()}
    for entry in entries:
        assert entry.name not in built_in, f"{entry.name} is a built-in Shuttle's name"
        assert entry.package not in BUILT_IN_PACKAGES


def test_built_in_packages_match_the_shuttles_folder() -> None:
    names = {
        tomllib.loads(path.read_text())["project"]["name"]
        for path in (ROOT / "shuttles").glob("*/pyproject.toml")
    }
    assert names == BUILT_IN_PACKAGES
