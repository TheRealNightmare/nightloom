"""The MISP event export, without any service."""

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from export_checks import validate_misp
from nightloom_api.export import misp
from nightloom_api.export.formats import EXTENSIONS, MEDIA_TYPES, WRITERS, ExportFormat
from nightloom_api.export.redaction import Redactor
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.relationships import RelationType
from test_export_stix_unit import EVERY_TYPE
from test_export_unit import (
    DOMAIN,
    EMAIL,
    ENTITIES,
    HEADER,
    PERSON,
    RELATIONSHIPS,
    URL,
    aiter,
    assert_no_person_data,
    collect,
    entity,
    relationship,
)

SECRET = b"k" * 32


async def export(
    entities: Sequence[Any],
    relationships: Sequence[Any] = (),
    *,
    include_person_data: bool = True,
    secret: bytes = SECRET,
) -> bytes:
    redactor = Redactor(include_person_data=include_person_data, secret=secret)
    chunks = misp.misp_chunks(
        HEADER,
        aiter([redactor.entity(e) for e in entities]),
        aiter([redactor.relationship(r) for r in relationships]),
    )
    return b"".join(await collect(chunks))


def by_value(event: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["value"]: item for item in event["Attribute"]}


def report(event: dict[str, Any]) -> str:
    reports = event["EventReport"]
    assert len(reports) == 1
    content: str = reports[0]["content"]
    return content


def test_misp_is_an_export_format() -> None:
    assert WRITERS[ExportFormat.MISP] is misp.misp_chunks
    assert EXTENSIONS[ExportFormat.MISP] == "misp.json"
    assert MEDIA_TYPES[ExportFormat.MISP] == "application/json"


async def test_every_entity_type_becomes_a_valid_attribute() -> None:
    assert {e.type for e in EVERY_TYPE} == set(EntityType)
    event = validate_misp(await export(EVERY_TYPE))
    shapes = {item["value"]: (item["type"], item["category"]) for item in event["Attribute"]}
    fingerprint = "ab" * 32
    assert shapes == {
        "example.org": ("domain", "Network activity"),
        "https://example.org/a?b": ("url", "Network activity"),
        "192.0.2.10": ("ip-dst", "Network activity"),
        "2001:db8::1": ("ip-dst", "Network activity"),
        "192.0.2.0/24": ("ip-dst", "Network activity"),
        "64500": ("AS", "Network activity"),
        fingerprint: ("x509-fingerprint-sha256", "Network activity"),
        "192.0.2.10|443": ("ip-dst|port", "Network activity"),
        "nginx": ("text", "Other"),
        "Example Ltd": ("text", "Other"),
        "alice@example.net": ("email", "Social network"),
        "alice": ("github-username", "Social network"),
        "Alice Example": ("full-name", "Person"),
        "+442079460958": ("phone-number", "Person"),
        "https://github.com/alice": ("text", "Social network"),
        "Dhaka": ("text", "Other"),
        "Somewhere": ("text", "Other"),
        "0x" + "a" * 40: ("text", "Financial fraud"),
        "report": ("text", "Other"),
        "cd" * 32: ("sha256", "External analysis"),
        "ExampleShop": ("text", "Other"),
        "-123456": ("favicon-mmh3", "Network activity"),
        "github.com/example/site": ("github-repository", "Social network"),
        f"github.com/example/site@{'e' * 40}/.env#L3": ("text", "Other"),
    }
    attributes = by_value(event)
    assert attributes["192.0.2.10|443"]["comment"].startswith("Nightloom port / service (TCP)")
    assert attributes["nginx"]["comment"].startswith("Nightloom technology (version 1.27)")
    assert attributes["64500"]["comment"].startswith("Nightloom ASN (EXAMPLE-AS)")
    assert (
        "Stripe live secret key"
        in attributes[f"github.com/example/site@{'e' * 40}/.env#L3"]["comment"]
    )


async def test_event_and_attribute_fields() -> None:
    event = validate_misp(await export(ENTITIES, RELATIONSHIPS))
    assert event["info"] == HEADER.title
    assert event["date"] == "2026-11-01"
    assert event["distribution"] == "0"
    assert event["published"] is False
    assert event["threat_level_id"] == "4"
    assert event["Tag"] == [{"name": "tlp:amber"}]
    assert "Orgc" not in event
    domain = by_value(event)["example.org"]
    assert domain == {
        "uuid": misp.misp_uuid("attribute:domain:example.org"),
        "type": "domain",
        "category": "Network activity",
        "value": "example.org",
        "to_ids": False,
        "distribution": "5",
        "comment": (
            "Nightloom domain · confidence 0.80 · from manual, shuttle:dns@1.0.0 · seen example.org"
        ),
        "timestamp": str(int(datetime(2026, 11, 1, 12, tzinfo=UTC).timestamp())),
        "first_seen": "2026-11-01T12:00:00.000000+00:00",
        "last_seen": "2026-11-01T12:00:00.000000+00:00",
        "disable_correlation": False,
        "Tag": [
            {"name": 'admiralty-scale:source-reliability="b"'},
            {"name": 'admiralty-scale:information-credibility="2"'},
        ],
    }


async def test_relationships_are_listed_in_the_report() -> None:
    event = validate_misp(await export(ENTITIES, RELATIONSHIPS))
    ids = {item["value"]: item["uuid"] for item in event["Attribute"]}
    content = report(event)
    assert content.startswith(f"# {HEADER.title}\n")
    assert "3 relationships, by type:" in content
    assert f"- @[attribute]({ids['example.org']}) hosts @[attribute]({ids[URL.value]})" in content
    assert "### Has email (1)" in content
    assert "### Account of (1)" in content
    assert "Person data: redacted." in content  # what the header says


async def test_redacted_export_holds_no_person_data() -> None:
    data = await export(ENTITIES, RELATIONSHIPS, include_person_data=False)
    assert_no_person_data(data)
    event = validate_misp(data)
    redacted = [item for item in event["Attribute"] if item["value"].startswith("redacted:")]
    assert len(redacted) == 2
    for item in redacted:
        assert item["type"] == "text"
        assert item["category"] == "Other"
        assert item["disable_correlation"] is True
        assert "person data redacted" in item["comment"]
        assert "seen" not in item["comment"]  # the note is dropped
    # Relationships still connect to the redacted attributes.
    assert all(f"@[attribute]({item['uuid']})" in report(event) for item in redacted)


async def test_uuids_are_stable_and_redacted_ones_differ_between_exports() -> None:
    first = validate_misp(await export(ENTITIES, include_person_data=False))
    second = validate_misp(await export(ENTITIES, include_person_data=False, secret=b"x" * 32))
    assert first["uuid"] == second["uuid"] == misp.misp_uuid(f"event:{HEADER.case_id}")
    one = {item["value"]: item["uuid"] for item in first["Attribute"]}
    two = {item["value"]: item["uuid"] for item in second["Attribute"]}
    assert one["example.org"] == two["example.org"]
    redacted_one = {u for v, u in one.items() if v.startswith("redacted:")}
    redacted_two = {u for v, u in two.items() if v.startswith("redacted:")}
    assert len(redacted_one) == 2 and not redacted_one & redacted_two


async def test_same_type_and_value_become_one_attribute() -> None:
    first = entity(
        EntityType.USERNAME, "username:alice", "alice", Sensitivity.PERSON, platform="GitHub"
    )
    second = entity(
        EntityType.USERNAME, "username:alice-gh", "alice", Sensitivity.PERSON, platform="github"
    )
    event = validate_misp(
        await export(
            [DOMAIN, first, second],
            [
                relationship(RelationType.RELATED_TO, DOMAIN, first),
                relationship(RelationType.RELATED_TO, DOMAIN, second),
            ],
        )
    )
    assert [item["value"] for item in event["Attribute"]] == ["example.org", "alice"]
    assert "1 relationships, by type:" in report(event)


async def test_dangling_relationships_and_an_empty_case() -> None:
    event = validate_misp(await export([DOMAIN], [relationship(RelationType.HOSTS, DOMAIN, URL)]))
    assert "## Relationships\n\nNone." in report(event)
    empty = validate_misp(await export([]))
    assert empty["Attribute"] == []


async def test_large_exports_are_streamed_in_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(misp, "CHUNK_SIZE", 200)
    domains = [
        entity(EntityType.DOMAIN, f"domain:host{n}.example.org", f"host{n}.example.org")
        for n in range(50)
    ]
    redactor = Redactor(include_person_data=True, secret=SECRET)
    chunks = await collect(
        misp.misp_chunks(
            HEADER,
            aiter([redactor.entity(e) for e in domains]),
            aiter(
                [redactor.relationship(relationship(RelationType.HOSTS, d, URL)) for d in domains]
            ),
        )
    )
    assert len(chunks) > 10
    event = validate_misp(b"".join(chunks))
    assert len(event["Attribute"]) == 50


def test_shapes_of_services_wallets_and_odd_values() -> None:
    redactor = Redactor(include_person_data=True, secret=SECRET)

    def shaped(type_: EntityType, key: str, value: str, **props: Any) -> misp.Shape:
        return misp.shape(redactor.entity(entity(type_, key, value, **props)))

    assert shaped(EntityType.SERVICE, "service:[2001:db8::1]:53/udp", "[2001:db8::1]:53/udp") == (
        misp.Shape("ip-dst|port", "Network activity", "2001:db8::1|53", "UDP")
    )
    assert shaped(EntityType.CRYPTO_WALLET, "crypto_wallet:btc:bc1qxyz", "bc1qxyz") == misp.Shape(
        "btc", "Financial fraud", "bc1qxyz"
    )
    # A certificate key that is not a SHA-256 fingerprint, or an image without one, is text.
    assert shaped(EntityType.CERTIFICATE, "certificate:abc", "abc").type == "text"
    assert shaped(EntityType.IMAGE, "image:photo", "photo").type == "text"
    assert shaped(EntityType.REPOSITORY, "repository:gitlab.com/a/b", "gitlab.com/a/b") == (
        misp.Shape("text", "Social network", "gitlab.com/a/b")
    )


def test_admiralty_tags_and_long_notes() -> None:
    assert misp.admiralty_tags("F6") == [
        {"name": 'admiralty-scale:source-reliability="f"'},
        {"name": 'admiralty-scale:information-credibility="6"'},
    ]
    assert misp.admiralty_tags(None) == []
    assert misp.admiralty_tags("G7") == []
    assert misp.relation_label(RelationType.RESOLVES_TO) == "resolves to"
    long = entity(EntityType.DOMAIN, "domain:example.org", "example.org")
    record = Redactor(include_person_data=True, secret=SECRET).entity(long)
    noted = replace(record, provenance=replace(record.provenance, note="x" * 5000))
    comment = misp.attribute(noted)["comment"]
    assert comment.endswith("…") and len(comment) < 1100


async def test_output_is_one_json_document() -> None:
    data = await export([DOMAIN, EMAIL, PERSON])
    assert data.endswith(b"}}\n")
    assert list(json.loads(data)["Event"]) == [
        "uuid",
        "info",
        "date",
        "threat_level_id",
        "analysis",
        "distribution",
        "published",
        "timestamp",
        "Tag",
        "Attribute",
        "EventReport",
    ]
