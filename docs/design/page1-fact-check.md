# Page-1 fact check (design)

## Problem

The audit (`sonar_index.py audit`) checks that a name has the right **shape**. It cannot tell that the
facts in the name are **true**. `Kid1_Dental_2025-03-01_Checkup.pdf` passes even when page 1 says
Kid2 and 2025-03-10. README section 5 records exactly this failure ("a vital record everyone knew was
one kid's turned out to belong to the other"). Today the only guard is the agent's prompt.

## Approach: read blind, verify the quote, compare in code

1. **Read page 1 blind.** A reader gets page-1 text and the settings, never the filename or path, so
   what it finds cannot be anchored on the name it is meant to check.
2. **Every fact carries a quote.** A fact is kept only if its quote is found verbatim in the page-1
   text (whitespace-normalized). Built-in reader: deterministic patterns, no model, nothing leaves the
   PC. The reader is a plain function `read(text, settings) -> list[Fact]`, so a model-backed reader
   can be added later and goes through the same quote check.
3. **Compare in code.** The filename's claims (person, document date, expiry) are compared with the
   facts. Outcomes: `agree`, `disagree`, `not_found` (page 1 has no fact of that kind),
   `not_compared` (the name makes no such claim, or no names are configured for the check).
4. **Report, never act.** Read-only on user files. Disagreements become rows the agent turns into
   `needs-human` ISSUES with the quote as evidence. Nothing is renamed by this tool.

## Page-1 text

| File | Page-1 text from | `source` |
|---|---|---|
| PDF with a text layer on page 1 (>= 20 letters or digits) | page 1 only, read with PyMuPDF | `text_layer` |
| PDF whose page 1 has no text layer | the index row's `body` when `content_status = ok` (sonar_ocr.py stores page-1 OCR there) | `ocr_index` |
| `.docx`, `.txt`, `.md` | the first 3,000 characters of the document text | `document_text` |
| Anything else, or nothing readable | none: every check is `not_found`, reason `no page-1 text` | `none` |

The index `body` of a digital PDF holds up to 50 pages with no page markers, so it is never used as
page 1 for a PDF that has a text layer.

## Facts the built-in reader finds

- **Dates**, each with its exact quote: ISO `2025-03-01`; numeric `03/01/2025`, `3/1/25`, `03-01-2025`,
  `03.01.2025`; month names `March 1, 2025`, `Mar 1 2025`, `1 March 2025`, `March 2025` (month
  precision). Numeric dates follow `date_order` in settings (`MDY` default, or `DMY`); when one part is
  over 12 the order is unambiguous. Two-digit years are 20YY. Impossible dates (`02/30/2025`) are dropped.
- **Expiry dates**: a date within 40 characters after `exp`, `expires`, `expiry`, `expiration`,
  `valid until`, `valid thru`/`through` (case-insensitive). Kind `expiry`, not `date`.
- **People**: whole-word, case-insensitive matches of `document_names` in settings, a new optional map
  from person token to the names as printed on documents (`{"Kid1": ["Alex Q Doe", "Alex Doe"]}`). The
  filename aliases in `people` are never used here: `you` or `kid1` would match ordinary words. A person
  with no `document_names` is `not_compared`.

## Comparison rules

| Claim in the name | Read with | agree when | disagree when |
|---|---|---|---|
| Person | `person_from_name` | the person is among the people found | people were found and that person is not one of them |
| Document date | `doc_dates_from_name`, the expiry token excluded | a page-1 date equals it at the name's precision (day, month, year) | page-1 dates exist and none equal it |
| Expiry `EXP_YYYY-MM-DD` | `parse_expiry` | an expiry fact equals it | expiry facts exist and none equal it |
| Expiry `EXP_5555` | `parse_expiry` | page 1 has no expiry fact | page 1 has one (the expiry was readable after all; it is the suggestion) |

A `disagree` row carries the page-1 values found (the suggestion) and their quotes.

## Interface

```
python scripts/sonar_verify.py check --folder "10 Identity" [--config F] [--db F] [--report F.csv] [--json]
```

- Reads index rows under the folder (cabinet root), resolves each file on disk, skips files that are
  missing, excepted, code, or under `00 Inbox`.
- Prints disagreements first, grouped by folder, each with the quote and an `Invoke-Item "<path>"`
  line, then counts per outcome.
- Writes a CSV (default `plans/verify-<yyyyMMdd-HHmmss>.csv`): `rel_path, field, name_value,
  page1_value, outcome, quote, source, reason`.
- Exit 0 when it ran (disagreements are findings, not errors), 1 on unreadable files or walk errors,
  2 on bad arguments or config.

## Not in this slice

A model-backed reader; check.ps1 and ssort integration; renames; document type checks.
