"""Finding entities in pasted text with fixed rules: no AI, any language.

Finds web addresses, email addresses, domains, IP addresses, netblocks and AS
numbers in text of any language (Bangla included): Bengali digits count as
digits, the Bangla full stop (।) ends a sentence, and internationalized
domain names are found as written. Common "defanged" forms (``example[.]org``,
``hxxps://``, ``name[@]example.org``) are read as the real thing.

Each candidate goes through the entity type's normalizer, so only values the
graph accepts are offered; domains must have a registrable part (a known
public suffix), and ``name.ext`` lookalikes such as ``readme.md`` are left
out. Person-related types (email addresses) are offered only where the case
allows them; the rest are counted.
"""

import ipaddress
import re
from collections.abc import Iterator
from dataclasses import dataclass

from nightloom_core.entities import EntityType, Sensitivity, build_entity, sensitivity_of
from nightloom_core.normalize import NormalizationError, registrable_domain

# Pasted text longer than this is refused (the API's limit).
MAX_TEXT_CHARS = 50_000
MAX_FINDINGS = 500
CONTEXT_CHARS = 160

_BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
# Defanged forms, read as the real thing (same length is not kept: spans refer to the clean text).
_REFANG = [
    (re.compile(r"\[\.\]|\(\.\)|\{\.\}|\[dot\]|\(dot\)", re.IGNORECASE), "."),
    (re.compile(r"\[@\]|\(@\)|\[at\]|\(at\)", re.IGNORECASE), "@"),
    (re.compile(r"\[:\]"), ":"),
    (re.compile(r"\bhxxp(s?)\b", re.IGNORECASE), r"http\1"),
    (re.compile(r"\bfxp\b", re.IGNORECASE), "ftp"),
]
# Letters of scripts whose vowel signs are combining marks, which ``\w`` does not match
# (Bengali, Devanagari), and other combining marks; not the danda (U+0964, U+0965),
# the full stop of Bangla and Hindi.
_MARKS = "\u0300-\u036f\u0900-\u0963\u0966-\u097f\u0980-\u09ff"
_LABEL = rf"[\w{_MARKS}-]"
_TLD = rf"(?:[^\W\d_]|[{_MARKS}]){{2,63}}"
_URL = re.compile(r"\bhttps?://[^\s<>\"'`]+", re.IGNORECASE)
_EMAIL = re.compile(rf"[\w.+-]+@(?:{_LABEL}+\.)+{_TLD}")
_NETBLOCK = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}(?![\w.])")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.]|/\d)")
_IPV6 = re.compile(r"(?<![\w:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?:/\d{1,3})?(?![\w:])")
_ASN = re.compile(r"\bAS[\s-]?(\d{1,10})\b", re.IGNORECASE)
_DOMAIN = re.compile(rf"(?<![\w@.{_MARKS}-])(?:{_LABEL}{{1,63}}\.)+{_TLD}(?![\w{_MARKS}-]|\.\w)")
# name.ext that looks like a file, not a site (these extensions are also real TLDs).
_FILE_EXTENSIONS = frozenset({"md", "py", "sh", "zip", "mov", "rs", "pl", "ps", "cs", "so", "in"})
# Closing punctuation after a URL (the curly quotes and the Bangla full stop by code point).
_TRAILING = ".,;:!?)]}\"'" + chr(0xBB) + chr(0x201D) + chr(0x2019) + chr(0x0964)
# A sentence ends at the Bangla full stop, a new line, or ".", "!" or "?" before a space.
_SENTENCE_END = re.compile(r"[।\n]|[.!?](?=\s|$)")


@dataclass(frozen=True, slots=True)
class Finding:
    type: EntityType
    # As the graph will hold it (normalized), and its key.
    value: str
    key: str
    # As it was written in the text (a domain in its own script, not punycode).
    written: str
    # The sentence around the first place it was found, shortened.
    context: str
    source: str = "rules"
    # The name in English, when the model gave one (AI findings only).
    english: str | None = None


@dataclass(frozen=True, slots=True)
class Findings:
    items: list[Finding]
    # Person-related values left out because the case does not allow them.
    person_skipped: int
    # More than MAX_FINDINGS were found.
    capped: bool


def clean_text(text: str) -> str:
    """The text with defanged forms read back and Bengali digits as ASCII digits."""
    clean = text.translate(_BENGALI_DIGITS)
    for pattern, replacement in _REFANG:
        clean = pattern.sub(replacement, clean)
    return clean


def context_at(text: str, start: int, end: int) -> str:
    """The sentence around ``text[start:end]``, on one line, at most CONTEXT_CHARS."""
    left = start
    while left > 0 and start - left < CONTEXT_CHARS and not _SENTENCE_END.match(text, left - 1):
        left -= 1
    right = end
    while (
        right < len(text) and right - end < CONTEXT_CHARS and not _SENTENCE_END.match(text, right)
    ):
        right += 1
    if right < len(text) and text[right] in ".!?।":
        right += 1
    snippet = " ".join(text[left:right].split())
    if len(snippet) <= CONTEXT_CHARS:
        return snippet
    middle = " ".join(text[start:end].split())
    room = max(0, (CONTEXT_CHARS - len(middle)) // 2)
    head = " ".join(text[max(left, start - room) : start].split())
    tail = " ".join(text[end : min(right, end + room)].split())
    return f"…{head} {middle} {tail}…".replace("  ", " ")


def _strip_trailing(value: str) -> str:
    # A URL may end in ")" when it has an opening one; otherwise brackets are prose.
    while value and value[-1] in _TRAILING:
        if value[-1] == ")" and value.count("(") >= value.count(")"):
            break
        value = value[:-1]
    return value


def _candidates(text: str) -> Iterator[tuple[EntityType, str, int, int]]:
    """(type, raw value, start, end), URLs and emails first so their parts are not repeated."""
    taken: list[tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return all(end <= a or start >= b for a, b in taken)

    for match in _URL.finditer(text):
        value = _strip_trailing(match.group())
        taken.append((match.start(), match.start() + len(value)))
        yield EntityType.URL, value, match.start(), match.start() + len(value)
    for match in _EMAIL.finditer(text):
        if free(match.start(), match.end()):
            taken.append(match.span())
            yield EntityType.EMAIL, match.group(), match.start(), match.end()
    for match in _NETBLOCK.finditer(text):
        if free(*match.span()):
            taken.append(match.span())
            yield EntityType.NETBLOCK, match.group(), *match.span()
    for match in _IPV4.finditer(text):
        if free(*match.span()):
            taken.append(match.span())
            yield EntityType.IP_ADDRESS, match.group(), *match.span()
    for match in _IPV6.finditer(text):
        value = match.group()
        if not free(*match.span()) or value.count(":") < 2:
            continue
        address, _, prefix = value.partition("/")
        try:
            ipaddress.IPv6Address(address)
        except ValueError:
            continue
        taken.append(match.span())
        kind = EntityType.NETBLOCK if prefix else EntityType.IP_ADDRESS
        yield kind, value, *match.span()
    for match in _ASN.finditer(text):
        if free(*match.span()):
            yield EntityType.ASN, f"AS{match.group(1)}", *match.span()
    for match in _DOMAIN.finditer(text):
        if not free(*match.span()):
            continue
        value = match.group()
        labels = value.lower().split(".")
        if len(labels) == 2 and labels[1] in _FILE_EXTENSIONS:
            continue
        yield EntityType.DOMAIN, value, *match.span()


def find_entities(text: str, *, allow_person: bool) -> Findings:
    """Entities in ``text`` that the graph accepts, each once, in order of appearance."""
    clean = clean_text(text)
    seen: set[str] = set()
    items: list[Finding] = []
    person_skipped = 0
    skipped_keys: set[str] = set()
    capped = False
    for entity_type, raw, start, end in sorted(_candidates(clean), key=lambda c: c[2]):
        try:
            entity = build_entity(entity_type, raw)
        except (NormalizationError, ValueError):
            continue
        if entity_type == EntityType.DOMAIN and registrable_domain(entity.value) is None:
            continue
        if entity.key in seen or entity.key in skipped_keys:
            continue
        if sensitivity_of(entity_type) == Sensitivity.PERSON and not allow_person:
            skipped_keys.add(entity.key)
            person_skipped += 1
            continue
        if len(items) == MAX_FINDINGS:
            capped = True
            break
        seen.add(entity.key)
        written = clean[start:end] if entity_type != EntityType.ASN else entity.value
        items.append(
            Finding(entity_type, entity.value, entity.key, written, context_at(clean, start, end))
        )
    return Findings(items, person_skipped, capped)


__all__ = [
    "CONTEXT_CHARS",
    "MAX_FINDINGS",
    "MAX_TEXT_CHARS",
    "Finding",
    "Findings",
    "clean_text",
    "context_at",
    "find_entities",
]
