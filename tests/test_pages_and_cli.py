"""Page-1 selection and the end-to-end check on a temporary cabinet."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import SCRIPTS, make_pdf

import sonar_verify as sv

ROW_NONE = {"body": None, "content_status": "empty"}


def test_page1_only_for_a_text_layer(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["Visit date 2025-03-01 for Alex Doe", "Other date 2026-07-09 appears here"])
    text, source = sv.page1_text(pdf, ".pdf", "BODY OF PAGES 2026-07-09", "ok")
    assert source == "text_layer"
    assert "2025-03-01" in text and "2026-07-09" not in text


def test_blank_page1_falls_back_to_index_body(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])
    text, source = sv.page1_text(pdf, ".pdf", "OCR text 2025-03-01", "ok")
    assert (text, source) == ("OCR text 2025-03-01", "ocr_index")


def test_blank_page1_with_text_on_later_pages_does_not_use_index_body(tmp_path):
    pdf = make_pdf(tmp_path / "mixed.pdf", ["", "Statement date 2026-07-09 for Alex Doe"])
    text, source = sv.page1_text(pdf, ".pdf", "Statement date 2026-07-09 for Alex Doe", "ok")
    assert (text, source) == ("", "none")


def test_no_text_gives_none(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])
    assert sv.page1_text(pdf, ".pdf", None, "empty") == ("", "none")
    assert sv.page1_text(pdf, ".pdf", "ignored", "empty") == ("", "none")
    image = tmp_path / "x.jpg"
    image.write_bytes(b"\xff\xd8")
    assert sv.page1_text(image, ".jpg", None, None) == ("", "none")


def test_text_files_use_the_first_3000_characters(tmp_path):
    note = tmp_path / "n.txt"
    note.write_text("2025-03-01 " + "x" * 5000, encoding="utf-8")
    text, source = sv.page1_text(note, ".txt", None, None)
    assert source == "document_text" and len(text) == sv.DOC_TEXT_CHARS


def sha_map(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def run_script(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True)


@pytest.fixture
def cabinet(tmp_path):
    root = tmp_path / "cab"
    folder = root / "20 Health"
    make_pdf(folder / "Kid1_Dental_2025-03-01_Checkup.pdf", ["Patient: Alex Doe\nVisit 03/01/2025\nDental checkup"])
    make_pdf(folder / "Kid1_Vaccine_2025-03-01_Record.pdf", ["Patient: Sam Doe\nVisit 03/10/2025\nVaccine record"])
    make_pdf(root / "00 Inbox" / "Kid1_Dental_2025-03-01_Inbox.pdf", ["Patient: Sam Doe 03/10/2025"])
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "cabinet_root": str(root), "review_root": str(tmp_path / "review"), "index_db": str(tmp_path / "i.db"),
        "exceptions": "", "people": {"Kid1": ["kid1"], "Kid2": ["kid2"]},
        "document_names": {"Kid1": ["Alex Doe"], "Kid2": ["Sam Doe"]}, "folders": ["00 Inbox", "20 Health"],
    }), encoding="utf-8")
    return root, config, tmp_path


def test_end_to_end_check_is_read_only_and_finds_the_wrong_person(cabinet):
    root, config, tmp = cabinet
    db, report = tmp / "i.db", tmp / "out" / "verify.csv"
    indexed = run_script("sonar_index.py", "--config", str(config), "--db", str(db), "index")
    assert indexed.returncode == 0, indexed.stdout + indexed.stderr
    before = sha_map(root)

    done = run_script("sonar_verify.py", "check", "--folder", "20 Health", "--config", str(config),
                      "--db", str(db), "--report", str(report))
    assert done.returncode == 0, done.stdout + done.stderr
    assert sha_map(root) == before  # no cabinet file changed

    with report.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == sv.CSV_COLUMNS
        rows = list(reader)
    got = {(r["rel_path"].rsplit("/", 1)[1], r["field"]): r for r in rows}
    assert not any("Inbox" in r["rel_path"] for r in rows)
    assert got[("Kid1_Dental_2025-03-01_Checkup.pdf", "person")]["outcome"] == "agree"
    assert got[("Kid1_Dental_2025-03-01_Checkup.pdf", "date")]["outcome"] == "agree"
    wrong = got[("Kid1_Vaccine_2025-03-01_Record.pdf", "person")]
    assert (wrong["outcome"], wrong["page1_value"], wrong["quote"]) == ("disagree", "Kid2", "Sam Doe")
    assert got[("Kid1_Vaccine_2025-03-01_Record.pdf", "date")]["outcome"] == "disagree"
    assert "DISAGREE" in done.stdout and "Invoke-Item" in done.stdout


def test_cli_exit_codes_and_help(cabinet):
    _, config, tmp = cabinet
    assert run_script("sonar_verify.py", "--help").returncode == 0
    assert run_script("sonar_verify.py", "check", "--help").returncode == 0
    assert run_script("sonar_verify.py", "check").returncode == 2  # --folder missing
    missing = run_script("sonar_verify.py", "check", "--folder", "20 Health", "--config", str(tmp / "nope.json"))
    assert missing.returncode == 2
    nofolder = run_script("sonar_verify.py", "check", "--folder", "99 Nothing", "--config", str(config),
                          "--db", str(tmp / "i.db"), "--report", str(tmp / "r.csv"))
    assert nofolder.returncode == 2
    bad = tmp / "bad.json"
    bad.write_text(json.dumps({"cabinet_root": str(tmp), "date_order": "YMD"}), encoding="utf-8")
    assert run_script("sonar_verify.py", "check", "--folder", ".", "--config", str(bad)).returncode == 2
