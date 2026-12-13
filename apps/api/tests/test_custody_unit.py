"""Evidence uploads (which files are kept) and the custody chain's hashes."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from nightloom_api.custody.files import (
    DOCX,
    EML,
    JPEG,
    PDF,
    PNG,
    TEXT,
    UnsupportedFileError,
    clean_filename,
    file_type,
)
from nightloom_api.custody.service import chain_payload, compute_hash


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("report.PDF", b"%PDF-1.7\n...", PDF),
        ("shot.png", b"\x89PNG\r\n\x1a\n...", PNG),
        ("photo.jpeg", b"\xff\xd8\xff\xe0...", JPEG),
        ("notes.txt", "ফিশিং সতর্কতা".encode(), TEXT),
        ("mail.eml", b"From: a@example.org\r\nSubject: x\r\n\r\nbody", EML),
        ("memo.docx", b"PK\x03\x04...", DOCX),
    ],
)
def test_files_are_recognised_by_name_and_content(name: str, data: bytes, expected: object) -> None:
    assert file_type(name, data) == expected


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("tool.exe", b"MZ...", "Nightloom keeps"),
        ("noext", b"%PDF-1.7", "Nightloom keeps"),
        ("fake.pdf", b"<html>not a pdf</html>", "not a valid .pdf"),
        ("fake.png", b"%PDF-1.7", "not a valid .png"),
        ("binary.txt", b"\xff\xfe\x00\x01", "not a valid .txt"),
        ("nul.txt", b"text\x00more", "not a valid .txt"),
        ("empty.pdf", b"", "empty"),
    ],
)
def test_other_files_are_refused(name: str, data: bytes, message: str) -> None:
    with pytest.raises(UnsupportedFileError, match=message):
        file_type(name, data)


def test_filenames_lose_paths_and_control_characters() -> None:
    assert clean_filename("C:\\Users\\ada\\report.pdf") == "report.pdf"
    assert clean_filename("../../etc/passwd") == "passwd"
    assert clean_filename("bad\x00name\n.txt") == "badname.txt"
    assert clean_filename("..") == "file"
    long = clean_filename("x" * 300 + ".pdf")
    assert len(long) <= 200
    assert long.endswith("….pdf")


def test_the_chain_hash_covers_every_field() -> None:
    values: dict[str, Any] = {
        "id": 1,
        "case_id": uuid.UUID(int=1),
        "evidence_id": uuid.UUID(int=2),
        "occurred_at": datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
        "action": "uploaded",
        "actor_user_id": uuid.UUID(int=3),
        "actor_label": "ada@example.org",
        "sha256": "a" * 64,
        "details": {"filename": "report.pdf", "size": 10},
        "prev_hash": "0" * 64,
    }
    first = compute_hash(chain_payload(**values))
    assert first == compute_hash(chain_payload(**values))
    for field, other in [
        ("id", 2),
        ("action", "accessed"),
        ("actor_label", "bo@example.org"),
        ("sha256", "b" * 64),
        ("details", {"filename": "other.pdf", "size": 10}),
        ("prev_hash", "1" * 64),
        ("occurred_at", datetime(2026, 12, 13, 10, 0, 0, 1, tzinfo=UTC)),
    ]:
        assert compute_hash(chain_payload(**{**values, field: other})) != first, field
