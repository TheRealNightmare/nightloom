"""Reading STIX bundles for import, without any service."""

import json
from typing import Any

import pytest

from nightloom_api.export.redaction import Redactor
from nightloom_api.export.stix import stix_chunks
from nightloom_api.imports.stix import (
    MAX_ENTITIES,
    BundleError,
    Parsed,
    parse_bundle,
)
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.relationships import RelationType
from test_export_stix_unit import EVERY_TYPE
from test_export_unit import ENTITIES, HEADER, RELATIONSHIPS, aiter, collect, entity, relationship

SECRET = b"k" * 32


async def exported(entities: list[Any], relationships: list[Any], *, person: bool) -> bytes:
    redactor = Redactor(include_person_data=person, secret=SECRET)
    chunks = stix_chunks(
        HEADER,
        aiter([redactor.entity(e) for e in entities]),
        aiter([redactor.relationship(r) for r in relationships]),
    )
    return b"".join(await collect(chunks))


def bundle(*objects: dict[str, Any]) -> bytes:
    return json.dumps({"type": "bundle", "id": "bundle--1", "objects": list(objects)}).encode()


def by_key(parsed: Parsed) -> dict[str, Any]:
    return {e.key: e for e in parsed.entities}


async def test_a_nightloom_export_comes_back_as_it_went_out() -> None:
    data = await exported(EVERY_TYPE, [], person=True)
    parsed = parse_bundle(data, name="case.stix.json", allow_person=True)
    assert {e.key for e in parsed.entities} == {e.key for e in EVERY_TYPE}
    assert parsed.unreadable == 0 and not parsed.skipped and not parsed.truncated
    found = by_key(parsed)
    domain = found["domain:example.org"]
    # Nightloom's own rating, confidence, properties and note come back.
    assert (domain.admiralty, domain.confidence) == ("B2", 0.8)
    assert domain.properties == {"dns_txt": ["v=spf1 -all"]}
    assert domain.note == "Imported from case.stix.json: seen example.org"
    assert found["asn:64500"].properties == {"name": "EXAMPLE-AS"}
    assert found["person:alice example"].person is True
    assert found["domain:example.org"].person is False


async def test_relationships_come_back_with_their_types() -> None:
    data = await exported(ENTITIES, RELATIONSHIPS, person=True)
    parsed = parse_bundle(data, name="b.json", allow_person=True)
    assert {(r.type, r.source_key, r.target_key) for r in parsed.relationships} == {
        (r.type.value, r.source_key, r.target_key) for r in RELATIONSHIPS
    }


async def test_person_data_follows_the_case_and_redacted_entities_are_never_offered() -> None:
    data = await exported(ENTITIES, RELATIONSHIPS, person=True)
    parsed = parse_bundle(data, name="b.json", allow_person=False)
    assert all(not e.person for e in parsed.entities)
    assert parsed.person_skipped == 2
    # Relationships to people left out go too.
    assert [r.type for r in parsed.relationships] == ["HOSTS"]

    redacted = await exported(ENTITIES, RELATIONSHIPS, person=False)
    parsed = parse_bundle(redacted, name="b.json", allow_person=True)
    assert parsed.redacted == 2
    assert {e.key for e in parsed.entities} == {"domain:example.org", "url:https://example.org/a?b"}


def test_another_tools_bundle() -> None:
    data = bundle(
        {
            "type": "domain-name",
            "id": "domain-name--1",
            "value": "Example.ORG",
            "resolves_to_refs": ["ipv4-addr--1"],
        },
        {"type": "ipv4-addr", "id": "ipv4-addr--1", "value": "192.0.2.10"},
        {"type": "ipv4-addr", "id": "ipv4-addr--2", "value": "198.51.100.0/24"},
        {"type": "ipv6-addr", "id": "ipv6-addr--1", "value": "2001:db8::1/128"},
        {"type": "autonomous-system", "id": "autonomous-system--1", "number": 64500},
        {
            "type": "x509-certificate",
            "id": "x509-certificate--1",
            "hashes": {"SHA-256": "AB" * 32},
            "subject": "CN=example.org",
        },
        {"type": "software", "id": "software--1", "name": "nginx", "version": "1.27"},
        {
            "type": "identity",
            "id": "identity--1",
            "name": "Example Ltd",
            "identity_class": "organization",
            "confidence": 90,
        },
        {"type": "identity", "id": "identity--2", "name": "A system", "identity_class": "system"},
        {
            "type": "indicator",
            "id": "indicator--1",
            "name": "Phishing site",
            "pattern_type": "stix",
            "confidence": 70,
            "pattern": "[url:value = 'https://examp1e.org/login'] OR "
            "[domain-name:value = 'examp1e.org'] OR [file:hashes.MD5 = 'abc']",
        },
        {"type": "indicator", "id": "indicator--2", "pattern_type": "yara", "pattern": "rule x {}"},
        {"type": "malware", "id": "malware--1", "name": "Kit", "is_family": True},
        {"type": "campaign", "id": "campaign--1", "name": "Spring"},
        {
            "type": "relationship",
            "id": "relationship--1",
            "relationship_type": "uses",
            "source_ref": "identity--1",
            "target_ref": "software--1",
        },
        {
            "type": "relationship",
            "id": "relationship--2",
            "relationship_type": "owns",
            "source_ref": "identity--1",
            "target_ref": "domain-name--1",
        },
        {
            "type": "relationship",
            "id": "relationship--3",
            "relationship_type": "indicates",
            "source_ref": "indicator--1",
            "target_ref": "malware--1",
        },
        {"type": "email-addr", "id": "email-addr--1", "value": "alice@example.net"},
        {"type": "ipv4-addr", "id": "ipv4-addr--3", "value": "not an address"},
    )
    parsed = parse_bundle(data, name="opencti.json", allow_person=False)
    found = by_key(parsed)
    assert set(found) == {
        "domain:example.org",
        "ip_address:192.0.2.10",
        "netblock:198.51.100.0/24",
        "ip_address:2001:db8::1",
        "asn:64500",
        "certificate:" + "ab" * 32,
        "technology:nginx",
        "organization:example ltd",
        "url:https://examp1e.org/login",
        "domain:examp1e.org",
    }
    # Another tool's rating cannot be judged; its confidence is kept.
    organization = found["organization:example ltd"]
    assert (organization.admiralty, organization.confidence) == ("F6", 0.9)
    assert found["technology:nginx"].properties == {"version": "1.27"}
    assert found["certificate:" + "ab" * 32].properties == {"subject": "CN=example.org"}
    phishing = found["url:https://examp1e.org/login"]
    assert phishing.confidence == 0.7
    assert phishing.note == "Imported from opencti.json: From the indicator “Phishing site”"
    assert dict(parsed.skipped) == {"campaign": 1, "identity": 1, "malware": 1}
    assert parsed.person_skipped == 1
    # The yara indicator and the bad address.
    assert parsed.unreadable == 2
    relationships = {(r.type, r.source_key, r.target_key): r for r in parsed.relationships}
    assert set(relationships) == {
        ("RESOLVES_TO", "domain:example.org", "ip_address:192.0.2.10"),
        ("OWNS", "organization:example ltd", "domain:example.org"),
        ("RELATED_TO", "organization:example ltd", "technology:nginx"),
    }
    uses = relationships[("RELATED_TO", "organization:example ltd", "technology:nginx")]
    assert uses.note == "Imported from opencti.json: STIX relationship “uses”"


def test_stix_20_observed_data() -> None:
    data = bundle(
        {
            "type": "observed-data",
            "id": "observed-data--1",
            "objects": {
                "0": {"type": "domain-name", "value": "example.com"},
                "1": {"type": "ipv4-addr", "value": "192.0.2.20"},
            },
        }
    )
    parsed = parse_bundle(data, name="old.json", allow_person=True)
    assert {e.key for e in parsed.entities} == {"domain:example.com", "ip_address:192.0.2.20"}


def test_the_same_value_twice_is_one_entity() -> None:
    data = bundle(
        {"type": "domain-name", "id": "domain-name--1", "value": "example.org"},
        {
            "type": "indicator",
            "id": "indicator--1",
            "pattern": "[domain-name:value = 'EXAMPLE.org']",
        },
    )
    (only,) = parse_bundle(data, name="b.json", allow_person=True).entities
    assert only.stix_ids == ["domain-name--1", "indicator--1"]


def test_at_most_a_thousand_entities() -> None:
    objects = [
        {"type": "domain-name", "id": f"domain-name--{i}", "value": f"host{i}.example.org"}
        for i in range(MAX_ENTITIES + 5)
    ]
    parsed = parse_bundle(bundle(*objects), name="b.json", allow_person=True)
    assert len(parsed.entities) == MAX_ENTITIES and parsed.truncated


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"not json", "This file is not JSON."),
        (b"[]", "This is not a STIX bundle"),
        (b'{"type": "report"}', "This is not a STIX bundle"),
        (b'{"type": "bundle"}', "This STIX bundle has no list of objects."),
    ],
)
def test_what_is_not_a_bundle(data: bytes, message: str) -> None:
    with pytest.raises(BundleError, match=message):
        parse_bundle(data, name="x.json", allow_person=True)


def test_relationships_that_the_allow_list_refuses_become_related_to() -> None:
    domain = entity(EntityType.DOMAIN, "domain:example.org", "example.org")
    organization = entity(EntityType.ORGANIZATION, "organization:x", "X", Sensitivity.ORGANIZATION)
    assert relationship(RelationType.REGISTERED_BY, domain, organization)  # the fixture works
    data = bundle(
        {"type": "domain-name", "id": "domain-name--1", "value": "example.org"},
        {"type": "domain-name", "id": "domain-name--2", "value": "example.com"},
        {
            "type": "relationship",
            "id": "relationship--1",
            "relationship_type": "owns",
            "source_ref": "domain-name--1",
            "target_ref": "domain-name--2",
        },
    )
    (link,) = parse_bundle(data, name="b.json", allow_person=True).relationships
    assert (
        link.type == "RELATED_TO" and link.note == "Imported from b.json: STIX relationship “owns”"
    )
