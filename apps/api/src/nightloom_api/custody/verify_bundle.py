#!/usr/bin/env python3
"""Check a Nightloom evidence bundle: its files and its chain of custody.

Run it from anywhere with Python 3.10 or later; it needs nothing else:

    python3 verify.py

It checks, in the folder it is in:

1. every line of ``SHA256SUMS`` (the same as ``sha256sum -c SHA256SUMS``);
2. every file listed in ``manifest.json`` against the SHA-256 recorded for it;
3. the chain of custody in ``custody.jsonl``: each event's ``hash`` is the
   SHA-256 of the event's other fields as canonical JSON (keys sorted, no
   spaces, UTF-8), and its ``prev_hash`` is the previous event's hash (64
   zeros for the first), so a changed, removed or reordered event breaks it;
4. that the log ends where the manifest says it ends, and that each file's
   SHA-256 is the one its custody events record.

It exits with 0 when everything matches and 1 otherwise. A bundle can only
check itself: compare its own SHA-256 with the one Nightloom recorded in the
case's chain of custody when it was downloaded.
"""

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64
CHUNK = 1024 * 1024


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def inside(root: Path, relative: str) -> Path | None:
    """``root / relative``, or ``None`` if the path would leave the bundle."""
    path = (root / relative).resolve()
    return path if path.is_relative_to(root.resolve()) else None


def check_sums(root: Path, problems: list[str]) -> int:
    checked = 0
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        expected, _, name = line.partition("  ")
        path = inside(root, name)
        if path is None or not path.is_file():
            problems.append(f"{name}: missing")
        elif sha256_of(path) != expected:
            problems.append(f"{name}: does not match SHA256SUMS")
        checked += 1
    return checked


def check_files(root: Path, manifest: dict[str, Any], problems: list[str]) -> int:
    checked = 0
    for item in manifest["items"]:
        if not item.get("file"):
            continue
        path = inside(root, item["file"])
        if path is None or not path.is_file():
            problems.append(f"{item['file']}: missing")
        elif sha256_of(path) != item["sha256"]:
            problems.append(f"{item['file']}: does not match its SHA-256 in manifest.json")
        checked += 1
    return checked


def check_chain(root: Path, manifest: dict[str, Any], problems: list[str]) -> int:
    previous = GENESIS_HASH
    count = 0
    first_sha: dict[str, str] = {}
    with (root / "custody.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            event = json.loads(line)
            count += 1
            recorded = event.pop("hash")
            if event["prev_hash"] != previous:
                problems.append(f"custody event {event['id']}: does not follow the one before")
                return count
            if hashlib.sha256(canonical(event)).hexdigest() != recorded:
                problems.append(f"custody event {event['id']}: was changed")
                return count
            first_sha.setdefault(event["evidence_id"], event["sha256"])
            previous = recorded
    custody = manifest["custody"]
    if count != custody["events"] or (count and previous != custody["last_hash"]):
        problems.append("custody.jsonl does not end where manifest.json says it ends")
    for item in manifest["items"]:
        if item.get("file") and first_sha.get(item["id"]) != item["sha256"]:
            problems.append(f"{item['file']}: its custody log records another SHA-256")
    return count


def main() -> int:
    root = Path(__file__).resolve().parent
    problems: list[str] = []
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    sums = check_sums(root, problems)
    files = check_files(root, manifest, problems)
    events = check_chain(root, manifest, problems)
    if problems:
        print("This bundle does NOT check out:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"OK: {sums} checksums, {files} files and {events} custody events match. "
        f"Compare the bundle's own SHA-256 with the one Nightloom recorded."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
