"""Evidence bundles: a case's evidence and its chain of custody in one ZIP file.

A bundle is built into a temporary file, so its own SHA-256 is known before it
is handed over and can be recorded in the case's custody log (an ``exported``
event for each file, in the caller's transaction). Inside one folder:

- ``files/<sha256>.<ext>``: each file, read again from storage and checked
  against its SHA-256 (a missing or changed file is listed, not included);
- ``manifest.json``: the case, who exported it and when, and each item with
  its SHA-256, size, type, name, description, entity, who added it and the
  result of the check;
- ``custody.jsonl``: the case's whole custody log (every file's events, so the
  chain can be recomputed), one event per line with ``hash``;
- ``verify.py``: a standalone checker (Python's standard library only);
- ``README.txt`` and ``SHA256SUMS`` (for ``sha256sum -c``).
"""

import asyncio
import datetime as dt
import hashlib
import json
import tempfile
import uuid
import zipfile
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api import __version__, evidence
from nightloom_api.audit.chain import format_timestamp
from nightloom_api.custody.models import CustodyEvent, EvidenceItem
from nightloom_api.custody.service import chain_payload
from nightloom_api.export.service import case_slug
from nightloom_api.infra.storage import Storage

FORMAT = "nightloom-evidence-bundle"
FORMAT_VERSION = 1
MAX_BUNDLE_BYTES = 512 * 1024 * 1024
MAX_BUNDLE_ITEMS = 500
# How many files a request may name (to keep the download link short).
MAX_CHOSEN = 100
# Screenshots were kept before their size was recorded; a Shuttle keeps at most 5 MB.
SCREENSHOT_SIZE_BOUND = 5 * 1024 * 1024
READ_CHUNK = 1024 * 1024
VERIFY_SCRIPT = Path(__file__).with_name("verify_bundle.py")
# Already compressed: stored as they are.
STORED_EXTENSIONS = frozenset({"png", "jpg", "gif", "webp", "pdf", "docx", "xlsx", "odt"})


def expected_size(item: EvidenceItem) -> int:
    return item.size if item.size is not None else SCREENSHOT_SIZE_BOUND


def bundle_name(title: str, now: dt.datetime) -> str:
    """``nightloom-evidence-<case-slug>-<UTC timestamp>`` (the folder and the file name)."""
    stamp = now.astimezone(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"nightloom-evidence-{case_slug(title)}-{stamp}"


@dataclass(frozen=True, slots=True)
class CaseInfo:
    id: uuid.UUID
    title: str
    legal_basis: str


@dataclass(slots=True)
class Bundle:
    """A built bundle in a temporary file; :meth:`close` deletes it."""

    name: str
    file: IO[bytes]
    size: int
    sha256: str
    # Item ID → "matches", "missing" or "different".
    checks: dict[uuid.UUID, str] = field(default_factory=dict)

    @property
    def included(self) -> list[uuid.UUID]:
        return [item for item, check in self.checks.items() if check == "matches"]

    async def chunks(self) -> AsyncIterator[bytes]:
        """The bundle's bytes; deletes the temporary file at the end."""
        try:
            await asyncio.to_thread(self.file.seek, 0)
            while chunk := await asyncio.to_thread(self.file.read, READ_CHUNK):
                yield chunk
        finally:
            self.close()

    def close(self) -> None:
        self.file.close()


def _event_line(event: CustodyEvent) -> bytes:
    payload = chain_payload(
        id=event.id,
        case_id=event.case_id,
        evidence_id=event.evidence_id,
        occurred_at=event.occurred_at,
        action=event.action,
        actor_user_id=event.actor_user_id,
        actor_label=event.actor_label,
        sha256=event.sha256,
        details=event.details,
        prev_hash=event.prev_hash,
    )
    payload["hash"] = event.hash
    return json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"


def _item_entry(
    item: EvidenceItem, check: str, names: Mapping[uuid.UUID, str], sources: Mapping[uuid.UUID, str]
) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "kind": item.kind,
        "file": f"files/{item.name}" if check == "matches" else None,
        "check": check,
        "sha256": item.sha256,
        "size": item.size,
        "content_type": item.content_type,
        "filename": item.filename,
        "description": item.description,
        "entity_key": item.entity_key,
        "added_at": format_timestamp(item.added_at),
        "added_by": names.get(item.added_by) if item.added_by else None,
        "source": sources.get(item.id),
        "job_id": str(item.job_id) if item.job_id else None,
    }


def _readme(name: str, case: CaseInfo, now: dt.datetime, items: int, missing: int) -> str:
    lines = [
        "Nightloom evidence bundle",
        "=========================",
        "",
        f"Case: {case.title} ({case.id})",
        f"Exported: {format_timestamp(now)}",
        f"Files: {items}"
        + (f" ({missing} could not be included; see manifest.json)" if missing else ""),
        "",
        "What is inside",
        "--------------",
        "files/          each file, named by its SHA-256",
        "manifest.json   every file with its SHA-256, size, type, name, description,",
        "                the entity it belongs to, who added it, and the result of",
        "                checking it when the bundle was made",
        "custody.jsonl   the case's whole chain of custody, one event per line",
        "SHA256SUMS      the SHA-256 of every other file here",
        "verify.py       checks all of the above",
        "",
        "How to check it",
        "---------------",
        "  python3 verify.py         (Python 3.10 or later, nothing to install)",
        "  sha256sum -c SHA256SUMS   (the files only)",
        "",
        "verify.py recomputes every file's SHA-256 and the chain of custody: each",
        "event's hash is the SHA-256 of its other fields as canonical JSON (keys",
        "sorted, no spaces, UTF-8), and prev_hash is the previous event's hash (64",
        "zeros for the first), so a changed, removed or reordered event is found.",
        "",
        "A bundle can only check itself. Nightloom recorded this bundle's own",
        "SHA-256 in the case's chain of custody (an 'exported' event for each",
        "file) when it was downloaded: compare it with",
        f"  sha256sum {name}.zip",
        "",
    ]
    return "\n".join(lines)


def _write(archive: zipfile.ZipFile, path: str, data: bytes, *, stored: bool = False) -> None:
    info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def _hash_file(handle: IO[bytes]) -> tuple[int, str]:
    handle.seek(0)
    digest = hashlib.sha256()
    size = 0
    while chunk := handle.read(READ_CHUNK):
        digest.update(chunk)
        size += len(chunk)
    return size, digest.hexdigest()


async def build(
    db: AsyncSession,
    storage: Storage,
    *,
    case: CaseInfo,
    items: Sequence[EvidenceItem],
    names: Mapping[uuid.UUID, str],
    exported_by: str,
    now: dt.datetime,
) -> Bundle:
    """Build the bundle of ``items`` with the case's whole custody log."""
    name = bundle_name(case.title, now)
    handle = tempfile.TemporaryFile()  # noqa: SIM115 - closed by Bundle.close
    try:
        archive = zipfile.ZipFile(handle, "w")
        sums: list[tuple[str, str]] = []
        checks: dict[uuid.UUID, str] = {}
        for item in items:
            found = await evidence.read(storage, item.case_id, item.name)
            if found is None:
                checks[item.id] = "missing"
                continue
            if hashlib.sha256(found.data).hexdigest() != item.sha256:
                checks[item.id] = "different"
                continue
            checks[item.id] = "matches"
            path = f"files/{item.name}"
            stored = item.name.rsplit(".", 1)[-1] in STORED_EXTENSIONS
            await asyncio.to_thread(_write, archive, f"{name}/{path}", found.data, stored=stored)
            sums.append((item.sha256, path))

        events = list(
            await db.scalars(
                select(CustodyEvent)
                .where(CustodyEvent.case_id == case.id)
                .order_by(CustodyEvent.id)
            )
        )
        sources = {e.evidence_id: e.actor_label for e in events if e.action == "captured"}
        custody = b"".join(_event_line(e) for e in events)

        manifest = {
            "format": FORMAT,
            "version": FORMAT_VERSION,
            "nightloom_version": __version__,
            "exported_at": format_timestamp(now),
            "exported_by": exported_by,
            "case": {"id": str(case.id), "title": case.title, "legal_basis": case.legal_basis},
            "items": [_item_entry(i, checks[i.id], names, sources) for i in items],
            "custody": {
                "events": len(events),
                "first_id": events[0].id if events else None,
                "last_id": events[-1].id if events else None,
                "last_hash": events[-1].hash if events else None,
                "note": "Events after last_id (this export's own) are in Nightloom only.",
            },
        }
        missing = sum(1 for check in checks.values() if check != "matches")
        extras = {
            "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2).encode() + b"\n",
            "custody.jsonl": custody,
            "verify.py": VERIFY_SCRIPT.read_bytes(),
            "README.txt": _readme(name, case, now, len(items), missing).encode(),
        }
        for path, data in extras.items():
            await asyncio.to_thread(_write, archive, f"{name}/{path}", data)
            sums.append((hashlib.sha256(data).hexdigest(), path))
        listing = "".join(f"{sha}  {path}\n" for sha, path in sorted(sums, key=lambda s: s[1]))
        await asyncio.to_thread(_write, archive, f"{name}/SHA256SUMS", listing.encode())
        await asyncio.to_thread(archive.close)
        size, sha256 = await asyncio.to_thread(_hash_file, handle)
    except BaseException:
        handle.close()
        raise
    return Bundle(name=name, file=handle, size=size, sha256=sha256, checks=checks)


__all__ = [
    "FORMAT",
    "MAX_BUNDLE_BYTES",
    "MAX_BUNDLE_ITEMS",
    "MAX_CHOSEN",
    "Bundle",
    "CaseInfo",
    "build",
    "bundle_name",
    "expected_size",
]
