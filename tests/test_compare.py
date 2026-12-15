"""Comparison rules: agree, disagree, not_found, not_compared."""

import sonar_verify as sv


def facts(*items):
    return [sv.Fact(k, v, q) for k, v, q in items]


def by_field(results):
    return {r.field: r for r in results}


def run(name, found, settings, source="text_layer"):
    return by_field(sv.compare(name, found, settings, source))


def test_person_agree_and_disagree_with_suggestion(settings):
    name = "Kid1_Dental_2025-03-01_Checkup.pdf"
    ok = run(name, facts(("person", "Kid1", "Alex Doe")), settings)["person"]
    assert (ok.outcome, ok.quote) == ("agree", "Alex Doe")
    bad = run(name, facts(("person", "Kid2", "Sam Doe")), settings)["person"]
    assert (bad.outcome, bad.page1_value, bad.quote) == ("disagree", "Kid2", "Sam Doe")


def test_person_not_found_and_not_compared(settings):
    assert run("Kid1_Dental.pdf", [], settings)["person"].outcome == "not_found"
    assert run("Parents_Dental.pdf", [], settings)["person"].outcome == "not_compared"  # no document_names
    assert run("2025-03-01_Bank_Statement.pdf", [], settings)["person"].outcome == "not_compared"
    assert run("Kid1_Dental.pdf", [], settings, "none")["person"].reason == "no page-1 text"


def test_date_agree_disagree_day_precision(settings):
    name = "Kid1_Dental_2025-03-01_Checkup.pdf"
    ok = run(name, facts(("date", "2025-03-01", "03/01/2025")), settings)["date"]
    assert ok.outcome == "agree"
    bad = run(name, facts(("date", "2025-03-10", "03/10/2025")), settings)["date"]
    assert (bad.outcome, bad.name_value, bad.page1_value) == ("disagree", "2025-03-01", "2025-03-10")
    # A month-only fact cannot confirm a day.
    assert run(name, facts(("date", "2025-03", "March 2025")), settings)["date"].outcome == "disagree"


def test_date_month_precision(settings):
    name = "Kid1_Dental_2025-03_Checkup.pdf"
    assert run(name, facts(("date", "2025-03-14", "x")), settings)["date"].outcome == "agree"
    assert run(name, facts(("date", "2025-04-14", "x")), settings)["date"].outcome == "disagree"


def test_date_not_found_and_not_compared(settings):
    assert run("Kid1_Dental_2025-03-01.pdf", [], settings)["date"].outcome == "not_found"
    assert run("Kid1_Dental.pdf", [], settings)["date"].outcome == "not_compared"
    assert run("Kid1_Dental_2025-03-01.pdf", [], settings, "none")["date"].reason == "no page-1 text"


def test_exp_date_is_not_a_document_date(settings):
    name = "Kid1_Passport_EXP_2030-01-31.pdf"
    got = run(name, facts(("date", "2020-05-05", "x"), ("expiry", "2030-01-31", "Expires 2030-01-31")), settings)
    assert got["date"].outcome == "not_compared"
    assert got["expiry"].outcome == "agree"


def test_expiry_agree_disagree_not_found(settings):
    name = "Kid1_Passport_EXP_2030-01-31.pdf"
    assert run(name, [], settings)["expiry"].outcome == "not_found"
    bad = run(name, facts(("expiry", "2031-01-31", "Expires 2031-01-31")), settings)["expiry"]
    assert (bad.outcome, bad.page1_value, bad.quote) == ("disagree", "2031-01-31", "Expires 2031-01-31")
    assert run("Kid1_Passport.pdf", [], settings)["expiry"].outcome == "not_compared"


def test_exp_5555_with_and_without_a_readable_expiry(settings):
    name = "Kid1_License_EXP_5555.pdf"
    assert run(name, [], settings)["expiry"].outcome == "agree"
    found = facts(("expiry", "2031-02-03", "Expires 02/03/2031"))
    got = run(name, found, settings)["expiry"]
    assert (got.outcome, got.page1_value) == ("disagree", "2031-02-03")  # the suggestion
    assert run(name, [], settings, "none")["expiry"].outcome == "not_found"
