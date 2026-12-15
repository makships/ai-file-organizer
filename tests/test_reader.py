"""The blind reader: dates, expiry, people, blindness and the quote check."""

import inspect

import pytest

import sonar_verify as sv


def dates(text, settings):
    return [(f.value, f.quote) for f in sv.read(text, settings) if f.kind == "date"]


@pytest.mark.parametrize(
    "text, value",
    [
        ("Issued 2025-03-01 here", "2025-03-01"),
        ("Issued 03/01/2025 here", "2025-03-01"),
        ("Issued 3-1-2025 here", "2025-03-01"),
        ("Issued 03.01.2025 here", "2025-03-01"),
        ("Issued 3/1/25 here", "2025-03-01"),
        ("Issued 13/01/2025 here", "2025-01-13"),  # day over 12: unambiguous
        ("Issued 01/13/2025 here", "2025-01-13"),  # month-first still fine
        ("Issued March 1, 2025 here", "2025-03-01"),
        ("Issued Mar 1 2025 here", "2025-03-01"),
        ("Issued 1 March 2025 here", "2025-03-01"),
        ("Issued March 2025 here", "2025-03"),  # month precision
    ],
)
def test_date_forms_with_exact_quote(settings, text, value):
    found = dates(text, settings)
    assert [v for v, _ in found] == [value]
    for _, quote in found:
        assert quote in text


def test_numeric_order_follows_date_order(settings):
    text = "Seen 03/04/2025"
    assert dates(text, {**settings, "date_order": "MDY"})[0][0] == "2025-03-04"
    assert dates(text, {**settings, "date_order": "DMY"})[0][0] == "2025-04-03"


def test_impossible_date_is_dropped(settings):
    assert dates("Seen 02/30/2025 and 31/31/2025", settings) == []


def test_expiry_needs_a_keyword(settings):
    text = "Expires: 01/31/2030\nIssued 01/31/2020"
    facts = sv.read(text, settings)
    expiry = [f for f in facts if f.kind == "expiry"]
    plain = [f for f in facts if f.kind == "date"]
    assert [(f.value, f.quote) for f in expiry] == [("2030-01-31", "Expires: 01/31/2030")]
    assert [f.value for f in plain] == ["2020-01-31"]
    assert all(f.quote in text for f in facts)


def test_plain_date_is_not_an_expiry(settings):
    assert [f.kind for f in sv.read("Born 01/31/2030", settings)] == ["date"]


def test_people_use_document_names_only(settings):
    only_aliases = {**settings, "document_names": {}}
    text = "Thank you for visiting. kid1 and you were here. Alex Doe"
    assert [f for f in sv.read(text, only_aliases) if f.kind == "person"] == []
    people = [f for f in sv.read(text, settings) if f.kind == "person"]
    assert [(f.value, f.quote) for f in people] == [("Kid1", "Alex Doe")]


def test_person_match_is_whole_word_and_case_insensitive(settings):
    assert not [f for f in sv.read("ALEXA DOE", settings) if f.kind == "person"]
    assert [f.value for f in sv.read("name: sam   doe", settings) if f.kind == "person"] == ["Kid2"]


def test_reader_is_blind_by_signature_and_result(settings):
    assert list(inspect.signature(sv.read).parameters) == ["text", "settings"]
    text = "Alex Doe issued 2025-03-01"
    # Same text, same facts, whatever the file is called (the reader cannot even be told).
    assert sv.read(text, settings) == sv.read(text, settings)


def test_fabricated_fact_is_dropped_by_the_quote_check(settings):
    text = "Issued 2025-03-01\nto   Alex\nDoe"
    real = sv.Fact("date", "2025-03-01", "2025-03-01")
    spaced = sv.Fact("person", "Kid1", "Alex Doe")  # whitespace-normalized match
    fake = sv.Fact("date", "2025-03-10", "Issued 2025-03-10")
    empty = sv.Fact("date", "2025-03-10", "  ")
    assert sv.verify_facts(text, [real, spaced, fake, empty]) == [real, spaced]
