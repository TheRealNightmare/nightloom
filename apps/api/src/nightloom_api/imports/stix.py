"""Reading a STIX 2.x bundle into entities and relationships to review.

Nothing here touches the graph: :func:`parse_bundle` returns what a bundle
holds in Nightloom's terms, and what it left out and why. The member then
ticks what to add (see :mod:`nightloom_api.imports.service`).

What becomes an entity:

- an object Nightloom exported (it carries Nightloom's extension): its own
  entity type, value, properties, confidence and Admiralty rating;
- a standard object: ``domain-name``, ``ipv4-addr`` / ``ipv6-addr`` (an
  address, or a netblock when it is a CIDR), ``url``, ``email-addr``,
  ``autonomous-system``, ``x509-certificate`` with a SHA-256 hash,
  ``software``, ``user-account`` (a username, or a social profile when its
  ``user_id`` is a web address), ``identity`` (an organization, or a person
  for ``individual``) and ``location`` with a name;
- an ``indicator`` with a STIX pattern: every ``type:value = '…'``
  comparison on one of those types (``[domain-name:value = 'x.example']``);
- the objects inside a STIX 2.0 ``observed-data``.

Every value goes through the same normalization and checks as one typed in
by hand. Person-related ones are offered only where the case allows person
entities. Redacted entities (``nightloom-entity`` with ``redacted: true``)
are never offered: their value is ``[redacted]``.

Relationships: a ``relationship`` whose two ends became entities, as the
Nightloom type it was exported as or whose name matches one
(``resolves-to`` → ``RESOLVES_TO``) when the pair of types allows it, and
``RELATED_TO`` (noting the STIX type) otherwise; and a ``domain-name``'s
``resolves_to_refs``.
"""

import ipaddress
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from nightloom_api.export.stix import EXTENSION_ID, NIGHTLOOM_IDENTITY_ID
from nightloom_core.entities import EntityType, Sensitivity, build_entity, sensitivity_of
from nightloom_core.normalize import NormalizationError
from nightloom_core.provenance import NOTE_MAX_LENGTH
from nightloom_core.relationships import RelationType, is_allowed

MAX_BUNDLE_BYTES = 10 * 1024 * 1024
MAX_OBJECTS = 50_000
MAX_ENTITIES = 1000
MAX_RELATIONSHIPS = 3000
# Without a Nightloom rating: the other tool's reliability cannot be judged (F)
# and neither can the information (6); its confidence if it gave one.
OTHER_RELIABILITY = "F"
OTHER_CREDIBILITY = 6
DEFAULT_CONFIDENCE = 0.5
_ADMIRALTY = re.compile(r"^[A-F][1-6]$")
# One comparison of a STIX pattern: [domain-name:value = 'example.org'].
_COMPARISON = re.compile(
    r"(domain-name|ipv4-addr|ipv6-addr|url|email-addr|autonomous-system)"
    r":(value|number)\s*=\s*(?:'((?:\\.|[^'\\])*)'|(\d+))"
)


class BundleError(ValueError):
    """The upload is not a STIX bundle Nightloom can read (the message is safe to show)."""


@dataclass
class Candidate:
    """An entity found in the bundle (JSON-ready, so it can be stored as it is)."""

    key: str
    type: str
    value: str
    properties: dict[str, Any]
    confidence: float
    admiralty: str
    note: str | None
    stix_ids: list[str]
    person: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "type": self.type,
            "value": self.value,
            "properties": self.properties,
            "confidence": self.confidence,
            "admiralty": self.admiralty,
            "note": self.note,
            "stix_ids": self.stix_ids,
            "person": self.person,
        }


@dataclass
class Link:
    type: str
    source_key: str
    target_key: str
    confidence: float
    admiralty: str
    note: str | None

    def as_json(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "source_key": self.source_key,
            "target_key": self.target_key,
            "confidence": self.confidence,
            "admiralty": self.admiralty,
            "note": self.note,
        }


@dataclass
class Parsed:
    entities: list[Candidate] = field(default_factory=list)
    relationships: list[Link] = field(default_factory=list)
    # STIX type → how many objects of it were left out (not something Nightloom keeps).
    skipped: Counter[str] = field(default_factory=Counter)
    # Values that could not be read as their type (bad address, odd pattern...).
    unreadable: int = 0
    person_skipped: int = 0
    redacted: int = 0
    truncated: bool = False


def _note(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = " ".join(str(text).split())
    return cleaned[:NOTE_MAX_LENGTH] or None


def _confidence(value: object) -> float | None:
    """STIX confidence (0 to 100) as 0 to 1, or None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not 0 <= value <= 100:
        return None
    return round(float(value) / 100, 4)


@dataclass(frozen=True)
class _Raw:
    """One entity as read, before normalization."""

    type: EntityType
    value: str
    properties: dict[str, Any] = field(default_factory=dict)
    confidence: float | None = None
    admiralty: str | None = None
    note: str | None = None


def _nightloom(obj: dict[str, Any]) -> _Raw | None:
    """An object Nightloom exported, read from its extension."""
    if obj.get("type") == "nightloom-entity":
        fields: dict[str, Any] = obj
    else:
        extension = (obj.get("extensions") or {}).get(EXTENSION_ID)
        if not isinstance(extension, dict) or "entity_type" not in extension:
            return None
        fields = extension
    try:
        entity_type = EntityType(fields["entity_type"])
    except (KeyError, ValueError):
        return None
    key = fields.get("key")
    value = obj.get("value")
    if value is None:
        value = obj.get("name") or obj.get("account_login") or obj.get("user_id")
    if value is None and isinstance(key, str) and ":" in key:
        value = key.split(":", 1)[1]
    if obj.get("type") == "autonomous-system":
        value = str(obj.get("number", value))
    if not isinstance(value, str | int):
        return None
    properties = fields.get("properties")
    confidence = fields.get("confidence")
    admiralty = fields.get("admiralty")
    return _Raw(
        type=entity_type,
        value=str(value),
        properties=properties if isinstance(properties, dict) else {},
        confidence=float(confidence)
        if isinstance(confidence, int | float) and 0 <= confidence <= 1
        else None,
        admiralty=admiralty if isinstance(admiralty, str) and _ADMIRALTY.match(admiralty) else None,
        note=fields.get("note") if isinstance(fields.get("note"), str) else None,
    )


def _address(value: str) -> tuple[EntityType, str]:
    """An address, or a netblock for a CIDR wider than one address (``/32`` is an address)."""
    try:
        network = ipaddress.ip_network(value, strict=False)
    except ValueError:
        return EntityType.IP_ADDRESS, value
    if network.prefixlen == network.max_prefixlen:
        return EntityType.IP_ADDRESS, value.split("/", 1)[0]
    return EntityType.NETBLOCK, value


def _standard(obj: dict[str, Any]) -> list[_Raw] | None:
    """The entities a standard STIX object stands for; None when it is not one Nightloom keeps."""
    kind = obj.get("type")
    confidence = _confidence(obj.get("confidence"))
    value = obj.get("value")
    match kind:
        case "domain-name" | "url" | "email-addr" if isinstance(value, str):
            entity_type = {
                "domain-name": EntityType.DOMAIN,
                "url": EntityType.URL,
                "email-addr": EntityType.EMAIL,
            }[kind]
            return [_Raw(entity_type, value, confidence=confidence)]
        case "ipv4-addr" | "ipv6-addr" if isinstance(value, str):
            address_type, address = _address(value)
            return [_Raw(address_type, address, confidence=confidence)]
        case "autonomous-system" if isinstance(obj.get("number"), int):
            props = {"name": obj["name"]} if isinstance(obj.get("name"), str) else {}
            return [_Raw(EntityType.ASN, str(obj["number"]), props, confidence)]
        case "x509-certificate":
            hashes = obj.get("hashes") or {}
            sha = next(
                (v for k, v in hashes.items() if k.upper().replace("-", "") == "SHA256"), None
            )
            if not isinstance(sha, str):
                return []
            props = {
                target: obj[source]
                for source, target in (
                    ("subject", "subject"),
                    ("issuer", "issuer"),
                    ("serial_number", "serial_number"),
                    ("validity_not_before", "not_before"),
                    ("validity_not_after", "not_after"),
                    ("is_self_signed", "self_signed"),
                )
                if source in obj
            }
            return [_Raw(EntityType.CERTIFICATE, sha, props, confidence)]
        case "software" if isinstance(obj.get("name"), str):
            props = {"version": obj["version"]} if isinstance(obj.get("version"), str) else {}
            return [_Raw(EntityType.TECHNOLOGY, obj["name"], props, confidence)]
        case "user-account":
            platform = obj.get("account_type")
            user_id = obj.get("user_id")
            if isinstance(user_id, str) and user_id.startswith(("https://", "http://")):
                props = {}
                if isinstance(platform, str):
                    props["platform"] = platform
                if isinstance(obj.get("display_name"), str):
                    props["display_name"] = obj["display_name"]
                return [_Raw(EntityType.SOCIAL_PROFILE, user_id, props, confidence)]
            login = obj.get("account_login") or user_id
            if not isinstance(login, str):
                return []
            props = {"platform": platform} if isinstance(platform, str) else {}
            return [_Raw(EntityType.USERNAME, login, props, confidence)]
        case "identity" if isinstance(obj.get("name"), str):
            identity_class = obj.get("identity_class")
            if identity_class == "organization":
                return [_Raw(EntityType.ORGANIZATION, obj["name"], confidence=confidence)]
            if identity_class == "individual":
                return [_Raw(EntityType.PERSON, obj["name"], confidence=confidence)]
            return None
        case "location" if isinstance(obj.get("name"), str):
            props = {key: obj[key] for key in ("latitude", "longitude", "country") if key in obj}
            return [_Raw(EntityType.LOCATION, obj["name"], props, confidence)]
        case "indicator":
            return _indicator(obj, confidence)
        case _:
            return None


def _indicator(obj: dict[str, Any], confidence: float | None) -> list[_Raw]:
    pattern = obj.get("pattern")
    if obj.get("pattern_type", "stix") != "stix" or not isinstance(pattern, str):
        return []
    name = obj.get("name")
    note = f"From the indicator “{name}”" if isinstance(name, str) else "From an indicator"
    found: list[_Raw] = []
    for kind, prop, quoted, number in _COMPARISON.findall(pattern):
        value = number if prop == "number" else re.sub(r"\\(.)", r"\1", quoted)
        if kind == "autonomous-system":
            found.append(_Raw(EntityType.ASN, value, confidence=confidence, note=note))
            continue
        standard = _standard({"type": kind, "value": value})
        found += [_Raw(r.type, r.value, confidence=confidence, note=note) for r in standard or []]
    return found


def _relation(
    obj: dict[str, Any], source: EntityType, target: EntityType
) -> tuple[RelationType, str | None]:
    """The Nightloom relationship for a STIX ``relationship`` between two entity types."""
    extension = (obj.get("extensions") or {}).get(EXTENSION_ID) or {}
    stix_type = str(obj.get("relationship_type") or "related-to")
    for name in (str(extension.get("type")), stix_type.upper().replace("-", "_")):
        try:
            relation = RelationType(name)
        except ValueError:
            continue
        if relation is not RelationType.RELATED_TO and is_allowed(relation, source, target):
            return relation, _note(extension.get("note"))
    return RelationType.RELATED_TO, _note(f"STIX relationship “{stix_type}”")


def parse_bundle(data: bytes, *, name: str, allow_person: bool) -> Parsed:
    """Read a bundle (raises :class:`BundleError` when it is not one)."""
    try:
        bundle = json.loads(data)
    except (ValueError, UnicodeDecodeError) as error:
        raise BundleError("This file is not JSON.") from error
    if not isinstance(bundle, dict) or bundle.get("type") != "bundle":
        raise BundleError("This is not a STIX bundle: it has no “type”: “bundle”.")
    objects = bundle.get("objects")
    if not isinstance(objects, list):
        raise BundleError("This STIX bundle has no list of objects.")
    if len(objects) > MAX_OBJECTS:
        raise BundleError(f"A bundle can hold at most {MAX_OBJECTS:,} objects to import.")

    parsed = Parsed()
    found: dict[str, Candidate] = {}
    # STIX ID → the keys of the entities it became.
    keys_of: dict[str, list[str]] = {}
    imported = f"Imported from {name}"

    def add(stix_id: str, raw: _Raw) -> None:
        if sensitivity_of(raw.type) == Sensitivity.PERSON and not allow_person:
            parsed.person_skipped += 1
            return
        try:
            try:
                entity = build_entity(raw.type, raw.value, raw.properties or None)
            except ValidationError:
                entity = build_entity(raw.type, raw.value)
        except (NormalizationError, ValidationError):
            parsed.unreadable += 1
            return
        keys_of.setdefault(stix_id, []).append(entity.key)
        existing = found.get(entity.key)
        if existing is not None:
            if stix_id not in existing.stix_ids:
                existing.stix_ids.append(stix_id)
            return
        if len(found) >= MAX_ENTITIES:
            parsed.truncated = True
            return
        properties = (
            entity.properties.model_dump(mode="json", exclude_none=True)
            if entity.properties
            else {}
        )
        note = f"{imported}: {raw.note}" if raw.note else imported
        found[entity.key] = Candidate(
            key=entity.key,
            type=entity.entity_type.value,
            value=entity.value,
            properties=properties,
            confidence=raw.confidence if raw.confidence is not None else DEFAULT_CONFIDENCE,
            admiralty=raw.admiralty or f"{OTHER_RELIABILITY}{OTHER_CREDIBILITY}",
            note=_note(note),
            stix_ids=[stix_id],
            person=entity.sensitivity == Sensitivity.PERSON,
        )

    def read(obj: dict[str, Any], stix_id: str) -> None:
        kind = obj.get("type")
        if not isinstance(kind, str):
            return
        if kind == "nightloom-entity" and obj.get("redacted") is True:
            parsed.redacted += 1
            return
        nightloom = _nightloom(obj)
        if nightloom is not None:
            add(stix_id, nightloom)
            return
        if kind == "observed-data" and isinstance(obj.get("objects"), dict):
            # STIX 2.0: the observed objects are inside, under local IDs.
            for local, inner in obj["objects"].items():
                if isinstance(inner, dict):
                    read(inner, f"{stix_id}#{local}")
            return
        if stix_id == NIGHTLOOM_IDENTITY_ID:
            return  # Nightloom itself, the creator of an export
        raws = _standard(obj)
        if raws is None:
            if kind not in {
                "relationship",
                "report",
                "extension-definition",
                "marking-definition",
                "bundle",
            }:
                parsed.skipped[kind] += 1
            return
        if not raws and kind in {"indicator", "x509-certificate", "user-account"}:
            parsed.unreadable += 1
        for raw in raws:
            add(stix_id, raw)

    by_id: dict[str, dict[str, Any]] = {}
    for obj in objects:
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
            continue
        by_id[obj["id"]] = obj
        read(obj, obj["id"])

    links: dict[tuple[str, str, str], Link] = {}

    def link(
        relation: RelationType, source: str, target: str, note: str | None, obj: dict[str, Any]
    ) -> None:
        if source == target or (relation.value, source, target) in links:
            return
        if len(links) >= MAX_RELATIONSHIPS:
            parsed.truncated = True
            return
        extension = (obj.get("extensions") or {}).get(EXTENSION_ID) or {}
        confidence = extension.get("confidence")
        if not isinstance(confidence, int | float) or not 0 <= confidence <= 1:
            confidence = _confidence(obj.get("confidence"))
        admiralty = extension.get("admiralty")
        links[(relation.value, source, target)] = Link(
            type=relation.value,
            source_key=source,
            target_key=target,
            confidence=confidence if confidence is not None else DEFAULT_CONFIDENCE,
            admiralty=admiralty
            if isinstance(admiralty, str) and _ADMIRALTY.match(admiralty)
            else f"{OTHER_RELIABILITY}{OTHER_CREDIBILITY}",
            note=_note(f"{imported}: {note}" if note else imported),
        )

    for stix_id, obj in by_id.items():
        if obj.get("type") == "relationship":
            sources = keys_of.get(str(obj.get("source_ref")), [])
            targets = keys_of.get(str(obj.get("target_ref")), [])
            if not sources or not targets:
                continue
            for source in sources:
                for target in targets:
                    relation, note = (
                        _relation(
                            obj, EntityType(found[source].type), EntityType(found[target].type)
                        )
                        if source in found and target in found
                        else (None, None)
                    )
                    if relation is not None:
                        link(relation, source, target, note, obj)
        elif obj.get("type") == "domain-name" and isinstance(obj.get("resolves_to_refs"), list):
            for source in keys_of.get(stix_id, []):
                for ref in obj["resolves_to_refs"]:
                    for target in keys_of.get(str(ref), []):
                        if target in found and is_allowed(
                            RelationType.RESOLVES_TO,
                            EntityType(found[source].type),
                            EntityType(found[target].type),
                        ):
                            link(RelationType.RESOLVES_TO, source, target, None, obj)

    parsed.entities = list(found.values())
    parsed.relationships = list(links.values())
    return parsed


__all__ = [
    "MAX_BUNDLE_BYTES",
    "MAX_ENTITIES",
    "MAX_RELATIONSHIPS",
    "BundleError",
    "Candidate",
    "Link",
    "Parsed",
    "parse_bundle",
]
