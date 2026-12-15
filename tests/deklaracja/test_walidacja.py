"""Walidator deklaracji v1 (F18): sekcje B i C checklisty na małych, wymyślonych stronach."""

import json
from datetime import date
from pathlib import Path

import pytest

from audytor.deklaracja.walidacja import (
    BLAD,
    NIE_DOTYCZY,
    OCENA_NIEZGODNA,
    OCENA_ZGODNA,
    OK,
    OSTRZEZENIE,
    STRUKTURA_DOKUMENT,
    stan_zgodnosci,
    waliduj_deklaracje,
)

WZORCOWA = (Path(__file__).resolve().parents[1] / "data" / "deklaracje" / "wzorcowa-2-0.html").read_text(
    encoding="utf-8")
DZIS = date(2026, 11, 29)


def _wynik(html, url="https://gmina.example.pl/deklaracja-dostepnosci", dzis=DZIS):
    return waliduj_deklaracje(html, url, dzis=dzis)


def _kod(wynik, kod):
    return next(s for s in wynik.sprawdzenia if s.kod == kod)


def _bez(html, fragment, zamiennik=""):
    assert fragment in html
    return html.replace(fragment, zamiennik, 1)


def test_model_declaration_is_compliant():
    wynik = _wynik(WZORCOWA)
    assert wynik.ocena == OCENA_ZGODNA, [s for s in wynik.sprawdzenia if s.wynik in (BLAD, OSTRZEZENIE)]
    podsumowanie = wynik.podsumowanie()
    assert podsumowanie["B"][BLAD] == 0 and podsumowanie["C"][BLAD] == 0
    assert podsumowanie["C"][OK] >= 11


def test_to_dict_is_json_ready():
    dane = _wynik(WZORCOWA).to_dict()
    json.dumps(dane)
    assert dane["ocena"] == "zgodna" and dane["liczba_bledow"] == 0
    assert dane["wersja_warunkow"].startswith("2.0")
    assert {s["sekcja"] for s in dane["sprawdzenia"]} == {"A", "B", "C", "D"}


def test_missing_required_id_is_error():
    wynik = _wynik(_bez(WZORCOWA, ' id="a11y-telefon"'))
    assert _kod(wynik, "B1 a11y-telefon").wynik == BLAD
    assert wynik.ocena == OCENA_NIEZGODNA


def test_duplicate_id_is_error():
    html = _bez(WZORCOWA, "</main>", '<p id="a11y-email">drugi@example.pl</p></main>')
    assert "a11y-email (2×)" in _kod(_wynik(html), "B2").szczegoly


def test_procedure_must_be_section():
    html = WZORCOWA.replace('<section id="a11y-procedura">', '<div id="a11y-procedura">', 1)
    html = html.replace("Rzecznika Praw Obywatelskich</a>.</p>\n</section>", "Rzecznika Praw Obywatelskich</a>.</p>\n</div>")
    sprawdzenie = _kod(_wynik(html), "B3 a11y-procedura")
    assert sprawdzenie.wynik == BLAD and "<div>" in sprawdzenie.szczegoly


def test_polish_characters_in_id():
    html = _bez(WZORCOWA, "</main>", '<p id="a11y-tłumacz">PJM</p></main>')
    assert _kod(_wynik(html), "B5").wynik == BLAD


def test_old_ids_are_reported_as_outdated_structure():
    html = _bez(WZORCOWA, ' id="a11y-kontakt"', ' id="a11y-osoba"')
    wynik = _wynik(html)
    assert wynik.struktura == "przestarzala"
    assert _kod(wynik, "B4").wynik == OSTRZEZENIE
    assert "a11y-osoba" in _kod(wynik, "B1 a11y-kontakt").szczegoly


def test_excessive_costs_require_assessment():
    html = _bez(WZORCOWA, "Filmy opublikowane", "Mapa interaktywna – nadmierne koszty. Filmy opublikowane")
    assert _kod(_wynik(html), "B1 a11y-ocena").wynik == BLAD
    html_z_ocena = html.replace("Mapa interaktywna", '<a id="a11y-ocena" href="/ocena">Mapa interaktywna</a>')
    assert _kod(_wynik(html_z_ocena), "B1 a11y-ocena").wynik == OK


@pytest.mark.parametrize("dzis, oczekiwany", [
    (date(2022, 3, 31), NIE_DOTYCZY),     # sporządzona 30.03.2021 – pierwszy przegląd do 31.03.2022
    (date(2022, 4, 1), BLAD),
])
def test_review_date_required_after_first_review_deadline(dzis, oczekiwany):
    html = _bez(WZORCOWA, ' id="a11y-data-przeglad"')
    assert _kod(_wynik(html, dzis=dzis), "B1 a11y-data-przeglad").wynik == oczekiwany


def test_review_date_from_polish_text_date():
    html = WZORCOWA.replace(' id="a11y-data-przeglad"', "", 1).replace(
        '<time id="a11y-data-sporzadzenie" datetime="2021-03-30">30 marca 2021 r.</time>',
        '<span id="a11y-data-sporzadzenie">30 marca 2026 r.</span>')
    assert _kod(_wynik(html), "B1 a11y-data-przeglad").wynik == NIE_DOTYCZY


def test_mobile_apps_heading_without_section():
    html = _bez(WZORCOWA, '<section id="a11y-architektura">', '<h3>Aplikacje mobilne</h3><p>Brak.</p>'
                '<section id="a11y-architektura">')
    wynik = _wynik(html)
    assert _kod(wynik, "B1 a11y-aplikacje").wynik == BLAD
    assert _kod(wynik, "C10").wynik == OK


def test_missing_heading_with_similar_one_gives_hint():
    html = _bez(WZORCOWA, "<h2>Przygotowanie deklaracji dostępności</h2>", "<h2>Przygotowanie deklaracji:</h2>")
    sprawdzenie = _kod(_wynik(html), "C4")
    assert sprawdzenie.wynik == BLAD and "Przygotowanie deklaracji" in sprawdzenie.szczegoly


def test_heading_variant_and_its_update_accepted():
    html = _bez(WZORCOWA, "<h2>Przygotowanie deklaracji dostępności</h2>",
                "<h2>Przygotowanie deklaracji dostępności i jej aktualizacja</h2>")
    assert _kod(_wynik(html), "C4").wynik == OK


def test_inaccessible_content_required_only_when_not_fully_compliant():
    bez_sekcji = _bez(WZORCOWA, "<h2>Niedostępne treści</h2>", "")
    assert _kod(_wynik(bez_sekcji), "C3").wynik == BLAD
    zgodna = bez_sekcji.replace("jest częściowo zgodna", "jest w pełni zgodna", 1)
    wynik = _wynik(zgodna)
    assert wynik.stan_zgodnosci == "zgodna"
    assert _kod(wynik, "C3").wynik == NIE_DOTYCZY


def test_wrong_heading_level_is_warning():
    html = _bez(WZORCOWA, "<h3>Dostępność architektoniczna</h3>", "<h2>Dostępność architektoniczna</h2>")
    assert _kod(_wynik(html), "C11").wynik == OSTRZEZENIE


def test_skipped_heading_level_is_error():
    html = _bez(WZORCOWA, "<h3>Niezgodność z załącznikiem</h3>", "<h4>Niezgodność z załącznikiem</h4>")
    sprawdzenie = _kod(_wynik(html), "C13")
    assert sprawdzenie.wynik == BLAD and "h2" in sprawdzenie.szczegoly and "h4" in sprawdzenie.szczegoly


def test_page_headings_outside_declaration_are_ignored():
    # stopka wzorcowej strony ma przeskok h2 -> h4; menu ma własny h2 przed tytułem
    assert _kod(_wynik(WZORCOWA), "C13").wynik == OK


def test_title_with_site_name_accepted():
    html = _bez(WZORCOWA, "<h1>Deklaracja dostępności</h1>", "<h1>Deklaracja dostępności gmina-przykladowa.pl</h1>")
    assert _kod(_wynik(html), "C1").wynik == OK


@pytest.mark.parametrize("url, html", [
    ("https://gmina.pl/files/deklaracja.pdf", "%PDF-1.7 ..."),
    ("https://gmina.pl/pobierz?id=5", "%PDF-1.4 binarne dane"),
    ("https://gmina.pl/deklaracja.docx", "PK..."),
])
def test_document_instead_of_html_page(url, html):
    wynik = _wynik(html, url=url)
    assert wynik.struktura == STRUKTURA_DOKUMENT and wynik.ocena == OCENA_NIEZGODNA
    assert [s.kod for s in wynik.sprawdzenia] == ["A3"]


@pytest.mark.parametrize("tekst, stan", [
    ("Strona internetowa jest w pełni zgodna z załącznikiem do ustawy", "zgodna"),
    ("Strona  internetowa jest częściowo   zgodna z załącznikiem do ustawy", "czesciowo_zgodna"),
    ("Strona internetowa jest niezgodna z załącznikiem do ustawy", "niezgodna"),
    ("Status: częściowo zgodna (z ustawą…)", "czesciowo_zgodna"),
    ("Strona internetowa jest zgodna z ustawą z dnia 4 kwietnia 2019 r.", "zgodna"),
    ("z powodu niezgodności wymienionych poniżej", None),
])
def test_compliance_state(tekst, stan):
    assert stan_zgodnosci(tekst) == stan


def test_scripts_and_styles_ignored():
    html = _bez(WZORCOWA, "</main>", "<script>document.write('<h2>Pozostałe informacje</h2>')</script></main>")
    assert _kod(_wynik(html), "C9").wynik == OK
