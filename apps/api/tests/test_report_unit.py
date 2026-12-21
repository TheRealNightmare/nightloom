"""PDF case reports, without any service: what they say and what they leave out."""

import io
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from pypdf import PdfReader

from nightloom_api.custody.service import ChainCheck
from nightloom_api.export.formats import EXTENSIONS, MEDIA_TYPES, WRITERS, ExportFormat
from nightloom_api.export.redaction import ExportEntity, ExportRelationship, Redactor
from nightloom_api.report import analysis
from nightloom_api.report.context import EvidenceRow, ReportContext, SummaryText
from nightloom_api.report.pdf import MAX_APPENDIX_ENTITIES, pdf_chunks, render
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.relationships import RelationType
from test_export_unit import (
    DOMAIN,
    ENTITIES,
    HEADER,
    PERSON_VALUES,
    RELATIONSHIPS,
    SEEN,
    aiter,
    collect,
    entity,
    relationship,
)

SECRET = b"k" * 32
NOW = SEEN + timedelta(days=10)
EVERYTHING = Redactor(include_person_data=True, secret=SECRET)


def linked(*records: Any) -> list[ExportRelationship]:
    return [EVERYTHING.relationship(record) for record in records]


def exported(*records: Any) -> list[ExportEntity]:
    """Graph records as the export hands them to a writer (person data included)."""
    return [EVERYTHING.entity(record) for record in records]


def seen(item: Any, days: int, confidence: float = 0.8) -> Any:
    return replace(
        item,
        provenance=replace(
            item.provenance,
            first_seen=NOW - timedelta(days=days),
            last_seen=NOW - timedelta(days=days // 2),
            max_confidence=confidence,
        ),
    )


def text_of(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() for page in reader.pages)


def report(
    entities: Sequence[Any],
    relationships: Sequence[Any] = (),
    *,
    person: bool = False,
    context: ReportContext | None = None,
) -> bytes:
    redactor = Redactor(include_person_data=person, secret=SECRET)
    header = replace(HEADER, include_person_data=person, exported_at=NOW, report=context)
    return render(
        header,
        [redactor.entity(e) for e in entities],
        [redactor.relationship(r) for r in relationships],
    )


def test_pdf_is_an_export_format() -> None:
    assert WRITERS[ExportFormat.PDF] is pdf_chunks
    assert EXTENSIONS[ExportFormat.PDF] == "pdf"
    assert MEDIA_TYPES[ExportFormat.PDF] == "application/pdf"


# --- findings -----------------------------------------------------------------------


LOOKALIKE = entity(EntityType.DOMAIN, "domain:examp1e.org", "examp1e.org")
SECRET_EXPOSURE = entity(
    EntityType.SECRET_EXPOSURE,
    f"secret_exposure:github.com/example/site@{'e' * 40}/.env#L3",
    f"github.com/example/site@{'e' * 40}/.env#L3",
    Sensitivity.ORGANIZATION,
    kind="Stripe live secret key",
)
BREACH = entity(EntityType.BREACH, "breach:exampleshop", "exampleshop", title="ExampleShop")
SERVICE = entity(EntityType.SERVICE, "service:192.0.2.10:3389/tcp", "192.0.2.10:3389/tcp")
EXPIRING = entity(
    EntityType.CERTIFICATE,
    "certificate:" + "ab" * 32,
    "ab" * 32,
    subject="CN=vpn.example.org",
    not_after=NOW + timedelta(days=12),
)
EXPIRED = entity(
    EntityType.CERTIFICATE,
    "certificate:" + "cd" * 32,
    "cd" * 32,
    subject="CN=old.example.org",
    not_after=(NOW - timedelta(days=2)).isoformat(),
)


def test_key_findings_in_order_of_urgency() -> None:
    entities = [DOMAIN, LOOKALIKE, SECRET_EXPOSURE, BREACH, SERVICE, EXPIRING, EXPIRED]
    relationships = linked(relationship(RelationType.LOOKALIKE_OF, LOOKALIKE, DOMAIN))
    findings = analysis.key_findings(exported(*entities), relationships, NOW)
    assert [f.level for f in findings] == ["high", "high", "high", "medium", "info", "medium"]
    secret, breach, lookalike, expiring, expired, service = findings
    assert secret.text.startswith("1 secret (keys, tokens or passwords) were found in public code.")
    assert secret.examples == ["github.com/example/site: Stripe live secret key"]
    assert breach.text == "1 known data breach involves the case's domains or addresses."
    assert breach.examples == ["ExampleShop"]
    assert lookalike.examples == ["examp1e.org"]
    assert expiring.examples == ["CN=vpn.example.org (until 23 Nov 2026)"]
    assert expired.text == "1 certificate has expired (they may have been replaced since)."
    assert service.examples == ["192.0.2.10:3389/tcp"]


def test_findings_when_nothing_stands_out() -> None:
    weak = seen(entity(EntityType.DOMAIN, "domain:example.com", "example.com"), 3, 0.3)
    findings = analysis.key_findings(exported(DOMAIN, weak), [], NOW)
    assert findings[0].text.startswith("No exposed secrets, known breaches, look-alike domains")
    assert findings[1].text == (
        "1 of 2 entities (50%) are low-confidence leads (below 0.5): treat them as unconfirmed."
    )


def test_person_findings_say_whether_details_are_in() -> None:
    redacted = Redactor(include_person_data=False, secret=SECRET)
    findings = analysis.key_findings([redacted.entity(e) for e in ENTITIES], [], NOW)
    assert findings[-1].text == (
        "2 entities relate to people. Their details are left out of this report."
    )
    included = analysis.key_findings(exported(*ENTITIES), [], NOW)
    assert included[-1].text.endswith("This report includes their details; handle it accordingly.")


def test_counts_at_a_glance() -> None:
    glance = analysis.at_a_glance(exported(*ENTITIES), linked(*RELATIONSHIPS))
    assert (glance.entities, glance.relationships, glance.person_related) == (4, 3, 2)
    assert analysis.counted(3, EntityType.DOMAIN) == "3 domains"
    assert analysis.counted(1, EntityType.IP_ADDRESS) == "1 IP address"
    assert analysis.counted(2, EntityType.URL) == "2 URLs"
    assert set(analysis.TYPE_NAMES) == set(EntityType)


def test_the_picture_is_deterministic_and_leaves_out_unconnected_entities() -> None:
    hosts = [
        entity(EntityType.DOMAIN, f"domain:h{i}.example.org", f"h{i}.example.org") for i in range(8)
    ]
    links = linked(*(relationship(RelationType.HAS_SUBDOMAIN, DOMAIN, host) for host in hosts))
    lonely = entity(EntityType.DOMAIN, "domain:alone.example", "alone.example")
    first = analysis.graph_picture(exported(DOMAIN, *hosts, lonely), links)
    second = analysis.graph_picture(
        exported(lonely, *reversed(hosts), DOMAIN), list(reversed(links))
    )
    assert [(e.key, round(x, 6), round(y, 6)) for e, x, y in first.nodes] == [
        (e.key, round(x, 6), round(y, 6)) for e, x, y in second.nodes
    ]
    assert first.nodes[0][0].key == DOMAIN.key  # the most connected first
    assert "domain:alone.example" not in {e.key for e, _, _ in first.nodes}
    assert first.left_out == 1 and len(first.links) == 8
    assert all(0 <= x <= 1 and 0 <= y <= 1 for _, x, y in first.nodes)
    capped = analysis.graph_picture(exported(DOMAIN, *hosts), links, limit=4)
    assert len(capped.nodes) == 4 and capped.left_out == 5


def test_first_seen_by_month() -> None:
    old = seen(DOMAIN, 900)
    recent = seen(entity(EntityType.DOMAIN, "domain:new.example", "new.example"), 5)
    series = analysis.first_seen_by_month(exported(old, recent), NOW)
    assert series[0] == ("earlier", 1)
    assert series[-1] == (f"{NOW - timedelta(days=5):%Y-%m}", 1)
    assert len(series) == analysis.TIMELINE_MONTHS + 1


# --- the PDF ------------------------------------------------------------------------


CONTEXT = ReportContext(
    purpose="Map what Example Ltd exposes before its audit.",
    evidence=[
        EvidenceRow("upload", None, None, "message/rfc822", 18402, "c" * 64, NOW),
        EvidenceRow("screenshot", None, None, "image/png", None, "d" * 64, NOW),
    ],
    evidence_total=2,
    custody=ChainCheck(ok=True, events=7),
    summary=SummaryText(
        "## Overview\nOne netblock.\n- A **Stripe** key was committed.", "qwen3:8b", True, NOW
    ),
)


def test_a_report_says_what_matters_first() -> None:
    entities = [DOMAIN, LOOKALIKE, SECRET_EXPOSURE, *ENTITIES[1:]]
    data = report(
        entities,
        [*RELATIONSHIPS, relationship(RelationType.LOOKALIKE_OF, LOOKALIKE, DOMAIN)],
        context=CONTEXT,
    )
    assert data.startswith(b"%PDF-")
    text = text_of(data)
    for expected in (
        "NIGHTLOOM CASE REPORT",
        HEADER.title,
        "Owned assets",
        "Redacted",
        "Map what Example Ltd exposes before its audit.",
        "Key findings",
        "ACT ON THIS",
        "Stripe live secret key",
        "AI-written summary",
        "A Stripe key was committed.",
        "The graph",
        "Chain of custody: intact: 7 events, none changed or removed.",
        "File names and descriptions are left out, as they may name people.",
        "c" * 40,
        "Appendix A",
        "Appendix C",
    ):
        assert expected in text, expected
    assert text.index("Key findings") < text.index("AI-written summary") < text.index("Appendix A")
    metadata = PdfReader(io.BytesIO(data)).metadata
    assert metadata is not None and metadata.title == f"{HEADER.title} — case report"


def test_a_redacted_report_holds_no_person_data() -> None:
    data = report(ENTITIES, RELATIONSHIPS)
    text = text_of(data)
    for value in PERSON_VALUES:
        assert value not in text
        assert value.encode() not in data
    assert "[redacted]" in text
    included = text_of(report(ENTITIES, RELATIONSHIPS, person=True))
    assert "alice@example.net" in included
    assert "Included (an owner gave a reason)" in included


def test_bangla_text_is_kept() -> None:
    title = "ঢাকা ফিশিং তদন্ত"
    redactor = Redactor(include_person_data=False, secret=SECRET)
    header = replace(HEADER, title=title, exported_at=NOW)
    data = render(header, [redactor.entity(DOMAIN)], [])
    # Shaped text extracts as the same characters (ToUnicode maps).
    assert "ঢাকা" in text_of(data)


def test_an_empty_case_still_makes_a_report() -> None:
    text = text_of(report([]))
    assert "No exposed secrets, known breaches" in text
    assert "No files are kept as evidence in this case." in text
    assert "The case has no relationships." in text


def test_the_appendix_lists_at_most_two_thousand_entities() -> None:
    many = [
        entity(EntityType.DOMAIN, f"domain:h{i}.example.org", f"h{i}.example.org")
        for i in range(MAX_APPENDIX_ENTITIES + 3)
    ]
    text = text_of(report(many))
    assert f"The first {MAX_APPENDIX_ENTITIES:,} of {len(many):,} are listed" in text


async def test_the_writer_reads_everything_then_renders() -> None:
    redactor = Redactor(include_person_data=False, secret=SECRET)
    header = replace(HEADER, exported_at=NOW)
    gone = entity(EntityType.DOMAIN, "domain:gone.example", "gone.example")
    chunks = await collect(
        pdf_chunks(
            header,
            aiter([redactor.entity(e) for e in ENTITIES]),
            aiter(
                [
                    *[redactor.relationship(r) for r in RELATIONSHIPS],
                    redactor.relationship(relationship(RelationType.HAS_SUBDOMAIN, DOMAIN, gone)),
                ]
            ),
        )
    )
    assert len(chunks) == 1 and chunks[0].startswith(b"%PDF-")
    assert "has subdomain" not in text_of(chunks[0])  # its end was not exported
    assert datetime.now(UTC) > NOW
