"""Oczekiwane wyniki F17/F18 dla stron testowych (tests/data/deklaracje-oczekiwane.json) – bez sieci."""

import json
from datetime import date
from pathlib import Path

import pytest

from audytor.deklaracja import find_in_html, waliduj_deklaracje

DATA = Path(__file__).resolve().parents[1] / "data"
OCZEKIWANE = json.loads((DATA / "deklaracje-oczekiwane.json").read_text(encoding="utf-8"))
DZIS = date.fromisoformat(OCZEKIWANE["data_walidacji"])
STRONY = OCZEKIWANE["strony"]


def _strona(sciezka: str) -> tuple[str, str | None]:
    """HTML i adres: folder migawki (dom.html + meta.json) albo plik .html."""
    p = DATA / sciezka
    if p.is_dir():
        meta = json.loads((p / "meta.json").read_text(encoding="utf-8"))
        return (p / meta["files"]["dom"]).read_text(encoding="utf-8"), meta["final_url"]
    return p.read_text(encoding="utf-8"), None


def test_dataset_has_5_to_10_pages_with_validation():
    assert 5 <= len(STRONY) <= 10
    assert sum(1 for s in STRONY if s["walidacja"]) >= 5


@pytest.mark.parametrize("strona", [s for s in STRONY if s["strona_glowna"]], ids=lambda s: s["nazwa"])
def test_declaration_found_on_home_page(strona):
    html, url = _strona(strona["strona_glowna"])
    wynik = find_in_html(html, url)
    assert wynik.found
    assert wynik.declaration_url == strona["deklaracja_url"]
    assert wynik.method == strona["metoda"]


@pytest.mark.parametrize("strona", [s for s in STRONY if s["walidacja"]], ids=lambda s: s["nazwa"])
def test_validation_matches_expected(strona):
    html, url = _strona(strona["strona_deklaracji"])
    wynik = waliduj_deklaracje(html, url, dzis=DZIS)
    oczekiwane = strona["walidacja"]
    assert wynik.ocena == oczekiwane["ocena"]
    assert wynik.struktura == oczekiwane["struktura"]
    assert wynik.stan_zgodnosci == oczekiwane["stan_zgodnosci"]
    if "bledy" in oczekiwane:
        assert sorted(s.kod for s in wynik.bledy) == sorted(oczekiwane["bledy"])
        assert sorted(s.kod for s in wynik.ostrzezenia) == sorted(oczekiwane["ostrzezenia"])
