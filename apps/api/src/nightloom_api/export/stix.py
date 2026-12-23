"""The STIX 2.1 export: a case as one STIX bundle, streamed.

Each entity becomes the STIX object that means the same thing, where there
is one (``domain-name``, ``ipv4-addr``, ``url``, ``email-addr``,
``autonomous-system``, ``x509-certificate``, ``software``, ``user-account``,
``identity``, ``location``), and a ``nightloom-entity`` object otherwise, a
new SCO type defined by the bundle's own ``extension-definition``. A redacted
entity is always a ``nightloom-entity`` with ``redacted: true``: a STIX
object with the value ``[redacted]`` would claim something false.

Relationships become ``relationship`` objects whose ``relationship_type`` is
the Nightloom type in lower case with hyphens (``RESOLVES_TO`` →
``resolves-to``). A ``report`` named after the case lists every object.

What STIX has no property for travels in the Nightloom extension
(``extension_type: property-extension``): the entity's key and type,
first/last seen, observation count, sources, confidence, Admiralty rating,
note and properties. Standard properties are filled where STIX has them.

IDs are deterministic, so exporting a case twice gives the same IDs and other
tools merge rather than duplicate: SCOs follow STIX 2.1's rule (UUIDv5 in
the STIX namespace over the ID-contributing properties); everything else is
a UUIDv5 of the Nightloom key in Nightloom's own namespace. A redacted
entity's key is a pseudonym that differs in every export, and so does its ID.
"""

import ipaddress
import json
import re
import uuid
from collections.abc import AsyncIterable, AsyncIterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from nightloom_api.export.redaction import ExportEntity, ExportRelationship
from nightloom_api.graph.repository import Provenance
from nightloom_core.entities import EntityType
from nightloom_core.relationships import RelationType

if TYPE_CHECKING:
    from nightloom_api.export.formats import ExportHeader

SPEC_VERSION = "2.1"
MEDIA_TYPE = "application/stix+json;version=2.1"
# STIX 2.1, section 2.9: the namespace of deterministic SCO identifiers.
STIX_NAMESPACE = uuid.UUID("00abedb4-aa42-466c-9c01-fed23315a9b7")
# Nightloom's namespace for the IDs of everything else (fixed: changing it changes every ID).
NIGHTLOOM_NAMESPACE = uuid.UUID("5f0c2c46-8d71-5b3f-9f43-6e1e0a1d7c11")
NIGHTLOOM_IDENTITY_ID = f"identity--{uuid.uuid5(NIGHTLOOM_NAMESPACE, 'nightloom')}"
EXTENSION_ID = f"extension-definition--{uuid.uuid5(NIGHTLOOM_NAMESPACE, 'nightloom-entity/1')}"
ENTITY_TYPE = "nightloom-entity"
SCHEMA_URL = "https://github.com/TheRealNightmare/nightloom/blob/main/docs/architecture/import-export.md#stix-21"
# When Nightloom first published the identity and the extension (fixed, so they stay identical).
DEFINED_AT = "2026-12-19T00:00:00.000Z"
CHUNK_SIZE = 64 * 1024
_HEX64 = re.compile(r"[0-9a-f]{64}")


def stix_timestamp(value: datetime) -> str:
    """RFC 3339 in UTC to the millisecond, as STIX wants for ``created``/``modified``."""
    text = value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")
    return f"{text[:-3]}Z"


def relationship_type(relation: RelationType) -> str:
    """``RESOLVES_TO`` → ``resolves-to``."""
    return relation.value.lower().replace("_", "-")


def _canonical(value: object) -> str:
    # RFC 8785 for the plain strings and integers ID-contributing properties hold.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sco_id(stix_type: str, contributing: dict[str, Any]) -> str:
    return f"{stix_type}--{uuid.uuid5(STIX_NAMESPACE, _canonical(contributing))}"


def nightloom_id(stix_type: str, name: str) -> str:
    return f"{stix_type}--{uuid.uuid5(NIGHTLOOM_NAMESPACE, name)}"


def _nightloom_identity() -> dict[str, Any]:
    return {
        "type": "identity",
        "spec_version": SPEC_VERSION,
        "id": NIGHTLOOM_IDENTITY_ID,
        "created": DEFINED_AT,
        "modified": DEFINED_AT,
        "name": "Nightloom",
        "identity_class": "system",
        "description": "Open-source, self-hosted OSINT graph tool.",
    }


def _extension_definition() -> dict[str, Any]:
    return {
        "type": "extension-definition",
        "spec_version": SPEC_VERSION,
        "id": EXTENSION_ID,
        "created_by_ref": NIGHTLOOM_IDENTITY_ID,
        "created": DEFINED_AT,
        "modified": DEFINED_AT,
        "name": "Nightloom entity",
        "description": (
            "Nightloom's provenance on any object (property-extension: key, entity_type, "
            "first_seen, last_seen, observation_count, sources, confidence, admiralty, note, "
            "properties) and the nightloom-entity SCO (new-sco) for entity types STIX has no "
            "object for, with entity_type, value and redacted."
        ),
        "schema": SCHEMA_URL,
        "version": "1.0.0",
        "extension_types": ["new-sco", "property-extension"],
    }


def _provenance(provenance: Provenance) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "first_seen": stix_timestamp(provenance.first_seen),
        "last_seen": stix_timestamp(provenance.last_seen),
        "observation_count": provenance.observation_count,
        "sources": list(provenance.sources),
        "confidence": float(provenance.max_confidence),
    }
    if provenance.admiralty:
        fields["admiralty"] = provenance.admiralty
    if provenance.note:
        fields["note"] = provenance.note
    return fields


def _json_safe(value: object) -> object:
    if isinstance(value, datetime):
        return stix_timestamp(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)


def _extension(entity: ExportEntity) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "extension_type": "property-extension",
        "key": entity.key,
        "entity_type": entity.type.value,
        **_provenance(entity.provenance),
    }
    if entity.properties:
        fields["properties"] = _json_safe(entity.properties)
    return fields


def _sdo_times(provenance: Provenance) -> dict[str, Any]:
    return {
        "created_by_ref": NIGHTLOOM_IDENTITY_ID,
        "created": stix_timestamp(provenance.first_seen),
        "modified": stix_timestamp(max(provenance.last_seen, provenance.first_seen)),
        "confidence": round(float(provenance.max_confidence) * 100),
    }


def _address_type(value: str) -> str:
    try:
        network = ipaddress.ip_network(value, strict=False)
    except ValueError:
        return "ipv4-addr" if ":" not in value else "ipv6-addr"
    return "ipv6-addr" if network.version == 6 else "ipv4-addr"


def _standard(entity: ExportEntity) -> dict[str, Any] | None:
    """The standard STIX object for ``entity`` (without ``extensions``), or ``None``."""
    props = entity.properties
    value = entity.value
    match entity.type:
        case EntityType.DOMAIN | EntityType.URL | EntityType.EMAIL:
            stix_type = {
                EntityType.DOMAIN: "domain-name",
                EntityType.URL: "url",
                EntityType.EMAIL: "email-addr",
            }[entity.type]
            canonical = entity.key.split(":", 1)[1]
            return {
                "type": stix_type,
                "id": sco_id(stix_type, {"value": canonical}),
                "value": canonical,
            }
        case EntityType.IP_ADDRESS | EntityType.NETBLOCK:
            canonical = entity.key.split(":", 1)[1]
            stix_type = _address_type(canonical)
            return {
                "type": stix_type,
                "id": sco_id(stix_type, {"value": canonical}),
                "value": canonical,
            }
        case EntityType.ASN:
            number = int(entity.key.split(":", 1)[1])
            obj: dict[str, Any] = {
                "type": "autonomous-system",
                "id": sco_id("autonomous-system", {"number": number}),
                "number": number,
            }
            if isinstance(props.get("name"), str):
                obj["name"] = props["name"]
            return obj
        case EntityType.CERTIFICATE:
            fingerprint = entity.key.split(":", 1)[1]
            if not _HEX64.fullmatch(fingerprint):
                return None
            hashes = {"SHA-256": fingerprint}
            contributing: dict[str, Any] = {"hashes": hashes}
            obj = {"type": "x509-certificate", "hashes": hashes}
            if isinstance(props.get("serial_number"), str):
                obj["serial_number"] = props["serial_number"]
                contributing["serial_number"] = props["serial_number"]
            for source, target in (("subject", "subject"), ("issuer", "issuer")):
                if isinstance(props.get(source), str):
                    obj[target] = props[source]
            for source, target in (
                ("not_before", "validity_not_before"),
                ("not_after", "validity_not_after"),
            ):
                if isinstance(props.get(source), datetime):
                    obj[target] = stix_timestamp(props[source])
                elif isinstance(props.get(source), str):
                    obj[target] = props[source]
            if isinstance(props.get("self_signed"), bool):
                obj["is_self_signed"] = props["self_signed"]
            obj["id"] = sco_id("x509-certificate", contributing)
            return obj
        case EntityType.TECHNOLOGY:
            obj = {"type": "software", "name": value}
            contributing = {"name": value}
            if isinstance(props.get("version"), str):
                obj["version"] = props["version"]
                contributing["version"] = props["version"]
            obj["id"] = sco_id("software", contributing)
            return obj
        case EntityType.USERNAME:
            obj = {"type": "user-account", "account_login": value}
            if isinstance(props.get("platform"), str):
                obj["account_type"] = props["platform"].lower()
            obj["id"] = sco_id(
                "user-account", {k: obj[k] for k in ("account_login", "account_type") if k in obj}
            )
            return obj
        case EntityType.SOCIAL_PROFILE:
            obj = {"type": "user-account", "user_id": value}
            if isinstance(props.get("platform"), str):
                obj["account_type"] = props["platform"].lower()
            if isinstance(props.get("display_name"), str):
                obj["display_name"] = props["display_name"]
            obj["id"] = sco_id(
                "user-account", {k: obj[k] for k in ("user_id", "account_type") if k in obj}
            )
            return obj
        case EntityType.ORGANIZATION | EntityType.PERSON:
            return {
                "type": "identity",
                "spec_version": SPEC_VERSION,
                "id": nightloom_id("identity", entity.key),
                **_sdo_times(entity.provenance),
                "name": value,
                "identity_class": (
                    "organization" if entity.type is EntityType.ORGANIZATION else "individual"
                ),
            }
        case EntityType.LOCATION:
            obj = {
                "type": "location",
                "spec_version": SPEC_VERSION,
                "id": nightloom_id("location", entity.key),
                **_sdo_times(entity.provenance),
                "name": value,
            }
            lat, lon = props.get("latitude"), props.get("longitude")
            if isinstance(lat, int | float) and isinstance(lon, int | float):
                obj["latitude"], obj["longitude"] = float(lat), float(lon)
            if isinstance(props.get("country"), str):
                obj["country"] = props["country"]
            # STIX needs a region, a country or a position.
            return obj if "country" in obj or "latitude" in obj else None
        case _:
            return None


def entity_object(entity: ExportEntity) -> dict[str, Any]:
    """The STIX object for one exported entity."""
    standard = None if entity.redacted else _standard(entity)
    if standard is not None:
        sco = "spec_version" not in standard
        obj = {"type": standard.pop("type")}
        if sco:
            obj["spec_version"] = SPEC_VERSION
        obj.update(standard)
        obj["extensions"] = {EXTENSION_ID: _extension(entity)}
        return obj
    fields = _extension(entity)
    fields.pop("extension_type")
    return {
        "type": ENTITY_TYPE,
        "spec_version": SPEC_VERSION,
        "id": nightloom_id(ENTITY_TYPE, entity.key),
        "value": entity.value,
        "redacted": entity.redacted,
        **fields,
        "extensions": {EXTENSION_ID: {"extension_type": "new-sco"}},
    }


def relationship_object(
    relationship: ExportRelationship, source_ref: str, target_ref: str
) -> dict[str, Any]:
    provenance = relationship.provenance
    obj: dict[str, Any] = {
        "type": "relationship",
        "spec_version": SPEC_VERSION,
        "id": nightloom_id("relationship", relationship.id),
        **_sdo_times(provenance),
        "relationship_type": relationship_type(relationship.type),
        "source_ref": source_ref,
        "target_ref": target_ref,
        "start_time": stix_timestamp(provenance.first_seen),
    }
    if provenance.last_seen > provenance.first_seen:
        obj["stop_time"] = stix_timestamp(provenance.last_seen)
    extension: dict[str, Any] = {
        "extension_type": "property-extension",
        "type": relationship.type.value,
        **_provenance(provenance),
    }
    obj["extensions"] = {EXTENSION_ID: extension}
    return obj


def report_object(header: "ExportHeader", refs: list[str]) -> dict[str, Any]:
    exported_at = stix_timestamp(header.exported_at)
    description = (
        f"Nightloom case {header.case_id}, exported by {header.exported_by_label} with "
        f"Nightloom {header.nightloom_version}. Legal basis: {header.legal_basis}. Person "
        f"data: {'included' if header.include_person_data else 'redacted'}."
    )
    return {
        "type": "report",
        "spec_version": SPEC_VERSION,
        "id": nightloom_id("report", f"case:{header.case_id}"),
        "created_by_ref": NIGHTLOOM_IDENTITY_ID,
        "created": exported_at,
        "modified": exported_at,
        "name": header.title,
        "description": description,
        "report_types": ["threat-report"],
        "published": exported_at,
        "object_refs": refs or [NIGHTLOOM_IDENTITY_ID],
    }


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


async def stix_chunks(
    header: "ExportHeader",
    entities: AsyncIterable[ExportEntity],
    relationships: AsyncIterable[ExportRelationship],
) -> AsyncIterator[bytes]:
    """``{"type": "bundle", "id": …, "objects": [...]}``, one object at a time.

    A relationship whose ends are not both in the bundle (the graph changed
    while it was written) is left out. Should two entities map to the same
    STIX object, the first is kept and both keys point to it.
    """
    bundle_id = f"bundle--{uuid.uuid4()}"
    parts: list[str] = [f'{{"type":"bundle","id":"{bundle_id}","objects":[']
    size = 0
    parts.append(_dumps(_nightloom_identity()))
    parts.append("," + _dumps(_extension_definition()))
    refs: list[str] = []
    seen: set[str] = set()
    ids: dict[str, str] = {}

    async for entity in entities:
        obj = entity_object(entity)
        ids[entity.key] = obj["id"]
        if obj["id"] in seen:
            continue
        seen.add(obj["id"])
        refs.append(obj["id"])
        text = "," + _dumps(obj)
        parts.append(text)
        size += len(text)
        if size >= CHUNK_SIZE:
            yield "".join(parts).encode()
            parts, size = [], 0
    async for relationship in relationships:
        source = ids.get(relationship.source_key)
        target = ids.get(relationship.target_key)
        if source is None or target is None:
            continue
        obj = relationship_object(relationship, source, target)
        if obj["id"] in seen:
            continue
        seen.add(obj["id"])
        refs.append(obj["id"])
        text = "," + _dumps(obj)
        parts.append(text)
        size += len(text)
        if size >= CHUNK_SIZE:
            yield "".join(parts).encode()
            parts, size = [], 0
    parts.append("," + _dumps(report_object(header, refs)) + "]}\n")
    yield "".join(parts).encode()


__all__ = [
    "ENTITY_TYPE",
    "EXTENSION_ID",
    "MEDIA_TYPE",
    "NIGHTLOOM_IDENTITY_ID",
    "entity_object",
    "relationship_object",
    "relationship_type",
    "stix_chunks",
    "stix_timestamp",
]
