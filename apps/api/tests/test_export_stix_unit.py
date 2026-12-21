"""The STIX 2.1 export, without any service."""

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from export_checks import validate_stix
from nightloom_api.export import stix
from nightloom_api.export.formats import EXTENSIONS, MEDIA_TYPES, WRITERS, ExportFormat
from nightloom_api.export.redaction import Redactor
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.relationships import RelationType
from test_export_unit import (
    DOMAIN,
    EMAIL,
    ENTITIES,
    HEADER,
    PERSON,
    RELATIONSHIPS,
    SEEN,
    URL,
    aiter,
    assert_no_person_data,
    collect,
    entity,
    exported,
    relationship,
)

SECRET = b"k" * 32
FINGERPRINT = "ab" * 32
WALLET = "0x" + "a" * 40
EVERY_TYPE = [
    DOMAIN,
    URL,
    entity(EntityType.IP_ADDRESS, "ip_address:192.0.2.10", "192.0.2.10"),
    entity(EntityType.IP_ADDRESS, "ip_address:2001:db8::1", "2001:db8::1"),
    entity(EntityType.NETBLOCK, "netblock:192.0.2.0/24", "192.0.2.0/24"),
    entity(EntityType.ASN, "asn:64500", "AS64500", name="EXAMPLE-AS"),
    entity(
        EntityType.CERTIFICATE,
        f"certificate:{FINGERPRINT}",
        FINGERPRINT,
        subject="CN=example.org",
        issuer="CN=Example CA",
        serial_number="0a1b",
        not_before=SEEN,
        not_after=SEEN + timedelta(days=90),
        self_signed=False,
    ),
    entity(EntityType.SERVICE, "service:192.0.2.10:443/tcp", "192.0.2.10:443/tcp"),
    entity(EntityType.TECHNOLOGY, "technology:nginx", "nginx", version="1.27"),
    entity(
        EntityType.ORGANIZATION, "organization:example ltd", "Example Ltd", Sensitivity.ORGANIZATION
    ),
    EMAIL,
    entity(EntityType.USERNAME, "username:alice", "alice", Sensitivity.PERSON, platform="GitHub"),
    PERSON,
    entity(EntityType.PHONE, "phone:+442079460958", "+442079460958", Sensitivity.PERSON),
    entity(
        EntityType.SOCIAL_PROFILE,
        "social_profile:https://github.com/alice",
        "https://github.com/alice",
        Sensitivity.PERSON,
        platform="GitHub",
        display_name="Alice Example",
    ),
    entity(EntityType.LOCATION, "location:dhaka", "Dhaka", Sensitivity.PERSON, country="BD"),
    entity(EntityType.LOCATION, "location:somewhere", "Somewhere", Sensitivity.PERSON),
    entity(EntityType.CRYPTO_WALLET, f"crypto_wallet:eth:{WALLET}", WALLET),
    entity(EntityType.DOCUMENT, "document:report", "report"),
    entity(EntityType.IMAGE, "image:" + "cd" * 32, "cd" * 32, Sensitivity.PERSON),
    entity(EntityType.BREACH, "breach:exampleshop", "ExampleShop", title="ExampleShop"),
    entity(EntityType.FAVICON, "favicon:-123456", "-123456"),
    entity(
        EntityType.REPOSITORY,
        "repository:github.com/example/site",
        "github.com/example/site",
        Sensitivity.ORGANIZATION,
    ),
    entity(
        EntityType.SECRET_EXPOSURE,
        f"secret_exposure:github.com/example/site@{'e' * 40}/.env#L3",
        f"github.com/example/site@{'e' * 40}/.env#L3",
        Sensitivity.ORGANIZATION,
        kind="Stripe live secret key",
    ),
]


def by_key(bundle: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each exported object by its Nightloom key."""
    found: dict[str, dict[str, Any]] = {}
    for obj in bundle["objects"]:
        if obj["type"] == stix.ENTITY_TYPE:
            found[obj["key"]] = obj
        elif stix.EXTENSION_ID in obj.get("extensions", {}):
            key = obj["extensions"][stix.EXTENSION_ID].get("key")
            if key:
                found[key] = obj
    return found


async def export(
    entities: list[Any], relationships: Sequence[Any] = (), *, include_person_data: bool = True
) -> bytes:
    redactor = Redactor(include_person_data=include_person_data, secret=SECRET)
    chunks = stix.stix_chunks(
        HEADER,
        aiter([redactor.entity(e) for e in entities]),
        aiter([redactor.relationship(r) for r in relationships]),
    )
    return b"".join(await collect(chunks))


def test_stix_is_an_export_format() -> None:
    assert WRITERS[ExportFormat.STIX] is stix.stix_chunks
    assert EXTENSIONS[ExportFormat.STIX] == "stix.json"
    assert MEDIA_TYPES[ExportFormat.STIX] == "application/stix+json;version=2.1"


def test_timestamps_and_relationship_types() -> None:
    assert stix.stix_timestamp(datetime(2026, 11, 1, 12, 0, 0, 123456, tzinfo=UTC)) == (
        "2026-11-01T12:00:00.123Z"
    )
    assert stix.relationship_type(RelationType.RESOLVES_TO) == "resolves-to"
    assert stix.relationship_type(RelationType.HAS_MX) == "has-mx"


async def test_every_entity_type_exports_as_valid_stix() -> None:
    assert {e.type for e in EVERY_TYPE} == set(EntityType)
    bundle = validate_stix(await export(EVERY_TYPE))
    objects = by_key(bundle)
    assert len(objects) == len(EVERY_TYPE)
    types = {key: obj["type"] for key, obj in objects.items()}
    assert types == {
        "domain:example.org": "domain-name",
        "url:https://example.org/a?b": "url",
        "ip_address:192.0.2.10": "ipv4-addr",
        "ip_address:2001:db8::1": "ipv6-addr",
        "netblock:192.0.2.0/24": "ipv4-addr",
        "asn:64500": "autonomous-system",
        f"certificate:{FINGERPRINT}": "x509-certificate",
        "service:192.0.2.10:443/tcp": "nightloom-entity",
        "technology:nginx": "software",
        "organization:example ltd": "identity",
        "email:alice@example.net": "email-addr",
        "username:alice": "user-account",
        "person:alice example": "identity",
        "phone:+442079460958": "nightloom-entity",
        "social_profile:https://github.com/alice": "user-account",
        "location:dhaka": "location",
        "location:somewhere": "nightloom-entity",
        f"crypto_wallet:eth:{WALLET}": "nightloom-entity",
        "document:report": "nightloom-entity",
        "image:" + "cd" * 32: "nightloom-entity",
        "breach:exampleshop": "nightloom-entity",
        "favicon:-123456": "nightloom-entity",
        "repository:github.com/example/site": "nightloom-entity",
        f"secret_exposure:github.com/example/site@{'e' * 40}/.env#L3": "nightloom-entity",
    }
    asn = objects["asn:64500"]
    assert asn["number"] == 64500 and asn["name"] == "EXAMPLE-AS"
    cert = objects[f"certificate:{FINGERPRINT}"]
    assert cert["hashes"] == {"SHA-256": FINGERPRINT}
    assert cert["serial_number"] == "0a1b" and cert["is_self_signed"] is False
    assert cert["validity_not_before"] == "2026-11-01T12:00:00.000Z"
    assert objects["technology:nginx"]["version"] == "1.27"
    assert objects["organization:example ltd"]["identity_class"] == "organization"
    assert objects["person:alice example"]["identity_class"] == "individual"
    assert objects["username:alice"] == {
        **objects["username:alice"],
        "account_login": "alice",
        "account_type": "github",
    }
    assert objects["social_profile:https://github.com/alice"]["user_id"] == (
        "https://github.com/alice"
    )
    assert objects["location:dhaka"]["country"] == "BD"
    wallet = objects[f"crypto_wallet:eth:{WALLET}"]
    assert wallet["entity_type"] == "crypto_wallet" and wallet["value"] == WALLET
    assert wallet["redacted"] is False
    assert wallet["extensions"] == {stix.EXTENSION_ID: {"extension_type": "new-sco"}}

    # Provenance travels in the extension.
    extension = objects["domain:example.org"]["extensions"][stix.EXTENSION_ID]
    assert extension == {
        "extension_type": "property-extension",
        "key": "domain:example.org",
        "entity_type": "domain",
        "first_seen": "2026-11-01T12:00:00.000Z",
        "last_seen": "2026-11-01T12:00:00.000Z",
        "observation_count": 1,
        "sources": ["manual", "shuttle:dns@1.0.0"],
        "confidence": 0.8,
        "admiralty": "B2",
        "note": "seen example.org",
        "properties": {"dns_txt": ["v=spf1 -all"]},
    }
    assert objects["organization:example ltd"]["confidence"] == 80


async def test_ids_are_deterministic_and_follow_stix_for_scos() -> None:
    first = by_key(json.loads(await export(EVERY_TYPE)))
    second = by_key(json.loads(await export(EVERY_TYPE)))
    assert {k: o["id"] for k, o in first.items()} == {k: o["id"] for k, o in second.items()}
    # STIX 2.1, section 2.9: UUIDv5 over the ID-contributing properties.
    namespace = uuid.UUID("00abedb4-aa42-466c-9c01-fed23315a9b7")
    assert first["domain:example.org"]["id"] == (
        f"domain-name--{uuid.uuid5(namespace, '{"value":"example.org"}')}"
    )


async def test_relationships_report_and_dangling_ends() -> None:
    gone = entity(EntityType.DOMAIN, "domain:gone.example", "gone.example")
    dangling = relationship(RelationType.HAS_SUBDOMAIN, DOMAIN, gone)
    bundle = validate_stix(await export(ENTITIES, [*RELATIONSHIPS, dangling]))
    objects = by_key(bundle)
    relationships = [o for o in bundle["objects"] if o["type"] == "relationship"]
    assert len(relationships) == 3
    hosts = next(r for r in relationships if r["relationship_type"] == "hosts")
    assert hosts["source_ref"] == objects["domain:example.org"]["id"]
    assert hosts["target_ref"] == objects["url:https://example.org/a?b"]["id"]
    assert hosts["start_time"] == "2026-11-01T12:00:00.000Z" and "stop_time" not in hosts
    assert hosts["extensions"][stix.EXTENSION_ID]["type"] == "HOSTS"
    assert hosts["extensions"][stix.EXTENSION_ID]["note"] == "home page"

    report = next(o for o in bundle["objects"] if o["type"] == "report")
    assert report["name"] == HEADER.title
    assert set(report["object_refs"]) == {o["id"] for o in objects.values()} | {
        r["id"] for r in relationships
    }
    assert "Person data: redacted." in report["description"]
    assert [o["type"] for o in bundle["objects"][:2]] == ["identity", "extension-definition"]


async def test_an_empty_case_is_still_a_valid_bundle() -> None:
    bundle = validate_stix(await export([]))
    report = next(o for o in bundle["objects"] if o["type"] == "report")
    assert report["object_refs"] == [stix.NIGHTLOOM_IDENTITY_ID]


async def test_redacted_entities_are_nightloom_entities_without_person_data() -> None:
    data = await export(ENTITIES, RELATIONSHIPS, include_person_data=False)
    assert_no_person_data(data)
    bundle = validate_stix(data)
    redacted = [o for o in bundle["objects"] if o.get("redacted") is True]
    assert sorted(o["entity_type"] for o in redacted) == ["email", "person"]
    assert all(o["type"] == "nightloom-entity" for o in redacted)
    assert all(o["value"] == "[redacted]" and o["key"].startswith("redacted:") for o in redacted)
    # Relationships still connect to them.
    targets = {r["target_ref"] for r in bundle["objects"] if r["type"] == "relationship"}
    assert {o["id"] for o in redacted} <= targets


async def test_the_bundle_comes_in_chunks(monkeypatch: Any) -> None:
    monkeypatch.setattr(stix, "CHUNK_SIZE", 200)
    chunks = await collect(
        WRITERS[ExportFormat.STIX](
            HEADER,
            aiter(
                [Redactor(include_person_data=True, secret=SECRET).entity(e) for e in EVERY_TYPE]
            ),
            aiter([]),
        )
    )
    assert len(chunks) > 3
    validate_stix(b"".join(chunks))


def test_exported_list_helper_still_matches() -> None:
    entities, relationships = exported(Redactor(include_person_data=True, secret=SECRET))
    assert len(entities) == 4 and len(relationships) == 3
