"""Oczekiwane wyniki F17/F18 dla stron testowych (tests/data/deklaracje-oczekiwane.json) – bez sieci."""

import json
from datetime import date
from pathlib import Path

import pytest

from audytor.deklaracja import find_in_html, waliduj_deklaracje
from audytor.deklaracja.walidacja import jest_dokumentem

DATA = Path(__file__).resolve().parents[1] / "data"
OCZEKIWANE = json.loads((DATA / "deklaracje-oczekiwane.json").read_text(encoding="utf-8"))
DZIS = date.fromisoformat(OCZEKIWANE["data_walidacji"])
STRONY = OCZEKIWANE["strony"]
WITRYNY = OCZEKIWANE["witryny_gmin"]


def _strona(sciezka: str) -> tuple[str, str | None]:
    """HTML i adres: folder migawki (dom.html + meta.json) albo plik (.html, .pdf)."""
    p = DATA / sciezka
    if p.is_dir():
        meta = json.loads((p / "meta.json").read_text(encoding="utf-8"))
        return (p / meta["files"]["dom"]).read_text(encoding="utf-8"), meta["final_url"]
    return p.read_text(encoding="utf-8"), None


def test_dataset_has_10_to_15_entries_with_expected_results():
    wszystkie = STRONY + WITRYNY
    assert 10 <= len(wszystkie) <= 15
    assert sum(1 for s in STRONY if s["walidacja"]) >= 8
    assert len(WITRYNY) >= 2
    assert len({s["nazwa"] for s in wszystkie}) == len(wszystkie)          # nazwy bez powtórzeń


@pytest.mark.parametrize("strona", STRONY, ids=lambda s: s["nazwa"])
def test_entry_files_exist(strona):
    for klucz in ("strona_glowna", "strona_deklaracji"):
        if strona.get(klucz):
            assert (DATA / strona[klucz]).exists(), strona[klucz]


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
    url = strona.get("adres_deklaracji") or url
    wynik = waliduj_deklaracje(html, url, dzis=DZIS, adres_witryny=strona.get("adres_witryny"))
    oczekiwane = strona["walidacja"]
    assert wynik.ocena == oczekiwane["ocena"]
    assert wynik.struktura == oczekiwane["struktura"]
    assert wynik.stan_zgodnosci == oczekiwane["stan_zgodnosci"]
    if "bledy" in oczekiwane:
        assert sorted(s.kod for s in wynik.bledy) == sorted(oczekiwane["bledy"])
        assert sorted(s.kod for s in wynik.ostrzezenia) == sorted(oczekiwane["ostrzezenia"])


def test_pdf_fixture_is_recognised_as_document():
    html, _ = _strona("deklaracje/deklaracja-pdf.pdf")
    assert jest_dokumentem(None, html)
