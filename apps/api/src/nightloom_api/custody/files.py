"""Which files a member may upload as evidence, recognised by their content.

The server never opens, converts, previews or runs an upload: it only checks
that the bytes are what the name says (a PDF starts with ``%PDF-``, a text
file is UTF-8, …), stores them by SHA-256 and serves them back. Images are
shown inline; everything else is served as a download, never rendered by the
browser as a page.
"""

import re
import unicodedata
from dataclasses import dataclass

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_FILENAME_CHARS = 200


@dataclass(frozen=True, slots=True)
class FileType:
    extension: str
    content_type: str
    # Shown in the browser (images); everything else is a download.
    inline: bool = False


PDF = FileType("pdf", "application/pdf")
PNG = FileType("png", "image/png", inline=True)
JPEG = FileType("jpg", "image/jpeg", inline=True)
GIF = FileType("gif", "image/gif", inline=True)
WEBP = FileType("webp", "image/webp", inline=True)
TEXT = FileType("txt", "text/plain; charset=utf-8")
CSV = FileType("csv", "text/csv; charset=utf-8")
JSON = FileType("json", "application/json")
EML = FileType("eml", "message/rfc822")
HTML = FileType("html", "text/html; charset=utf-8")
DOCX = FileType("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
XLSX = FileType("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
ODT = FileType("odt", "application/vnd.oasis.opendocument.text")

BY_EXTENSION = {
    "pdf": PDF,
    "png": PNG,
    "jpg": JPEG,
    "jpeg": JPEG,
    "gif": GIF,
    "webp": WEBP,
    "txt": TEXT,
    "log": TEXT,
    "md": TEXT,
    "csv": CSV,
    "json": JSON,
    "eml": EML,
    "html": HTML,
    "htm": HTML,
    "docx": DOCX,
    "xlsx": XLSX,
    "odt": ODT,
}
# Every stored extension (what an evidence object's name may end with).
STORED_EXTENSIONS = frozenset(t.extension for t in BY_EXTENSION.values())
UPLOAD_NAME = re.compile(rf"[0-9a-f]{{64}}\.({'|'.join(sorted(STORED_EXTENSIONS))})")
CONTENT_TYPES = {t.extension: t.content_type for t in BY_EXTENSION.values()}
INLINE = frozenset(t.extension for t in BY_EXTENSION.values() if t.inline)

_TEXT_TYPES = {TEXT, CSV, JSON, EML, HTML}
_ZIP_TYPES = {DOCX, XLSX, ODT}


class UnsupportedFileError(ValueError):
    """The file is not one Nightloom keeps, or not what its name says."""


def clean_filename(name: str) -> str:
    """The upload's name, safe to store and show: no path, no control characters, short."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip(" .")
    if len(name) > MAX_FILENAME_CHARS:
        stem, dot, extension = name.rpartition(".")
        keep = MAX_FILENAME_CHARS - len(extension) - 2
        name = f"{stem[:keep]}…{dot}{extension}" if dot and keep > 0 else name[:MAX_FILENAME_CHARS]
    return name or "file"


def _looks_like(kind: FileType, data: bytes) -> bool:
    if kind in _TEXT_TYPES:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return b"\x00" not in data
    if kind in _ZIP_TYPES:
        return data.startswith(b"PK\x03\x04")
    signatures = {
        PDF: (b"%PDF-",),
        PNG: (b"\x89PNG\r\n\x1a\n",),
        JPEG: (b"\xff\xd8\xff",),
        GIF: (b"GIF87a", b"GIF89a"),
    }
    if kind == WEBP:
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith(signatures[kind])


def file_type(filename: str, data: bytes) -> FileType:
    """The type of an upload, by its extension and checked against its content."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    kind = BY_EXTENSION.get(extension)
    if kind is None:
        raise UnsupportedFileError(
            "Nightloom keeps PDF, images (PNG, JPEG, GIF, WebP), text, CSV, JSON, email (.eml), "
            "HTML and Word, Excel or OpenDocument files."
        )
    if not data:
        raise UnsupportedFileError("The file is empty.")
    if not _looks_like(kind, data):
        raise UnsupportedFileError(f"This is not a valid .{extension} file.")
    return kind


__all__ = [
    "CONTENT_TYPES",
    "INLINE",
    "MAX_UPLOAD_BYTES",
    "STORED_EXTENSIONS",
    "UPLOAD_NAME",
    "FileType",
    "UnsupportedFileError",
    "clean_filename",
    "file_type",
]
