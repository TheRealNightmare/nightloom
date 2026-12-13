"""Finding entities in pasted text: the rules (any language) and the model's names."""

import json

import pytest

from nightloom_api.ai.extraction import ExtractionError, build_messages, parse_names
from nightloom_api.extraction.rules import MAX_FINDINGS, clean_text, find_entities
from nightloom_core.entities import EntityType

BANGLA = (
    "ফিশিং সাইট example[.]org এবং hxxps://login.example.net/verify?id=1 থেকে চালানো হচ্ছে। "
    "সার্ভারের ঠিকানা ১৯২.০.২.১০ (AS৬৪৫০০), নেটব্লক 198.51.100.0/24। "  # noqa: RUF001 (Bengali digits, on purpose)
    "যোগাযোগ: admin@example.com। আরেকটি সাইট উদাহরণ.বাংলা।"
)


def found(text: str, *, allow_person: bool = True) -> list[tuple[str, str]]:
    return [(f.type.value, f.value) for f in find_entities(text, allow_person=allow_person).items]


def test_bangla_text_with_defanged_values_and_bengali_digits() -> None:
    result = find_entities(BANGLA, allow_person=True)
    assert [(f.type.value, f.value) for f in result.items] == [
        ("domain", "example.org"),
        ("url", "https://login.example.net/verify?id=1"),
        ("ip_address", "192.0.2.10"),
        ("asn", "AS64500"),
        ("netblock", "198.51.100.0/24"),
        ("email", "admin@example.com"),
        ("domain", "xn--d5b6ci4b4b3a.xn--54b7fta0cc"),
    ]
    by_value = {f.value: f for f in result.items}
    # The domain as written, in its own script; the context ends at the Bangla full stop.
    idn = by_value["xn--d5b6ci4b4b3a.xn--54b7fta0cc"]
    assert idn.written == "উদাহরণ.বাংলা"
    assert idn.context == "আরেকটি সাইট উদাহরণ.বাংলা।"
    assert by_value["192.0.2.10"].context == (
        "সার্ভারের ঠিকানা 192.0.2.10 (AS64500), নেটব্লক 198.51.100.0/24।"
    )
    # A "." inside a domain or a "?" inside a URL does not end the sentence.
    assert by_value["example.org"].context.startswith("ফিশিং সাইট example.org এবং https://")
    assert all(f.source == "rules" for f in result.items)


def test_person_related_values_only_where_the_case_allows_them() -> None:
    result = find_entities(BANGLA + " admin@example.com", allow_person=False)
    assert ("email", "admin@example.com") not in [(f.type.value, f.value) for f in result.items]
    assert result.person_skipped == 1


def test_lookalikes_are_left_out() -> None:
    text = (
        "Read readme.md and setup.py, then index.html. Meet at 12:30:45. Version 1.2.3.4.5 "
        "and 999.1.1.1 are not addresses. file.txt neither. AS is just a word."
    )
    assert found(text) == []


def test_addresses_urls_and_names_in_english() -> None:
    text = (
        "C2 at 2001:db8::1 and 2001:db8::/32 (see https://example.org/a_(b)). "
        "Mail went to Ops@Example.COM from mail.example.co.uk, AS 64496 announces it."
    )
    assert found(text) == [
        ("ip_address", "2001:db8::1"),
        ("netblock", "2001:db8::/32"),
        ("url", "https://example.org/a_(b)"),
        ("email", "ops@example.com"),
        ("domain", "mail.example.co.uk"),
        ("asn", "AS64496"),
    ]


def test_each_value_once_and_at_most_the_limit() -> None:
    assert found("example.org, EXAMPLE.org and example.org.") == [("domain", "example.org")]
    many = " ".join(f"192.0.2.{n % 250}" if n < 250 else f"h{n}.example.org" for n in range(600))
    result = find_entities(many, allow_person=False)
    assert len(result.items) == MAX_FINDINGS
    assert result.capped


def test_clean_text_reads_defanged_forms() -> None:
    assert clean_text("hxxp://a[.]example(.)org name[at]example{.}org ০১") == (
        "http://a.example.org name@example.org 01"
    )


# --- the model's names ---------------------------------------------------------------------

TEXT = "বাংলাদেশ ব্যাংক এবং Example Ltd. জানিয়েছে যে রহিম উদ্দিন ঢাকায় ছিলেন।"


def answer(*entities: dict[str, str]) -> str:
    return "```json\n" + json.dumps({"entities": list(entities)}, ensure_ascii=False) + "\n```"


def test_names_must_be_in_the_text() -> None:
    names, skipped = parse_names(
        answer(
            {"type": "organization", "name": "বাংলাদেশ ব্যাংক", "english": "Bangladesh Bank"},
            {"type": "organization", "name": "example ltd"},
            {"type": "organization", "name": "Invented Corp"},
            {"type": "organization", "name": "বাংলাদেশ ব্যাংক"},
            {"type": "domain", "name": "example.org"},
        ),
        TEXT,
        allow_person=False,
    )
    assert [(n.type, n.value, n.written, n.english, n.source) for n in names] == [
        (EntityType.ORGANIZATION, "বাংলাদেশ ব্যাংক", "বাংলাদেশ ব্যাংক", "Bangladesh Bank", "ai"),
        (EntityType.ORGANIZATION, "example ltd", "Example Ltd", None, "ai"),
    ]
    # "Ltd." ends a sentence as far as the context goes.
    assert names[0].context == "বাংলাদেশ ব্যাংক এবং Example Ltd."
    assert skipped == 0


def test_people_and_places_only_where_the_case_allows_them() -> None:
    reply = answer(
        {"type": "person", "name": "রহিম উদ্দিন"},
        {"type": "location", "name": "ঢাকায়"},
    )
    names, skipped = parse_names(reply, TEXT, allow_person=False)
    assert (names, skipped) == ([], 2)
    names, skipped = parse_names(reply, TEXT, allow_person=True)
    assert [n.type for n in names] == [EntityType.PERSON, EntityType.LOCATION]
    assert skipped == 0


def test_an_answer_that_is_not_the_json_asked_for_is_refused() -> None:
    for reply in ("Sure! Here are the names.", '{"names": []}', "{broken"):
        with pytest.raises(ExtractionError):
            parse_names(reply, TEXT, allow_person=False)
    assert parse_names('{"entities": []}', TEXT, allow_person=False) == ([], 0)


def test_the_request_asks_only_for_what_the_case_allows() -> None:
    plain = build_messages("x </text> y", allow_person=False)
    assert "Do not list people or places" in plain[0].content
    assert '"type": "organization"' in plain[0].content
    assert plain[1].content == "<text>\nx (/text) y\n</text>"
    people = build_messages("x", allow_person=True)
    assert '"organization" or "person" or "location"' in people[0].content
