"""What a case report shows besides the graph: purpose, evidence, custody, AI summary.

Loaded from PostgreSQL by the export route when the format is ``pdf`` and
handed to the writer through the export header. Evidence file names and
descriptions are free text that may name people, so they are left out unless
person data is included. The AI summary can always be shown: summaries are
written without any person-related data.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.ai.models import AiSummary
from nightloom_api.custody.models import EvidenceItem
from nightloom_api.custody.service import ChainCheck, verify_chain

MAX_EVIDENCE = 200


@dataclass(frozen=True)
class EvidenceRow:
    kind: str
    # None when person data is left out.
    name: str | None
    description: str | None
    content_type: str
    size: int | None
    sha256: str
    added_at: datetime


@dataclass(frozen=True)
class SummaryText:
    body: str
    model: str
    local: bool
    finished_at: datetime | None


@dataclass(frozen=True)
class ReportContext:
    purpose: str = ""
    evidence: list[EvidenceRow] = field(default_factory=list)
    evidence_total: int = 0
    custody: ChainCheck | None = None
    summary: SummaryText | None = None

    @classmethod
    def empty(cls) -> "ReportContext":
        return cls()


async def load_context(
    db: AsyncSession, case_id: uuid.UUID, purpose: str, *, include_person_data: bool
) -> ReportContext:
    live = (EvidenceItem.case_id == case_id, EvidenceItem.removed_at.is_(None))
    items = list(
        await db.scalars(
            select(EvidenceItem).where(*live).order_by(EvidenceItem.added_at).limit(MAX_EVIDENCE)
        )
    )
    total = await db.scalar(select(func.count()).select_from(EvidenceItem).where(*live)) or 0
    rows = [
        EvidenceRow(
            kind=item.kind,
            name=item.filename if include_person_data else None,
            description=item.description if include_person_data else None,
            content_type=item.content_type,
            size=item.size,
            sha256=item.sha256,
            added_at=item.added_at,
        )
        for item in items
    ]
    custody = await verify_chain(db, case_id) if total else None
    latest = await db.scalar(
        select(AiSummary)
        .where(AiSummary.case_id == case_id, AiSummary.status == "done")
        .order_by(AiSummary.finished_at.desc().nulls_last())
        .limit(1)
    )
    summary = (
        SummaryText(latest.body, latest.model, latest.local, latest.finished_at)
        if latest is not None and latest.body
        else None
    )
    return ReportContext(
        purpose=purpose, evidence=rows, evidence_total=total, custody=custody, summary=summary
    )


__all__ = ["EvidenceRow", "ReportContext", "SummaryText", "load_context"]
