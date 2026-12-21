"""What a case report says, worked out from the (redacted) export records.

Pure functions, no I/O: the counts at a glance, the key findings in plain
sentences, the most connected part of the graph and where to draw it, and
how many entities were first seen in each month.
"""

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from nightloom_api.export.redaction import ExportEntity, ExportRelationship
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.relationships import RelationType

# Singular and plural names, as the web app shows them.
TYPE_NAMES: dict[EntityType, tuple[str, str]] = {
    EntityType.DOMAIN: ("Domain", "Domains"),
    EntityType.IP_ADDRESS: ("IP address", "IP addresses"),
    EntityType.NETBLOCK: ("Netblock", "Netblocks"),
    EntityType.ASN: ("ASN", "ASNs"),
    EntityType.CERTIFICATE: ("Certificate", "Certificates"),
    EntityType.URL: ("URL", "URLs"),
    EntityType.SERVICE: ("Port / service", "Ports / services"),
    EntityType.TECHNOLOGY: ("Technology", "Technologies"),
    EntityType.ORGANIZATION: ("Organization", "Organizations"),
    EntityType.EMAIL: ("Email", "Emails"),
    EntityType.USERNAME: ("Username", "Usernames"),
    EntityType.PERSON: ("Person", "People"),
    EntityType.PHONE: ("Phone", "Phones"),
    EntityType.SOCIAL_PROFILE: ("Social profile", "Social profiles"),
    EntityType.LOCATION: ("Location", "Locations"),
    EntityType.CRYPTO_WALLET: ("Crypto wallet", "Crypto wallets"),
    EntityType.DOCUMENT: ("Document", "Documents"),
    EntityType.IMAGE: ("Image", "Images"),
    EntityType.BREACH: ("Breach", "Breaches"),
    EntityType.FAVICON: ("Favicon", "Favicons"),
    EntityType.REPOSITORY: ("Repository", "Repositories"),
    EntityType.SECRET_EXPOSURE: ("Exposed secret", "Exposed secrets"),
}
LOW_CONFIDENCE = 0.5
EXPIRY_WARNING = timedelta(days=30)
MAX_LISTED = 5
PICTURE_NODES = 40
TIMELINE_MONTHS = 24


def type_name(entity_type: EntityType, count: int = 1) -> str:
    singular, plural = TYPE_NAMES[entity_type]
    return singular if count == 1 else plural


def counted(count: int, entity_type: EntityType) -> str:
    """ "3 domains", "1 IP address": lower case, except names that start with an acronym."""
    name = type_name(entity_type, count)
    if not name[:2].isupper():
        name = name[0].lower() + name[1:]
    return f"{count:,} {name}"


@dataclass(frozen=True)
class Glance:
    entities: int
    relationships: int
    sources: int
    first_seen: datetime | None
    last_seen: datetime | None
    by_type: list[tuple[EntityType, int]]
    person_related: int
    redacted: int


def at_a_glance(
    entities: Sequence[ExportEntity], relationships: Sequence[ExportRelationship]
) -> Glance:
    by_type = Counter(entity.type for entity in entities)
    sources = {source for e in entities for source in e.provenance.sources}
    seen = [e.provenance.first_seen for e in entities]
    last = [e.provenance.last_seen for e in entities]
    return Glance(
        entities=len(entities),
        relationships=len(relationships),
        sources=len(sources),
        first_seen=min(seen) if seen else None,
        last_seen=max(last) if last else None,
        by_type=sorted(by_type.items(), key=lambda item: (-item[1], item[0].value)),
        person_related=sum(e.sensitivity == Sensitivity.PERSON for e in entities),
        redacted=sum(e.redacted for e in entities),
    )


@dataclass(frozen=True)
class Finding:
    """One key finding: a sentence, and up to five examples."""

    level: str  # "high", "medium" or "info"
    text: str
    examples: list[str] = field(default_factory=list)


def _listed(values: Sequence[str]) -> list[str]:
    return [value for value in values[:MAX_LISTED]]


def key_findings(
    entities: Sequence[ExportEntity],
    relationships: Sequence[ExportRelationship],
    now: datetime,
) -> list[Finding]:
    """What someone who will not open Nightloom should know first, most urgent first."""
    by_type: dict[EntityType, list[ExportEntity]] = defaultdict(list)
    for entity in entities:
        by_type[entity.type].append(entity)
    by_key = {entity.key: entity for entity in entities}
    findings: list[Finding] = []

    secrets = by_type[EntityType.SECRET_EXPOSURE]
    if secrets:
        examples = [
            f"{e.value.split('@', 1)[0]}: {e.properties.get('kind', 'secret')}" for e in secrets
        ]
        findings.append(
            Finding(
                "high",
                f"{len(secrets):,} secret{'s' if len(secrets) != 1 else ''} (keys, tokens or "
                "passwords) were found in public code. Revoke and replace "
                f"{'them' if len(secrets) != 1 else 'it'}: removing a secret from the code does "
                "not make it safe again. Nightloom records where, never the secret itself, and "
                "never tests it.",
                _listed(examples),
            )
        )

    breaches = by_type[EntityType.BREACH]
    if breaches:
        names = [str(e.properties.get("title") or e.value) for e in breaches]
        findings.append(
            Finding(
                "high",
                f"{len(breaches):,} known data "
                f"breach{'es involve' if len(breaches) != 1 else ' involves'} "
                "the case's domains or addresses.",
                _listed(names),
            )
        )

    lookalikes = sorted(
        {
            by_key[r.source_key].value
            for r in relationships
            if r.type is RelationType.LOOKALIKE_OF and r.source_key in by_key
        }
    )
    if lookalikes:
        findings.append(
            Finding(
                "high",
                f"{len(lookalikes):,} look-alike domain{'s' if len(lookalikes) != 1 else ''} "
                "were registered that could be used to impersonate the case's own.",
                _listed(lookalikes),
            )
        )

    expired: list[str] = []
    expiring: list[str] = []
    for certificate in by_type[EntityType.CERTIFICATE]:
        not_after = certificate.properties.get("not_after")
        if isinstance(not_after, str):
            try:
                not_after = datetime.fromisoformat(not_after)
            except ValueError:
                continue
        if not isinstance(not_after, datetime) or not_after.tzinfo is None:
            continue
        subject = str(certificate.properties.get("subject") or certificate.value[:16])
        if not_after < now:
            expired.append(subject)
        elif not_after < now + EXPIRY_WARNING:
            expiring.append(f"{subject} (until {not_after:%d %b %Y})")
    if expiring:
        findings.append(
            Finding(
                "medium",
                f"{len(expiring):,} certificate{'s' if len(expiring) != 1 else ''} will expire "
                "within 30 days.",
                _listed(expiring),
            )
        )
    if expired:
        findings.append(
            Finding(
                "info",
                f"{len(expired):,} certificate{'s have' if len(expired) != 1 else ' has'} "
                "expired (they may have been replaced since).",
                _listed(expired),
            )
        )

    services = by_type[EntityType.SERVICE]
    if services:
        findings.append(
            Finding(
                "medium",
                f"{len(services):,} internet-facing "
                f"service{'s were' if len(services) != 1 else ' was'} seen. Check that each "
                "is meant to be reachable from the internet.",
                _listed(sorted(e.value for e in services)),
            )
        )

    if entities:
        low = sum(e.provenance.max_confidence < LOW_CONFIDENCE for e in entities)
        if low:
            share = round(100 * low / len(entities))
            findings.append(
                Finding(
                    "info",
                    f"{low:,} of {len(entities):,} entities ({share}%) are low-confidence leads "
                    "(below 0.5): treat them as unconfirmed.",
                )
            )
        person = sum(e.sensitivity == Sensitivity.PERSON for e in entities)
        if person:
            redacted = sum(e.redacted for e in entities)
            how = (
                "Their details are left out of this report."
                if redacted
                else "This report includes their details; handle it accordingly."
            )
            findings.append(
                Finding(
                    "info",
                    f"{person:,} entit{'ies relate' if person != 1 else 'y relates'} "
                    f"to people. {how}",
                )
            )

    if not any(f.level in {"high", "medium"} for f in findings):
        findings.insert(
            0,
            Finding(
                "info",
                "No exposed secrets, known breaches, look-alike domains, expiring certificates or "
                f"internet-facing services were found among the {len(entities):,} entities.",
            ),
        )
    return findings


@dataclass(frozen=True)
class Picture:
    """The most connected entities, placed in the unit square, and the links between them."""

    nodes: list[tuple[ExportEntity, float, float]]
    links: list[tuple[int, int]]
    left_out: int


def _seed(key: str) -> float:
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def graph_picture(
    entities: Sequence[ExportEntity],
    relationships: Sequence[ExportRelationship],
    limit: int = PICTURE_NODES,
    iterations: int = 400,
) -> Picture:
    """A force-directed drawing of the ``limit`` most connected entities (deterministic).

    Fruchterman-Reingold in the unit square, with a pull to the centre. When
    some entities are connected, unconnected ones are left out of the picture:
    they would only be pushed to the edges.
    """
    degree: Counter[str] = Counter()
    for r in relationships:
        if r.source_key != r.target_key:
            degree[r.source_key] += 1
            degree[r.target_key] += 1
    pool = [e for e in entities if degree[e.key]] if len(degree) >= 2 else list(entities)
    ranked = sorted(pool, key=lambda e: (-degree[e.key], -e.provenance.observation_count, e.key))
    chosen = ranked[:limit]
    index = {e.key: i for i, e in enumerate(chosen)}
    links = sorted(
        {
            (
                min(index[r.source_key], index[r.target_key]),
                max(index[r.source_key], index[r.target_key]),
            )
            for r in relationships
            if r.source_key in index and r.target_key in index and r.source_key != r.target_key
        }
    )
    count = len(chosen)
    if count == 0:
        return Picture([], [], len(entities))
    # Start on a circle, in an order that depends only on the keys.
    positions = [
        [
            0.5 + 0.35 * math.cos(2 * math.pi * (i + _seed(e.key)) / count),
            0.5 + 0.35 * math.sin(2 * math.pi * (i + _seed(e.key)) / count),
        ]
        for i, e in enumerate(chosen)
    ]
    k = 0.9 * math.sqrt(1.0 / count)
    temperature = 0.1
    for _ in range(iterations):
        moves = [[0.0, 0.0] for _ in range(count)]
        for i in range(count):
            for j in range(i + 1, count):
                dx = positions[i][0] - positions[j][0]
                dy = positions[i][1] - positions[j][1]
                distance = max(math.hypot(dx, dy), 1e-3)
                force = k * k / distance
                moves[i][0] += dx / distance * force
                moves[i][1] += dy / distance * force
                moves[j][0] -= dx / distance * force
                moves[j][1] -= dy / distance * force
        for a, b in links:
            dx = positions[a][0] - positions[b][0]
            dy = positions[a][1] - positions[b][1]
            distance = max(math.hypot(dx, dy), 1e-3)
            force = distance * distance / k
            moves[a][0] -= dx / distance * force
            moves[a][1] -= dy / distance * force
            moves[b][0] += dx / distance * force
            moves[b][1] += dy / distance * force
        for i in range(count):
            moves[i][0] += (0.5 - positions[i][0]) * k
            moves[i][1] += (0.5 - positions[i][1]) * k
            length = math.hypot(*moves[i]) or 1e-6
            step = min(length, temperature)
            positions[i][0] = min(1.0, max(0.0, positions[i][0] + moves[i][0] / length * step))
            positions[i][1] = min(1.0, max(0.0, positions[i][1] + moves[i][1] / length * step))
        temperature = max(temperature * 0.99, 0.002)
    xs = [p[0] for p in positions]
    ys = [p[1] for p in positions]
    width = (max(xs) - min(xs)) or 1.0
    height = (max(ys) - min(ys)) or 1.0
    nodes = [
        (
            e,
            (positions[i][0] - min(xs)) / width if count > 1 else 0.5,
            (positions[i][1] - min(ys)) / height if count > 1 else 0.5,
        )
        for i, e in enumerate(chosen)
    ]
    return Picture(nodes, links, len(entities) - count)


def first_seen_by_month(
    entities: Sequence[ExportEntity], now: datetime, months: int = TIMELINE_MONTHS
) -> list[tuple[str, int]]:
    """``[("2026-01", 4), ...]`` for the last ``months`` months to ``now``, empty ones kept."""
    counts = Counter(f"{e.provenance.first_seen:%Y-%m}" for e in entities)
    year, month = now.year, now.month
    labels: list[str] = []
    for _ in range(months):
        labels.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    labels.reverse()
    earlier = sum(count for label, count in counts.items() if label < labels[0])
    series = [(label, counts.get(label, 0)) for label in labels]
    if earlier:
        series.insert(0, ("earlier", earlier))
    return series


__all__ = [
    "TYPE_NAMES",
    "Finding",
    "Glance",
    "Picture",
    "at_a_glance",
    "counted",
    "first_seen_by_month",
    "graph_picture",
    "key_findings",
    "type_name",
]
