"""Drawing a case report as a PDF (fpdf2, Noto fonts, text shaping for Bangla).

Written for someone who will not open Nightloom: what the case is about and
what it found, in plain words, first; the details after. Sections:

1. the title block (legal basis, who made it, when, whether person data is in);
2. the purpose;
3. at a glance (counts, the period seen, entities by type);
4. key findings (:func:`nightloom_api.report.analysis.key_findings`);
5. the latest AI-written summary, marked as such, when there is one;
6. a picture of the most connected part of the graph, and a timeline;
7. evidence kept with the case, and whether its chain of custody is intact;
8. appendices: entities (at most :data:`MAX_APPENDIX_ENTITIES`) and
   relationships by type, and how to read ratings.

Everything it shows has already been through the export's redaction.
"""

import asyncio
import re
from collections import Counter
from collections.abc import AsyncIterable, AsyncIterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from fpdf import FPDF, FontFace, XPos, YPos
from fpdf.enums import TableBordersLayout, TableCellFillMode

from nightloom_api.export.redaction import ExportEntity, ExportRelationship
from nightloom_api.report.analysis import (
    TYPE_NAMES,
    Finding,
    at_a_glance,
    counted,
    first_seen_by_month,
    graph_picture,
    key_findings,
    type_name,
)
from nightloom_api.report.context import ReportContext
from nightloom_core.entities import EntityType

if TYPE_CHECKING:
    from nightloom_api.export.formats import ExportHeader

FONTS = Path(__file__).with_name("fonts")
FONT = "NotoSans"
BANGLA = "NotoSansBengali"
MAX_APPENDIX_ENTITIES = 2000
MAX_EVIDENCE_ROWS = 200

INK = (43, 38, 32)
MUTED = (107, 98, 88)
LINE = (217, 207, 192)
ACCENT = (138, 90, 28)
WELL = (245, 239, 229)
ZEBRA = (251, 248, 243)
LEVEL_COLORS = {"high": (163, 58, 42), "medium": (154, 107, 47), "info": (107, 98, 88)}
LEVEL_NAMES = {"high": "Act on this", "medium": "Check", "info": "Note"}
TYPE_COLORS: dict[EntityType, tuple[int, int, int]] = {
    EntityType.DOMAIN: (138, 90, 28),
    EntityType.IP_ADDRESS: (47, 93, 138),
    EntityType.NETBLOCK: (44, 107, 94),
    EntityType.ASN: (91, 74, 148),
    EntityType.CERTIFICATE: (107, 98, 83),
    EntityType.URL: (154, 74, 42),
    EntityType.ORGANIZATION: (98, 97, 31),
    EntityType.SERVICE: (140, 45, 45),
    EntityType.SECRET_EXPOSURE: (163, 58, 42),
}
DEFAULT_TYPE_COLOR = MUTED
LEGAL_BASES = {
    "owned_assets": "Owned assets",
    "authorized_engagement": "Authorized engagement",
    "threat_intelligence": "Threat intelligence",
    "journalism": "Journalism",
    "academic_research": "Academic research",
    "self_assessment": "Self-assessment",
    "other": "Other",
}


def _when(value: datetime | None) -> str:
    return "—" if value is None else f"{value:%d %b %Y}"


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


class _Report(FPDF):
    def __init__(self, title: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.report_title = title
        self.set_margins(18, 18, 18)
        self.set_auto_page_break(auto=True, margin=18)
        for style, suffix in (("", "Regular"), ("B", "Bold")):
            self.add_font(FONT, style=style, fname=str(FONTS / f"NotoSans-{suffix}.ttf"))
            self.add_font(BANGLA, style=style, fname=str(FONTS / f"NotoSansBengali-{suffix}.ttf"))
        self.set_fallback_fonts([BANGLA], exact_match=False)
        self.set_text_shaping(True)
        self.alias_nb_pages()

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(FONT, size=7.5)
        self.set_text_color(*MUTED)
        self.cell(
            0,
            5,
            f"{_short(self.report_title, 70)} · Nightloom case report · "
            f"Page {self.page_no()} of {{nb}}",
            align="C",
        )

    # Building blocks.

    def heading(self, text: str, size: float = 14) -> None:
        if self.get_y() > self.h - 50:
            self.add_page()
        self.ln(4)
        self.set_font(FONT, "B", size)
        self.set_text_color(*INK)
        self.multi_cell(0, size * 0.5, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(*ACCENT)
        self.set_line_width(0.4)
        self.line(self.l_margin, self.get_y() + 1, self.l_margin + 18, self.get_y() + 1)
        self.ln(4)

    def paragraph(self, text: str, size: float = 10, color: tuple[int, int, int] = INK) -> None:
        self.set_font(FONT, size=size)
        self.set_text_color(*color)
        self.multi_cell(0, size * 0.5, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.5)

    def bullet(self, text: str, size: float = 9.5, indent: float = 4) -> None:
        self.set_font(FONT, size=size)
        self.set_text_color(*INK)
        x = self.l_margin + indent
        self.set_x(x)
        self.cell(4, size * 0.5, "•")
        self.multi_cell(
            self.w - self.r_margin - x - 4, size * 0.5, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )

    def meta(self, rows: Sequence[tuple[str, str]]) -> None:
        for label, value in rows:
            self.set_font(FONT, "B", 9)
            self.set_text_color(*MUTED)
            self.cell(38, 5.2, label)
            self.set_font(FONT, size=9)
            self.set_text_color(*INK)
            self.multi_cell(0, 5.2, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def tiles(self, items: Sequence[tuple[str, str]]) -> None:
        width = (self.w - self.l_margin - self.r_margin - 3 * (len(items) - 1)) / len(items)
        y = self.get_y()
        for i, (number, label) in enumerate(items):
            x = self.l_margin + i * (width + 3)
            self.set_fill_color(*WELL)
            self.rect(x, y, width, 18, style="F", round_corners=True, corner_radius=2)
            self.set_xy(x + 3, y + 2.5)
            self.set_font(FONT, "B", 14 if len(number) <= 9 else 10)
            self.set_text_color(*INK)
            self.cell(width - 6, 7, number)
            self.set_xy(x + 3, y + 10)
            self.set_font(FONT, size=8)
            self.set_text_color(*MUTED)
            self.cell(width - 6, 5, label)
        self.set_xy(self.l_margin, y + 22)

    def grid(
        self,
        headings: Sequence[str],
        rows: Sequence[Sequence[str]],
        widths: Sequence[float],
        size: float = 8,
    ) -> None:
        self.set_font(FONT, size=size)
        self.set_text_color(*INK)
        self.set_fill_color(255, 255, 255)
        self.set_draw_color(*LINE)
        self.set_line_width(0.2)
        with self.table(
            col_widths=tuple(widths),
            headings_style=FontFace(emphasis="BOLD", color=MUTED, fill_color=WELL),
            cell_fill_color=ZEBRA,
            cell_fill_mode=TableCellFillMode.ROWS,
            borders_layout=TableBordersLayout.HORIZONTAL_LINES,
            line_height=size * 0.55,
            text_align="LEFT",
            padding=1,
        ) as table:
            header = table.row()
            for heading in headings:
                header.cell(heading)
            for values in rows:
                row = table.row()
                for value in values:
                    row.cell(value)
        self.ln(3)

    def fit(self, text: str, width: float) -> str:
        """``text`` shortened with an ellipsis to fit ``width`` in the current font."""
        # No glyph is wider than 0.65 em: short text fits without measuring.
        if len(text) * self.font_size * 0.65 <= width or self.get_string_width(text) <= width:
            return text
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if self.get_string_width(f"{text[:middle]}…") <= width:
                low = middle
            else:
                high = middle - 1
        return f"{text[:low]}…"

    def rows(
        self,
        headings: Sequence[str],
        rows: Sequence[Sequence[str]],
        widths: Sequence[float],
        size: float = 7,
    ) -> None:
        """A long table, one line per row (values that do not fit are shortened).

        Much faster than :meth:`grid` for thousands of rows; the headings repeat
        on every page.
        """
        height = size * 0.62

        def head() -> None:
            self.set_font(FONT, "B", size)
            self.set_text_color(*MUTED)
            self.set_fill_color(*WELL)
            for heading, width in zip(headings, widths, strict=True):
                self.cell(width, height + 1, f" {heading}", fill=True)
            self.ln(height + 1)
            self.set_font(FONT, size=size)
            self.set_text_color(*INK)

        head()
        for number, values in enumerate(rows):
            if self.get_y() + height > self.page_break_trigger:
                self.add_page()
                head()
            if number % 2:
                self.set_fill_color(*ZEBRA)
                self.rect(self.l_margin, self.get_y(), sum(widths), height, style="F")
            for value, width in zip(values, widths, strict=True):
                self.cell(width, height, f" {self.fit(value, width - 2)}")
            self.ln(height)
        self.ln(3)


def _finding(pdf: _Report, finding: Finding) -> None:
    if pdf.get_y() > pdf.h - 40:
        pdf.add_page()
    color = LEVEL_COLORS[finding.level]
    y = pdf.get_y()
    pdf.set_font(FONT, "B", 7.5)
    pdf.set_text_color(*color)
    pdf.cell(0, 4.5, LEVEL_NAMES[finding.level].upper(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FONT, size=10)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 5, finding.text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    for example in finding.examples:
        pdf.bullet(example, size=8.5)
    pdf.set_draw_color(*color)
    pdf.set_line_width(0.8)
    pdf.line(pdf.l_margin - 4, y + 0.5, pdf.l_margin - 4, pdf.get_y())
    pdf.ln(3)


def _summary(pdf: _Report, context: ReportContext) -> None:
    summary = context.summary
    if summary is None:
        return
    pdf.heading("AI-written summary")
    where = "a model on the operator's own network" if summary.local else summary.model
    pdf.paragraph(
        f"Written by {where} ({summary.model}) on {_when(summary.finished_at)} from the case's "
        "graph, without any person-related data. It can be wrong: check it against the "
        "findings and the appendix before relying on it.",
        size=8.5,
        color=MUTED,
    )
    for raw in summary.body.splitlines():
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", raw.strip())
        if not line:
            continue
        if line.startswith("#"):
            pdf.set_font(FONT, "B", 10.5)
            pdf.set_text_color(*INK)
            pdf.ln(1)
            pdf.multi_cell(0, 5.5, line.lstrip("#").strip(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        elif re.match(r"^([-*]|\d+\.)\s+", line):
            pdf.bullet(re.sub(r"^([-*]|\d+\.)\s+", "", line))
        else:
            pdf.paragraph(line, size=9.5)


def _picture(
    pdf: _Report, entities: Sequence[ExportEntity], relationships: Sequence[ExportRelationship]
) -> None:
    picture = graph_picture(entities, relationships)
    if not picture.nodes:
        return
    pdf.add_page()
    pdf.heading("The graph")
    shown = len(picture.nodes)
    pdf.paragraph(
        f"The {shown} most connected entities and the links between them"
        + (f"; {picture.left_out:,} more are in the appendix." if picture.left_out else "."),
        size=9,
        color=MUTED,
    )
    width = pdf.w - pdf.l_margin - pdf.r_margin
    height = 120.0
    top = pdf.get_y() + 2
    pdf.set_fill_color(*WELL)
    pdf.rect(pdf.l_margin, top, width, height, style="F", round_corners=True, corner_radius=2)
    pad_x, pad_y = 22.0, 8.0

    def at(x: float, y: float) -> tuple[float, float]:
        return pdf.l_margin + pad_x + x * (width - 2 * pad_x), top + pad_y + y * (
            height - 2 * pad_y
        )

    pdf.set_draw_color(*LINE)
    pdf.set_line_width(0.25)
    for a, b in picture.links:
        x1, y1 = at(picture.nodes[a][1], picture.nodes[a][2])
        x2, y2 = at(picture.nodes[b][1], picture.nodes[b][2])
        pdf.line(x1, y1, x2, y2)
    pdf.set_font(FONT, size=6)
    for entity, nx, ny in picture.nodes:
        x, y = at(nx, ny)
        pdf.set_fill_color(*TYPE_COLORS.get(entity.type, DEFAULT_TYPE_COLOR))
        pdf.circle(x=x, y=y, radius=1.6, style="F")
        pdf.set_text_color(*INK)
        label = _short(entity.value, 28)
        pdf.set_xy(x - 20, y + 1.8)
        pdf.cell(40, 3, label, align="C")
    pdf.set_y(top + height + 3)
    present = Counter(entity.type for entity, _, _ in picture.nodes)
    pdf.set_font(FONT, size=7.5)
    x = pdf.l_margin
    for entity_type, _count in sorted(present.items(), key=lambda item: -item[1]):
        name = type_name(entity_type)
        if x + 6 + pdf.get_string_width(name) > pdf.w - pdf.r_margin:
            x = pdf.l_margin
            pdf.ln(4.5)
        pdf.set_fill_color(*TYPE_COLORS.get(entity_type, DEFAULT_TYPE_COLOR))
        pdf.circle(x=x + 1.4, y=pdf.get_y() + 2.2, radius=1.2, style="F")
        pdf.set_xy(x + 3.5, pdf.get_y())
        pdf.set_text_color(*MUTED)
        pdf.cell(pdf.get_string_width(name) + 2, 4.5, name)
        x += pdf.get_string_width(name) + 9
    pdf.ln(8)


def _timeline(pdf: _Report, entities: Sequence[ExportEntity], now: datetime) -> None:
    series = first_seen_by_month(entities, now)
    if not any(count for _, count in series):
        return
    pdf.heading("Over time")
    pdf.paragraph(
        "When entities were first seen, by month (UTC), over the last two years.",
        size=9,
        color=MUTED,
    )
    width = pdf.w - pdf.l_margin - pdf.r_margin
    height = 34.0
    top = pdf.get_y() + 1
    peak = max(count for _, count in series) or 1
    bar = width / len(series)
    for i, (label, count) in enumerate(series):
        x = pdf.l_margin + i * bar
        h = height * count / peak
        pdf.set_fill_color(*(ACCENT if count else LINE))
        pdf.rect(x + 0.6, top + height - max(h, 0.3), bar - 1.2, max(h, 0.3), style="F")
        if count:
            pdf.set_font(FONT, size=5.5)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(x, top + height - h - 3.2)
            pdf.cell(bar, 3, str(count), align="C")
        if i % 3 == 0 or label == "earlier":
            pdf.set_font(FONT, size=5.5)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(x - 2, top + height + 1)
            text = (
                "earlier"
                if label == "earlier"
                else datetime.strptime(label, "%Y-%m").strftime("%b %y")
            )
            pdf.cell(bar + 4, 3, text, align="C")
    pdf.set_y(top + height + 7)


def _evidence(pdf: _Report, context: ReportContext, include_person_data: bool) -> None:
    pdf.heading("Evidence")
    if not context.evidence:
        pdf.paragraph("No files are kept as evidence in this case.", size=9.5)
        return
    custody = context.custody
    if custody is not None:
        state = (
            f"intact: {custody.events:,} events, none changed or removed."
            if custody.ok
            else f"BROKEN at event {custody.first_broken_id}: the record was changed or "
            "removed after it was written."
        )
        pdf.paragraph(f"Chain of custody: {state}", size=9.5)
    if not include_person_data:
        pdf.paragraph(
            "File names and descriptions are left out, as they may name people.",
            size=8.5,
            color=MUTED,
        )
    rows = [
        [
            row.name or ("Screenshot" if row.kind == "screenshot" else "File"),
            row.content_type,
            "—" if row.size is None else f"{max(1, row.size // 1024):,} KB",
            row.sha256,
            _when(row.added_at),
        ]
        for row in context.evidence[:MAX_EVIDENCE_ROWS]
    ]
    pdf.grid(["File", "Type", "Size", "SHA-256", "Added"], rows, (34, 26, 14, 72, 28), size=7)
    if context.evidence_total > MAX_EVIDENCE_ROWS:
        pdf.paragraph(
            f"{context.evidence_total - MAX_EVIDENCE_ROWS:,} more files are listed in Nightloom.",
            size=8.5,
            color=MUTED,
        )


def _appendix(
    pdf: _Report, entities: Sequence[ExportEntity], relationships: Sequence[ExportRelationship]
) -> None:
    pdf.add_page()
    pdf.heading("Appendix A · Entities")
    order = {t: i for i, t in enumerate(TYPE_NAMES)}
    ranked = sorted(
        entities,
        key=lambda e: (order[e.type], -e.provenance.observation_count, e.value),
    )
    shown = ranked[:MAX_APPENDIX_ENTITIES]
    pdf.paragraph(
        "Every entity with when it was first and last seen, how many sources reported it, its "
        "confidence (0 to 1) and its rating (see Appendix C)."
        + (
            f" The first {MAX_APPENDIX_ENTITIES:,} of {len(entities):,} are listed; "
            "the rest are in Nightloom."
            if len(entities) > MAX_APPENDIX_ENTITIES
            else ""
        ),
        size=8.5,
        color=MUTED,
    )
    rows = [
        [
            type_name(e.type),
            e.value,
            _when(e.provenance.first_seen),
            _when(e.provenance.last_seen),
            str(len(e.provenance.sources)),
            f"{e.provenance.max_confidence:.2f}",
            e.provenance.admiralty or "—",
        ]
        for e in shown
    ]
    pdf.rows(
        ["Type", "Value", "First seen", "Last seen", "Sources", "Conf.", "Rating"],
        rows,
        (24, 64, 19, 19, 13, 11, 11),
        size=7,
    )
    pdf.heading("Appendix B · Relationships by type")
    counts = Counter(r.type.value for r in relationships)
    if counts:
        pdf.grid(
            ["Relationship", "Count"],
            [
                [name.replace("_", " ").lower(), f"{count:,}"]
                for name, count in counts.most_common()
            ],
            (120, 54),
            size=8,
        )
    else:
        pdf.paragraph("The case has no relationships.", size=9)
    pdf.heading("Appendix C · Reading the ratings")
    for line in (
        "Confidence is a number from 0 to 1: how sure the source was of what it reported. "
        "Below 0.5 is a lead, not a fact.",
        "The rating is the Admiralty code. The letter rates the source's reliability: A "
        "completely reliable, B usually, C fairly, D not usually, E unreliable, F cannot be "
        "judged. "
        "The number rates the information: 1 confirmed by other sources, 2 probably true, 3 "
        "possibly true, 4 doubtful, 5 improbable, 6 cannot be judged.",
        "First and last seen are when Nightloom's sources reported an entity, in UTC; an entity "
        "seen long ago may have changed since.",
        "Person-related data (people, email addresses, usernames, phone numbers, profiles, "
        "locations, images) is redacted unless a case owner chose to include it and gave a reason, "
        "which Nightloom records.",
    ):
        pdf.bullet(line, size=8.5)


def render(
    header: "ExportHeader",
    entities: Sequence[ExportEntity],
    relationships: Sequence[ExportRelationship],
) -> bytes:
    """The whole report as PDF bytes (CPU-bound: run it in a thread)."""
    context = header.report or ReportContext.empty()
    now = header.exported_at
    pdf = _Report(header.title)
    pdf.set_title(f"{header.title} — case report")
    pdf.set_author(header.exported_by_label)
    pdf.set_creator(f"Nightloom {header.nightloom_version}")
    pdf.set_subject("Nightloom case report")
    pdf.set_creation_date(now)
    pdf.add_page()

    pdf.set_font(FONT, "B", 8)
    pdf.set_text_color(*ACCENT)
    pdf.cell(0, 5, "NIGHTLOOM CASE REPORT", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FONT, "B", 22)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 10, header.title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)
    pdf.meta(
        [
            ("Legal basis", LEGAL_BASES.get(header.legal_basis, header.legal_basis)),
            ("Prepared by", header.exported_by_label),
            ("Date", f"{now:%d %B %Y, %H:%M} UTC"),
            (
                "Person data",
                "Included (an owner gave a reason)" if header.include_person_data else "Redacted",
            ),
            ("Made with", f"Nightloom {header.nightloom_version}"),
        ]
    )
    if context.purpose:
        pdf.heading("Purpose")
        pdf.paragraph(context.purpose)

    glance = at_a_glance(entities, relationships)
    pdf.heading("At a glance")
    period = (
        "—"
        if glance.first_seen is None
        else f"{glance.first_seen:%b %y} to {glance.last_seen or glance.first_seen:%b %y}"
    )
    pdf.tiles(
        [
            (f"{glance.entities:,}", "entities"),
            (f"{glance.relationships:,}", "relationships"),
            (f"{glance.sources:,}", "sources"),
            (period, "seen"),
            (f"{len(context.evidence):,}", "evidence files"),
        ]
    )
    if glance.by_type:
        top = ", ".join(counted(count, t) for t, count in glance.by_type[:8])
        more = len(glance.by_type) - 8
        pdf.paragraph(f"By type: {top}{f' and {more} more types' if more > 0 else ''}.", size=9.5)

    pdf.heading("Key findings")
    for finding in key_findings(entities, relationships, now):
        _finding(pdf, finding)

    _summary(pdf, context)
    _picture(pdf, entities, relationships)
    _timeline(pdf, entities, now)
    _evidence(pdf, context, header.include_person_data)
    _appendix(pdf, entities, relationships)
    return bytes(pdf.output())


async def pdf_chunks(
    header: "ExportHeader",
    entities: AsyncIterable[ExportEntity],
    relationships: AsyncIterable[ExportRelationship],
) -> AsyncIterator[bytes]:
    """The report as one chunk: a PDF is written whole, so everything is read first."""
    collected = [entity async for entity in entities]
    keys = {entity.key for entity in collected}
    linked = [
        relationship
        async for relationship in relationships
        if relationship.source_key in keys and relationship.target_key in keys
    ]
    yield await asyncio.to_thread(render, header, collected, linked)


__all__ = ["MAX_APPENDIX_ENTITIES", "pdf_chunks", "render"]
