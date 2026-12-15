"""Zbiór formularzy testowych pod F12 (tests/data/formularze) – spójność plików z oczekiwanymi wynikami."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[1] / "data" / "formularze"
DANE = json.loads((FOLDER / "oczekiwane.json").read_text(encoding="utf-8"))
FORMULARZE = DANE["formularze"]
KRYTERIUM = re.compile(r"^\d\.\d{1,2}\.\d{1,2}$")


class _Id(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.formularze, self.lang = set(), 0, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "form":
            self.formularze += 1
        if tag == "html":
            self.lang = a.get("lang")


def _parsuj(plik):
    p = _Id()
    p.feed((FOLDER / plik).read_text(encoding="utf-8"))
    return p


def test_every_html_file_is_described():
    pliki = sorted(p.name for p in FOLDER.glob("*.html"))
    assert pliki == sorted(f["plik"] for f in FORMULARZE)
    assert len(pliki) >= 6


@pytest.mark.parametrize("formularz", FORMULARZE, ids=lambda f: f["plik"])
def test_form_entry_is_consistent(formularz):
    strona = _parsuj(formularz["plik"])
    assert strona.formularze == 1 and strona.lang == "pl"
    assert formularz["stan"] in ("po_wyslaniu", "interaktywny")
    assert formularz["bez_problemow"] is (not formularz["oczekiwane"])
    for problem in formularz["oczekiwane"]:
        assert KRYTERIUM.match(problem["kryterium"]) and problem["kryterium"] in DANE["kryteria"]
        assert problem["wykrywa"] in ("axe", "reguly", "ai", "reczne")
        assert problem["problem"]
        if problem["pole"].startswith("#"):
            assert problem["pole"][1:] in strona.ids, f"{formularz['plik']}: brak elementu {problem['pole']}"
