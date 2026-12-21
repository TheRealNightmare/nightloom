"""The MISP export: a case as one MISP event (MISP core format), streamed.

Each entity becomes one attribute of the MISP type that means the same thing
(``domain``, ``ip-dst``, ``url``, ``email``, ``AS``,
``x509-fingerprint-sha256``, ``ip-dst|port``, ``favicon-mmh3``, ``btc``,
``full-name``, ``phone-number``, ``github-username``, ``github-repository``,
``sha256``), and a ``text`` attribute otherwise. Every attribute has
``to_ids: false``: Nightloom's findings are observations to look at, not
detection rules, and must not reach a firewall or an IDS by themselves.

The comment says what Nightloom knows about the entity (its type, confidence,
sources and note); the Admiralty rating becomes MISP's own
``admiralty-scale`` tags. First and last seen are the attribute's
``first_seen`` and ``last_seen``.

MISP links attributes to each other only through objects, so relationships
travel in an event report: Markdown that MISP shows with links to the
attributes (``@[attribute](<uuid>)``). STIX keeps them structured.

A redacted entity is a ``text`` attribute whose value is its pseudonymous key,
with correlation turned off: an attribute with the value ``[redacted]`` would
correlate every redacted entity with every other.

UUIDs are deterministic (UUIDv5 in Nightloom's namespace), so importing a
second export of the same case updates the event instead of adding another.
A redacted entity's key differs in every export, and so does its UUID. The
event is shared with the importing organisation only (``distribution: 0``),
not published, and tagged ``tlp:amber``; MISP assigns the importing
organisation as its creator.
"""

import ipaddress
import json
import uuid
from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from nightloom_api.export.redaction import ExportEntity, ExportRelationship
from nightloom_api.export.stix import NIGHTLOOM_NAMESPACE
from nightloom_api.report.analysis import TYPE_NAMES
from nightloom_core.entities import EntityType
from nightloom_core.relationships import RelationType

if TYPE_CHECKING:
    from nightloom_api.export.formats import ExportHeader

MEDIA_TYPE = "application/json"
CHUNK_SIZE = 64 * 1024
# MISP's sharing levels: the event stays with the importing organisation;
# attributes and the report inherit it.
EVENT_DISTRIBUTION = "0"
INHERIT_DISTRIBUTION = "5"
THREAT_LEVEL_UNDEFINED = "4"
ANALYSIS_ONGOING = "1"
EVENT_TAGS = ("tlp:amber",)
NOTE_LIMIT = 1000
_HEX64 = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class Shape:
    """An entity as MISP sees it: type, category, value and anything worth adding."""

    type: str
    category: str
    value: str
    detail: str | None = None


def _canonical(entity: ExportEntity) -> str:
    return entity.key.split(":", 1)[1]


def _service(value: str) -> Shape | None:
    address, _, protocol = value.rpartition("/")
    host, _, port = address.rpartition(":")
    if not port.isdigit() or not host:
        return None
    host = host.removeprefix("[").removesuffix("]")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return Shape("hostname|port", "Network activity", f"{host}|{port}", protocol.upper())
    return Shape("ip-dst|port", "Network activity", f"{host}|{port}", protocol.upper())


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and set(value) <= _HEX64


def shape(entity: ExportEntity) -> Shape:
    """The MISP type, category and value for one exported entity."""
    if entity.redacted:
        return Shape("text", "Other", entity.key, "person data redacted")
    props = entity.properties
    value = entity.value
    match entity.type:
        case EntityType.DOMAIN | EntityType.URL:
            return Shape(entity.type.value, "Network activity", _canonical(entity))
        case EntityType.IP_ADDRESS | EntityType.NETBLOCK:
            return Shape("ip-dst", "Network activity", _canonical(entity))
        case EntityType.EMAIL:
            return Shape("email", "Social network", _canonical(entity))
        case EntityType.ASN:
            name = props.get("name")
            holder = name if isinstance(name, str) else None
            return Shape("AS", "Network activity", _canonical(entity), holder)
        case EntityType.CERTIFICATE if _is_sha256(_canonical(entity)):
            subject = props.get("subject")
            return Shape(
                "x509-fingerprint-sha256",
                "Network activity",
                _canonical(entity),
                subject if isinstance(subject, str) else None,
            )
        case EntityType.SERVICE:
            found = _service(_canonical(entity))
            if found is not None:
                return found
        case EntityType.FAVICON:
            return Shape("favicon-mmh3", "Network activity", _canonical(entity))
        case EntityType.CRYPTO_WALLET:
            chain, _, address = _canonical(entity).partition(":")
            if chain == "btc":
                return Shape("btc", "Financial fraud", address)
            return Shape("text", "Financial fraud", address, f"{chain.upper()} address")
        case EntityType.PERSON:
            return Shape("full-name", "Person", value)
        case EntityType.PHONE:
            return Shape("phone-number", "Person", _canonical(entity))
        case EntityType.USERNAME:
            platform = props.get("platform")
            if isinstance(platform, str) and platform.lower() == "github":
                return Shape("github-username", "Social network", value)
            return Shape(
                "text", "Social network", value, platform if isinstance(platform, str) else None
            )
        case EntityType.SOCIAL_PROFILE:
            platform = props.get("platform")
            return Shape(
                "text", "Social network", value, platform if isinstance(platform, str) else None
            )
        case EntityType.REPOSITORY:
            if value.lower().startswith("github.com/"):
                return Shape("github-repository", "Social network", value)
            return Shape("text", "Social network", value)
        case EntityType.IMAGE if _is_sha256(value):
            return Shape("sha256", "External analysis", value)
        case EntityType.TECHNOLOGY:
            version = props.get("version")
            return Shape(
                "text", "Other", value, f"version {version}" if isinstance(version, str) else None
            )
        case EntityType.SECRET_EXPOSURE:
            kind = props.get("kind")
            return Shape("text", "Other", value, kind if isinstance(kind, str) else None)
        case EntityType.BREACH:
            when = props.get("breach_date")
            return Shape("text", "Other", value, f"breach of {when}" if when else None)
        case EntityType.LOCATION:
            country = props.get("country")
            return Shape("text", "Other", value, country if isinstance(country, str) else None)
        case _:
            pass
    return Shape("text", "Other", value)


def misp_time(value: datetime) -> str:
    """ISO 8601 in UTC with microseconds, as MISP writes ``first_seen``/``last_seen``."""
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def epoch(value: datetime) -> str:
    return str(int(value.timestamp()))


def misp_uuid(name: str) -> str:
    return str(uuid.uuid5(NIGHTLOOM_NAMESPACE, f"misp:{name}"))


def admiralty_tags(rating: str | None) -> list[dict[str, str]]:
    """``B2`` → MISP's admiralty-scale tags for source reliability and credibility."""
    if not rating or len(rating) != 2 or rating[0] not in "ABCDEF" or rating[1] not in "123456":
        return []
    return [
        {"name": f'admiralty-scale:source-reliability="{rating[0].lower()}"'},
        {"name": f'admiralty-scale:information-credibility="{rating[1]}"'},
    ]


def _comment(entity: ExportEntity, found: Shape) -> str:
    provenance = entity.provenance
    name = TYPE_NAMES[entity.type][0]
    # "Domain" → "domain", but "ASN", "URL" and "IP address" keep their capitals.
    if len(name) > 1 and name[1].islower():
        name = name[0].lower() + name[1:]
    parts = [f"Nightloom {name}"]
    if found.detail:
        parts[0] += f" ({found.detail})"
    parts.append(f"confidence {float(provenance.max_confidence):.2f}")
    if provenance.sources:
        parts.append("from " + ", ".join(provenance.sources))
    if provenance.note:
        note = provenance.note
        parts.append(note if len(note) <= NOTE_LIMIT else note[: NOTE_LIMIT - 1] + "…")
    return " · ".join(parts)


def attribute(entity: ExportEntity, found: Shape | None = None) -> dict[str, Any]:
    """The MISP attribute for one exported entity."""
    found = found or shape(entity)
    provenance = entity.provenance
    first = provenance.first_seen
    last = max(provenance.last_seen, first)
    obj: dict[str, Any] = {
        "uuid": misp_uuid(f"attribute:{entity.key}"),
        "type": found.type,
        "category": found.category,
        "value": found.value,
        "to_ids": False,
        "distribution": INHERIT_DISTRIBUTION,
        "comment": _comment(entity, found),
        "timestamp": epoch(last),
        "first_seen": misp_time(first),
        "last_seen": misp_time(last),
        "disable_correlation": entity.redacted,
    }
    tags = admiralty_tags(provenance.admiralty)
    if tags:
        obj["Tag"] = tags
    return obj


def relation_label(relation: RelationType) -> str:
    """``RESOLVES_TO`` → ``resolves to``."""
    return relation.value.lower().replace("_", " ")


def _report_intro(header: "ExportHeader", entities: int, relationships: int) -> list[str]:
    person = "included" if header.include_person_data else "redacted"
    return [
        f"# {header.title}",
        "",
        f"Exported from Nightloom {header.nightloom_version} by {header.exported_by_label} "
        f"on {header.exported_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC. Legal basis: "
        f"{header.legal_basis}. Person data: {person}.",
        "",
        f"{entities} entities became attributes of this event. Nightloom does not mark any of "
        "them for IDS: they are observations, not detection rules.",
        "",
        "## Relationships",
        "",
        "None." if relationships == 0 else f"{relationships} relationships, by type:",
    ]


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _event_head(header: "ExportHeader") -> str:
    event = {
        "uuid": misp_uuid(f"event:{header.case_id}"),
        "info": header.title,
        "date": header.exported_at.astimezone(UTC).date().isoformat(),
        "threat_level_id": THREAT_LEVEL_UNDEFINED,
        "analysis": ANALYSIS_ONGOING,
        "distribution": EVENT_DISTRIBUTION,
        "published": False,
        "timestamp": epoch(header.exported_at),
        "Tag": [{"name": tag} for tag in EVENT_TAGS],
    }
    # The event object stays open: attributes and the report follow.
    return '{"Event":' + _dumps(event)[:-1]


async def misp_chunks(
    header: "ExportHeader",
    entities: AsyncIterable[ExportEntity],
    relationships: AsyncIterable[ExportRelationship],
) -> AsyncIterator[bytes]:
    """``{"Event": {..., "Attribute": [...], "EventReport": [...]}}``, streamed.

    Two entities that map to the same MISP type and value become one
    attribute (MISP refuses duplicates in an event). A relationship whose ends
    are not both exported is left out.
    """
    parts: list[str] = [_event_head(header), ',"Attribute":[']
    size = 0
    ids: dict[str, str] = {}
    seen: dict[tuple[str, str], str] = {}

    async for entity in entities:
        found = shape(entity)
        existing = seen.get((found.type, found.value))
        if existing is not None:
            ids[entity.key] = existing
            continue
        obj = attribute(entity, found)
        seen[(found.type, found.value)] = obj["uuid"]
        ids[entity.key] = obj["uuid"]
        text = ("," if len(seen) > 1 else "") + _dumps(obj)
        parts.append(text)
        size += len(text)
        if size >= CHUNK_SIZE:
            yield "".join(parts).encode()
            parts, size = [], 0

    by_type: dict[RelationType, list[str]] = {}
    pairs: set[tuple[str, RelationType, str]] = set()
    async for relationship in relationships:
        source = ids.get(relationship.source_key)
        target = ids.get(relationship.target_key)
        if source is None or target is None or (source, relationship.type, target) in pairs:
            continue
        pairs.add((source, relationship.type, target))
        by_type.setdefault(relationship.type, []).append(
            f"- @[attribute]({source}) {relation_label(relationship.type)} @[attribute]({target})"
        )

    lines = _report_intro(header, len(seen), len(pairs))
    for relation in sorted(by_type, key=lambda r: r.value):
        lines += ["", f"### {relation_label(relation).capitalize()} ({len(by_type[relation])})", ""]
        lines += by_type[relation]
    report = {
        "uuid": misp_uuid(f"report:{header.case_id}"),
        "name": f"Nightloom case export: {header.title}",
        "distribution": INHERIT_DISTRIBUTION,
        "timestamp": epoch(header.exported_at),
    }
    parts.append('],"EventReport":[' + _dumps(report)[:-1] + ',"content":"')
    for line in lines:
        parts.append(_dumps(line + "\n")[1:-1])
        size += len(line)
        if size >= CHUNK_SIZE:
            yield "".join(parts).encode()
            parts, size = [], 0
    parts.append('"}]}}\n')
    yield "".join(parts).encode()


__all__ = [
    "MEDIA_TYPE",
    "Shape",
    "admiralty_tags",
    "attribute",
    "misp_chunks",
    "misp_time",
    "misp_uuid",
    "relation_label",
    "shape",
]
