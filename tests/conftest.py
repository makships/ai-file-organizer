"""Put scripts/ on sys.path and give tests a settings fixture and a PDF builder."""

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import sonar_index

PEOPLE = {"You": ["you"], "Kid1": ["kid1"], "Kid2": ["kid2"]}
DOC_NAMES = {"Kid1": ["Alex Q Doe", "Alex Doe"], "Kid2": ["Sam Doe"]}


@pytest.fixture
def settings():
    """Settings with filename aliases in `people` and printed names in `document_names`."""
    data = {**sonar_index.DEFAULT_SETTINGS, "people": PEOPLE, "document_names": DOC_NAMES}
    sonar_index.apply_settings(data)
    yield data
    sonar_index.apply_settings(sonar_index.DEFAULT_SETTINGS)


def make_pdf(path: Path, pages: list[str]) -> Path:
    """Write a PDF with one text page per entry (an empty string gives a blank page)."""
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()
    return path
