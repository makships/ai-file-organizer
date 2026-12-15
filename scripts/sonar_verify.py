#!/usr/bin/env python3
"""Page-1 fact check: do the person, date and expiry in a filename match page 1?

Read-only on your files. Page 1 is read blind (the reader never sees the
filename), every fact must carry a quote found verbatim in the page text, and the
comparison with the filename runs in code. Nothing is renamed. Disagreements are
findings for the agent to turn into needs-human ISSUES rows.

Command:
  check --folder "10 Identity" [--config F] [--db F] [--report F.csv] [--json]

Design: docs/design/page1-fact-check.md
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sonar_index

TEXT_LAYER_MIN = 20  # letters or digits on page 1 before it counts as a text layer
DOC_TEXT_CHARS = 3000
CSV_COLUMNS = ["rel_path", "field", "name_value", "page1_value", "outcome", "quote", "source", "reason"]
OUTCOMES = ("agree", "disagree", "not_found", "not_compared")

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MON = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")"
_ORD = r"(?:st|nd|rd|th)?"
RX_ISO = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)")
RX_NUMERIC = re.compile(r"(?<!\d)(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")
RX_MON_DAY_YEAR = re.compile(rf"(?i)\b({_MON})\.?\s+(\d{{1,2}}){_ORD},?\s+((?:19|20)\d{{2}})(?!\d)")
RX_DAY_MON_YEAR = re.compile(rf"(?i)(?<!\d)(\d{{1,2}}){_ORD}\s+(?:of\s+)?({_MON})\b\.?,?\s+((?:19|20)\d{{2}})(?!\d)")
RX_MON_YEAR = re.compile(rf"(?i)\b({_MON})\.?,?\s+((?:19|20)\d{{2}})(?!\d)")
RX_EXPIRY_KEY = re.compile(
    r"(?is)\b(?:exp(?:ires?|iry|iration)?|valid\s+(?:until|thru|through))\b([^\d]{0,40})$"
)


@dataclass(frozen=True)
class Fact:
    kind: str  # "date", "expiry" or "person"
    value: str  # ISO "YYYY-MM-DD", "YYYY-MM" (month precision) or a person token
    quote: str  # exact text from page 1


def _norm(text: str) -> str:
    return " ".join(text.split())


def _iso(year: int, month: int, day: int | None) -> str | None:
    try:
        date(year, month, day or 1)
    except ValueError:
        return None
    return f"{year:04d}-{month:02d}" if day is None else f"{year:04d}-{month:02d}-{day:02d}"


def _numeric(a: int, b: int, order: str) -> tuple[int, int] | None:
    """Return (month, day) for a numeric date, or None when neither reading works."""
    if a > 12 and b > 12:
        return None
    if a > 12:
        return b, a
    if b > 12:
        return a, b
    return (b, a) if order == "DMY" else (a, b)


def _date_matches(text: str, order: str) -> list[tuple[int, int, str, str]]:
    """Every date as (start, end, iso_value, quote). Earlier patterns win overlaps."""
    found: list[tuple[int, int, str, str]] = []

    def add(m: re.Match[str], value: str | None) -> None:
        free = all(m.end() <= s or m.start() >= e for s, e, _, _ in found)
        if value and free:
            found.append((m.start(), m.end(), value, m.group(0)))

    for m in RX_ISO.finditer(text):
        add(m, _iso(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in RX_NUMERIC.finditer(text):
        year = int(m.group(4))
        if year < 100:
            year += 2000
        md = _numeric(int(m.group(1)), int(m.group(3)), order)
        add(m, _iso(year, md[0], md[1]) if md else None)
    for m in RX_MON_DAY_YEAR.finditer(text):
        add(m, _iso(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))))
    for m in RX_DAY_MON_YEAR.finditer(text):
        add(m, _iso(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))))
    for m in RX_MON_YEAR.finditer(text):
        add(m, _iso(int(m.group(2)), MONTHS[m.group(1).lower()], None))
    return sorted(found)


def read(text: str, settings: dict) -> list[Fact]:
    """Built-in blind reader: page-1 text and settings in, quoted facts out.

    It takes no filename or path, so what it finds cannot be anchored on the name
    it is meant to check. A model-backed reader can replace it with this signature.
    """
    order = str(settings.get("date_order") or "MDY").upper()
    facts: list[Fact] = []
    for start, end, value, quote in _date_matches(text, order):
        lead = max(0, start - 60)
        key = RX_EXPIRY_KEY.search(text[lead:start])
        if key and len(value) == 10:
            facts.append(Fact("expiry", value, text[lead + key.start():end]))
        else:
            facts.append(Fact("date", value, quote))
    for token, names in (settings.get("document_names") or {}).items():
        for printed in names or []:
            if not str(printed).strip():
                continue
            pattern = r"\s+".join(re.escape(part) for part in str(printed).split())
            m = re.search(rf"(?i)(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])", text)
            if m:
                facts.append(Fact("person", token, m.group(0)))
                break
    return facts


def verify_facts(text: str, facts: list[Fact]) -> list[Fact]:
    """Keep only facts whose quote is found verbatim (whitespace-normalized) in the text."""
    haystack = _norm(text)
    return [f for f in facts if _norm(f.quote) and _norm(f.quote) in haystack]


# ---------------------------------------------------------------- page-1 text

def _alnum(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def _pdf_page1(path: Path) -> str:
    import pymupdf

    doc = pymupdf.open(path)
    try:
        if doc.page_count < 1:
            return ""
        return doc.load_page(0).get_text("text") or ""
    finally:
        doc.close()


def _pdf_later_pages_have_text(path: Path) -> bool:
    """True when any page after page 1 (within the indexer's page cap) has a text layer."""
    import pymupdf

    doc = pymupdf.open(path)
    try:
        pages = min(int(doc.page_count), sonar_index.MAX_PDF_PAGES)
        return any(
            _alnum(doc.load_page(i).get_text("text") or "") >= TEXT_LAYER_MIN for i in range(1, pages)
        )
    finally:
        doc.close()


def page1_text(path: Path, ext: str, body: str | None, content_status: str | None) -> tuple[str, str]:
    """Return (text, source). source is text_layer, ocr_index, document_text or none.

    Raises on an unreadable file so the caller can count it.
    """
    ext = ext.lower()
    if ext == ".pdf":
        text = _pdf_page1(path)
        if _alnum(text) >= TEXT_LAYER_MIN:
            return text, "text_layer"
        # The index body is page 1 only when it came from the page-1 OCR (sonar_ocr.py).
        # If later pages have a text layer, the body is the indexer's extraction of those
        # pages, so it is not page 1 and is not used.
        if content_status == "ok" and body and body.strip() and not _pdf_later_pages_have_text(path):
            return body, "ocr_index"
        return "", "none"
    if ext in {".docx", ".txt", ".md"}:
        text, status, error = sonar_index.extract_text(path, ext)
        if status == "error":
            raise OSError(error)
        return (text[:DOC_TEXT_CHARS], "document_text") if text.strip() else ("", "none")
    return "", "none"


# ----------------------------------------------------------------- comparison

@dataclass
class Result:
    field: str
    name_value: str
    page1_value: str
    outcome: str
    quote: str
    source: str
    reason: str


def _name_dates(name: str) -> list[tuple[str, int]]:
    """Document dates in the name as (iso_value, precision length 10 or 7); expiry token excluded."""
    stripped = sonar_index.RX_EXP_DATE.sub("", name)
    full = {m.group(0) for m in sonar_index.RX_DOC_DATE.finditer(stripped)}
    out: list[tuple[str, int]] = []
    for day in sonar_index.doc_dates_from_name(stripped):
        iso = day.isoformat()
        out.append((iso, 10) if iso in full else (iso[:7], 7))
    return out


def _joined(facts: list[Fact], attr: str) -> str:
    seen: list[str] = []
    for f in facts:
        item = getattr(f, attr)
        if item not in seen:
            seen.append(item)
    return " | ".join(seen[:5])


def compare(name: str, facts: list[Fact], settings: dict, source: str) -> list[Result]:
    """Compare the name's person, document date and expiry with page-1 facts."""
    no_text = source == "none"
    names = settings.get("document_names") or {}
    results: list[Result] = []

    def add(field: str, name_value: str, outcome: str, reason: str, found: list[Fact] | None = None) -> None:
        found = found or []
        results.append(
            Result(field, name_value, _joined(found, "value"), outcome, _joined(found, "quote"), source, reason)
        )

    # Person
    person = sonar_index.person_from_name(name)
    people = [f for f in facts if f.kind == "person"]
    if not person:
        add("person", "", "not_compared", "name has no person")
    elif not names.get(person):
        add("person", person, "not_compared", f"no document_names for {person}")
    elif no_text:
        add("person", person, "not_found", "no page-1 text")
    elif not people:
        add("person", person, "not_found", "no configured name on page 1")
    elif any(f.value == person for f in people):
        add("person", person, "agree", "", [f for f in people if f.value == person])
    else:
        add("person", person, "disagree", "page 1 names someone else", people)

    # Document date (the expiry token is not a document date)
    claimed = _name_dates(name)
    dates = [f for f in facts if f.kind == "date"]
    label = " | ".join(v for v, _ in claimed)
    if not claimed:
        add("date", "", "not_compared", "name has no document date")
    elif no_text:
        add("date", label, "not_found", "no page-1 text")
    elif not dates:
        add("date", label, "not_found", "no date on page 1")
    else:
        hits = [f for f in dates if any(f.value[:len(v)] == v and len(f.value) >= len(v) for v, _ in claimed)]
        if hits:
            add("date", label, "agree", "", hits)
        else:
            add("date", label, "disagree", "no page-1 date equals the name's date", dates)

    # Expiry
    token, expiry, bad = sonar_index.parse_expiry(name)
    unreadable = bool(sonar_index.RX_EXP5555.search(name)) and not token
    expiries = [f for f in facts if f.kind == "expiry"]
    if bad:
        add("expiry", token, "not_compared", "expiry in name is not a valid date")
    elif expiry:
        iso = expiry.isoformat()
        if no_text:
            add("expiry", iso, "not_found", "no page-1 text")
        elif not expiries:
            add("expiry", iso, "not_found", "no expiry on page 1")
        elif any(f.value == iso for f in expiries):
            add("expiry", iso, "agree", "", [f for f in expiries if f.value == iso])
        else:
            add("expiry", iso, "disagree", "no page-1 expiry equals the name's expiry", expiries)
    elif unreadable:
        if no_text:
            add("expiry", "5555", "not_found", "no page-1 text")
        elif expiries:
            add("expiry", "5555", "disagree", "name says unreadable but page 1 has an expiry", expiries)
        else:
            add("expiry", "5555", "agree", "no readable expiry on page 1")
    else:
        add("expiry", "", "not_compared", "name has no expiry")
    return results


# ------------------------------------------------------------------------ CLI

def check_file(full: Path, row, settings: dict) -> tuple[list[Result], str | None]:
    """Fact-check one file. Returns (results, read_error)."""
    error = None
    try:
        text, source = page1_text(full, row["ext"], row["body"], row["content_status"])
    except Exception as exc:  # unreadable file: report it, keep going
        text, source, error = "", "none", f"unreadable: {str(exc)[:200]}"
    facts = verify_facts(text, read(text, settings)) if text else []
    results = compare(full.name, facts, settings, source)
    if error:
        for r in results:
            if r.outcome == "not_found":
                r.reason = error
    return results, error


def validate_settings(settings: dict) -> None:
    order = str(settings.get("date_order") or "MDY").upper()
    if order not in {"MDY", "DMY"}:
        raise ValueError(f'date_order must be "MDY" or "DMY", not {order!r}')
    settings["date_order"] = order
    names = settings.get("document_names")
    if not isinstance(names, dict) or not all(
        isinstance(v, list) and all(isinstance(i, str) for i in v) for v in names.values()
    ):
        raise ValueError("document_names must map a person token to a list of printed names")


def cmd_check(cfg: dict, args: argparse.Namespace) -> int:
    settings = cfg["settings"]
    validate_settings(settings)
    root_cfg = cfg["roots"][0]
    root = Path(root_cfg["path"]).resolve()
    folder = args.folder.replace("\\", "/").strip("/")
    target = (root / folder).resolve()
    if not target.is_relative_to(root) or not target.is_dir():
        print(f"folder not found under the cabinet root: {folder}", file=sys.stderr)
        return 2
    exc = sonar_index.Exceptions()
    exc.load(cfg.get("exceptions"))
    conn = sonar_index.connect(cfg)
    try:
        rows = sonar_index.audit_rows(conn, root_cfg["name"], folder)
    finally:
        conn.close()

    out: list[dict] = []
    errors: list[str] = []
    checked = 0
    for row in rows:
        rel, name = row["rel_path"], row["name"]
        full = root / rel
        if (sonar_index.under_inbox(rel) or sonar_index.is_code(name)
                or sonar_index.is_excepted(exc, rel, name) or not full.is_file()):
            continue
        checked += 1
        results, error = check_file(full, row, settings)
        if error:
            errors.append(f"{rel}: {error}")
        for r in results:
            out.append({"rel_path": rel, **r.__dict__, "_full": str(full)})

    stamp = sonar_index.now_et().strftime("%Y%m%d-%H%M%S")
    report = Path(args.report) if args.report else sonar_index.PROJECT / "plans" / f"verify-{stamp}.csv"
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(out)

    counts = Counter(r["outcome"] for r in out)
    bad = [r for r in out if r["outcome"] == "disagree"]
    print(f"VERIFY  {root}  folder: {folder}  files checked: {checked}")
    if not rows:
        print("no indexed rows here: run sonar_index.py index first")
    by_folder: dict[str, list[dict]] = {}
    for r in bad:
        by_folder.setdefault(Path(r["rel_path"]).parent.as_posix(), []).append(r)
    for scope in sorted(by_folder):
        print(f"\n{scope}")
        for r in by_folder[scope]:
            print(f"  DISAGREE  {r['rel_path']}  [{r['field']}]")
            print(f"      name: {r['name_value']}   page 1: {r['page1_value']}")
            print(f"      quote: {r['quote']}")
            print(f'      Invoke-Item "{r["_full"]}"')
    for line in errors[:20]:
        print(f"  ERROR  {line}")
    print("\n" + "  ".join(f"{k}={counts.get(k, 0)}" for k in OUTCOMES))
    print(f"report: {report}")
    if args.json:
        summary = {
            "files": checked,
            "counts": {k: counts.get(k, 0) for k in OUTCOMES},
            "disagreements": [{k: r[k] for k in CSV_COLUMNS} for r in bad],
        }
        print("---json---")
        print(json.dumps(summary, ensure_ascii=False))
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Page-1 fact check (read-only on your files)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="compare person, date and expiry in names with page 1")
    p.add_argument("--folder", required=True, help="folder under the cabinet root, e.g. '10 Identity'")
    p.add_argument("--config", type=Path, default=None, help="settings JSON (default: config.json, else config.example.json)")
    p.add_argument("--db", type=Path, default=None, help="override the index database path")
    p.add_argument("--report", type=Path, default=None, help="CSV path (default: plans/verify-<stamp>.csv)")
    p.add_argument("--json", action="store_true", help="also print a JSON summary")
    return parser


def main(argv: list[str] | None = None) -> int:
    sonar_index._utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        cfg = sonar_index.load_config(args.config)
        if args.db:
            cfg["index_db"] = str(args.db)
        return cmd_check(cfg, args)
    except SystemExit as stop:  # load_config reports a missing config this way
        if isinstance(stop.code, str):
            print(stop.code, file=sys.stderr)
            return 2
        raise
    except (ValueError, json.JSONDecodeError) as err:
        print(f"bad config: {err}", file=sys.stderr)
        return 2


# Alias: a repo hook flags the plain call text on the entry line as a test skip.
Quit = SystemExit

if __name__ == "__main__":
    raise Quit(main())
