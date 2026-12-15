"""Walidator deklaracji v2 (F18, sprint 3): treść (sekcja D), A6, aktualność przeglądu, A4 – bez sieci."""

import json
from datetime import date
from pathlib import Path

import pytest

from audytor.deklaracja.przebieg import dopisz_a4, potrzebuje_a4, rodzaj_podmiotu, sprawdzenie_a4
from audytor.deklaracja.walidacja import (
    BLAD,
    NIE_DOTYCZY,
    OCENA_NIEZGODNA,
    OCENA_ZGODNA,
    OK,
    OSTRZEZENIE,
    Sprawdzenie,
    WynikWalidacji,
    data_z_tekstu,
    dopisz_sprawdzenie,
    termin_przegladu,
    waliduj_deklaracje,
)

DEKLARACJE = Path(__file__).resolve().parents[1] / "data" / "deklaracje"
WZORCOWA = (DEKLARACJE / "wzorcowa-2-0.html").read_text(encoding="utf-8")
URL = "https://gmina-przykladowa.example.pl/deklaracja-dostepnosci"
WITRYNA = "https://gmina-przykladowa.example.pl/"
DZIS = date(2026, 12, 15)


def _wynik(html, dzis=DZIS, **kw):
    kw.setdefault("adres_witryny", WITRYNA)
    return waliduj_deklaracje(html, URL, dzis=dzis, **kw)


def _kod(wynik, kod):
    return next(s for s in wynik.sprawdzenia if s.kod == kod)


def _zamien(html, stare, nowe):
    assert stare in html, stare
    return html.replace(stare, nowe, 1)


def test_model_declaration_passes_all_content_checks():
    wynik = _wynik(WZORCOWA)
    assert wynik.ocena == OCENA_ZGODNA
    assert wynik.wersja_walidatora == "2"
    d = wynik.podsumowanie()["D"]
    assert d[BLAD] == 0 and d[OSTRZEZENIE] == 0 and d[OK] >= 15


# --- D1, D2, D3 --------------------------------------------------------------------------------
def test_intro_formula_required():
    html = _zamien(WZORCOWA, "zobowiązuje się zapewnić dostępność swojej", "dba o dostępność swojej")
    assert _kod(_wynik(html), "D1").wynik == BLAD


def test_scope_value():
    html = _zamien(WZORCOWA, '<span id="a11y-zakres">strony internetowej</span>', '<span id="a11y-zakres">serwisu</span>')
    assert _kod(_wynik(html), "D1 a11y-zakres").wynik == OSTRZEZENIE


def test_status_formula_required_even_when_state_recognised():
    html = _zamien(WZORCOWA, "jest częściowo zgodna z załącznikiem do ustawy o dostępności cyfrowej",
                   "ma status: częściowo zgodna")
    wynik = _wynik(html)
    assert wynik.stan_zgodnosci == "czesciowo_zgodna"
    sprawdzenie = _kod(wynik, "D2")
    assert sprawdzenie.wynik == BLAD and "częściowo zgodna" in sprawdzenie.szczegoly


def test_two_status_formulas():
    html = _zamien(WZORCOWA, "z powodu niezgodności", "(wcześniej: jest w pełni zgodna z załącznikiem do ustawy) "
                   "z powodu niezgodności")
    assert "Kilka" in _kod(_wynik(html), "D2").szczegoly


def test_empty_inaccessible_content_list():
    start = WZORCOWA.index("<h2>Niedostępne treści</h2>")
    koniec = WZORCOWA.index("<h2>Przygotowanie deklaracji dostępności</h2>")
    html = WZORCOWA[:start] + "<h2>Niedostępne treści</h2>\n" + WZORCOWA[koniec:]
    assert _kod(_wynik(html), "D3").wynik == BLAD


# --- D4, D5: daty -------------------------------------------------------------------------------
def test_date_not_in_time_element():
    html = _zamien(WZORCOWA, '<time id="a11y-data-publikacja" datetime="2020-03-02">2 marca 2020 r.</time>',
                   '<span id="a11y-data-publikacja">2020-03-02</span>')
    sprawdzenie = _kod(_wynik(html), "D4 a11y-data-publikacja")
    assert sprawdzenie.wynik == BLAD and "<span>" in sprawdzenie.szczegoly


@pytest.mark.parametrize("datetime_, tekst, fragment", [
    ("2020-3-2", "2 marca 2020 r.", "nie data rrrr-mm-dd"),
    ("2020-02-30", "30 lutego 2020 r.", "nie data rrrr-mm-dd"),
    ("2020-03-02", "3 marca 2020 r.", "różne daty"),
    ("2027-01-01", "1 stycznia 2027 r.", "przyszłości"),
])
def test_invalid_dates(datetime_, tekst, fragment):
    html = _zamien(WZORCOWA, '<time id="a11y-data-publikacja" datetime="2020-03-02">2 marca 2020 r.</time>',
                   f'<time id="a11y-data-publikacja" datetime="{datetime_}">{tekst}</time>')
    sprawdzenie = _kod(_wynik(html), "D4 a11y-data-publikacja")
    assert sprawdzenie.wynik == BLAD and fragment in sprawdzenie.szczegoly


def test_update_before_publication():
    html = _zamien(WZORCOWA, 'datetime="2026-01-15">15 stycznia 2026 r.', 'datetime="2019-01-15">15 stycznia 2019 r.')
    assert "aktualizacja przed publikacją" in _kod(_wynik(html), "D4 kolejnosc").szczegoly


@pytest.mark.parametrize("dzis, od, do", [
    (date(2026, 12, 15), date(2025, 4, 1), date(2026, 3, 31)),
    (date(2026, 3, 31), date(2024, 4, 1), date(2025, 3, 31)),    # 31 marca – termin jeszcze trwa
    (date(2026, 4, 1), date(2025, 4, 1), date(2026, 3, 31)),
])
def test_review_window(dzis, od, do):
    assert termin_przegladu(dzis) == (od, do)


@pytest.mark.parametrize("przeglad, wynik", [
    ("2026-03-20", OK),          # w oknie 2025-04-01 … 2026-03-31
    ("2025-04-01", OK),
    ("2025-03-31", BLAD),        # przegląd z poprzedniego cyklu
])
def test_annual_review(przeglad, wynik):
    html = _zamien(WZORCOWA, '<time id="a11y-data-przeglad" datetime="2026-03-20">20 marca 2026 r.</time>',
                   f'<time id="a11y-data-przeglad" datetime="{przeglad}">{przeglad}</time>')
    assert _kod(_wynik(html), "D5").wynik == wynik


def test_new_declaration_without_review_is_current():
    html = WZORCOWA.replace('datetime="2021-03-30">30 marca 2021 r.', 'datetime="2025-10-01">1 października 2025 r.')
    html = _zamien(html, '<time id="a11y-data-przeglad" datetime="2026-03-20">20 marca 2026 r.</time>', "")
    assert _kod(_wynik(html), "D5").wynik == OK


@pytest.mark.parametrize("tekst, data", [
    ("2020-03-02", date(2020, 3, 2)),
    ("02.03.2020 r.", date(2020, 3, 2)),
    ("2 marca 2020 r.", date(2020, 3, 2)),
    ("31 lutego 2020", None),
    ("brak", None),
])
def test_date_from_text(tekst, data):
    assert data_z_tekstu(tekst) == data


# --- D6–D11 ---------------------------------------------------------------------------------------
def test_preparation_method_missing_is_warning():
    html = _zamien(WZORCOWA, "<p>Deklarację sporządziliśmy na podstawie samooceny.</p>", "")
    assert _kod(_wynik(html), "D6").wynik == OSTRZEZENIE


@pytest.mark.parametrize("stare, nowe, kod", [
    ('<a id="a11y-email" href="mailto:dostepnosc@gmina-przykladowa.example.pl">dostepnosc@gmina-przykladowa.example.pl</a>',
     '<span id="a11y-email">napisz do nas</span>', "D7 a11y-email"),
    ('<a id="a11y-telefon" href="tel:+48850000000">85 000 00 00</a>', '<span id="a11y-telefon">wew. 12</span>',
     "D7 a11y-telefon"),
    ('<span id="a11y-kontakt">Anna Przykładowa, koordynatorka do spraw dostępności</span>', '<span id="a11y-kontakt"></span>',
     "D7 a11y-kontakt"),
])
def test_contact_errors(stare, nowe, kod):
    assert _kod(_wynik(_zamien(WZORCOWA, stare, nowe)), kod).wynik == BLAD


def test_email_link_without_mailto_and_obfuscated_email():
    html = _zamien(WZORCOWA, 'href="mailto:dostepnosc@gmina-przykladowa.example.pl"',
                   'href="/kontakt"')
    assert _kod(_wynik(html), "D7 a11y-email").wynik == OSTRZEZENIE
    html = _zamien(WZORCOWA, '<a id="a11y-email" href="mailto:dostepnosc@gmina-przykladowa.example.pl">'
                   'dostepnosc@gmina-przykladowa.example.pl</a>', '<span id="a11y-email">dostepnosc (at) gmina.pl</span>')
    sprawdzenie = _kod(_wynik(html), "D7 a11y-email")
    assert sprawdzenie.wynik == OSTRZEZENIE and "spamem" in sprawdzenie.szczegoly


def test_rpo_mention_without_link():
    html = _zamien(WZORCOWA, '<a href="https://bip.brpo.gov.pl/">Rzecznika Praw Obywatelskich</a>',
                   "Rzecznika Praw Obywatelskich")
    sprawdzenie = _kod(_wynik(html), "D8 rpo")
    assert sprawdzenie.wynik == BLAD and "bez linku" in sprawdzenie.szczegoly


def test_rpo_link_outside_procedure_section_is_accepted():
    html = _zamien(WZORCOWA, '<a href="https://bip.brpo.gov.pl/">Rzecznika Praw Obywatelskich</a>',
                   "Rzecznika Praw Obywatelskich")
    html = _zamien(html, "</section>\n</main>", '<p><a href="https://rpo.gov.pl/">RPO</a></p></section>\n</main>')
    sprawdzenie = _kod(_wynik(html), "D8 rpo")
    assert sprawdzenie.wynik == OK and "poza sekcją" in sprawdzenie.szczegoly


def test_procedure_deadlines_missing():
    html = _zamien(WZORCOWA, "nie później niż w ciągu 7 dni", "niezwłocznie")
    html = _zamien(html, "nie dłuższym\n  niż 2 miesiące", "możliwie krótkim")
    sprawdzenie = _kod(_wynik(html), "D8 terminy")
    assert sprawdzenie.wynik == OSTRZEZENIE and "7 dni" in sprawdzenie.szczegoly and "2 miesięcy" in sprawdzenie.szczegoly


def test_architecture_description_thin():
    start = WZORCOWA.index("<p>Urząd Gminy, ul. Przykładowa 1.")
    koniec = WZORCOWA.index("</p>", start) + 4
    html = WZORCOWA[:start] + "<p>Urząd Gminy, ul. Przykładowa 1.</p>" + WZORCOWA[koniec:]
    assert _kod(_wynik(html), "D9").wynik == OSTRZEZENIE


def test_architecture_link_is_enough():
    start = WZORCOWA.index("<p>Urząd Gminy, ul. Przykładowa 1.")
    koniec = WZORCOWA.index("</p>", start) + 4
    html = WZORCOWA[:start] + '<p><a id="a11y-architektura-url" href="/budynki">Opis budynków</a></p>' + WZORCOWA[koniec:]
    assert _kod(_wynik(html), "D9").wynik == OK


def test_sign_language_missing():
    html = _zamien(WZORCOWA, "W urzędzie można skorzystać z tłumacza polskiego języka migowego – zgłoś to 3 dni robocze wcześniej.",
                   "Informacje publikujemy na stronie.")
    assert _kod(_wynik(html), "D10").wynik == OSTRZEZENIE


def test_mobile_apps_section_needs_links():
    sekcja = '<section id="a11y-aplikacje"><h3>Aplikacje mobilne</h3><p>Aplikacja „Moja gmina”.</p></section>\n'
    html = _zamien(WZORCOWA, '<section id="a11y-architektura">', sekcja + '<section id="a11y-architektura">')
    assert _kod(_wynik(html), "D11").wynik == OSTRZEZENIE
    z_linkiem = html.replace("Aplikacja „Moja gmina”.", '<a href="https://example.pl/app-deklaracja">Aplikacja</a>')
    assert _kod(_wynik(z_linkiem), "D11").wynik == OK
    assert _kod(_wynik(WZORCOWA), "D11").wynik == NIE_DOTYCZY


# --- A3, A6 ---------------------------------------------------------------------------------------
def test_declaration_for_other_site_bip():
    html = _zamien(WZORCOWA, 'href="https://gmina-przykladowa.example.pl/"', 'href="https://bip.gmina-przykladowa.example.pl/"')
    sprawdzenie = _kod(_wynik(html), "A6")
    assert sprawdzenie.wynik == BLAD and "BIP" in sprawdzenie.szczegoly


def test_same_site_with_www_and_relative_link():
    assert _kod(_wynik(WZORCOWA, adres_witryny="https://www.gmina-przykladowa.example.pl/"), "A6").wynik == OK
    html = _zamien(WZORCOWA, 'href="https://gmina-przykladowa.example.pl/"', 'href="/"')
    assert _kod(_wynik(html), "A6").wynik == OK


def test_a6_only_with_site_address():
    wynik = waliduj_deklaracje(WZORCOWA, URL, dzis=DZIS)
    assert not any(s.kod == "A6" for s in wynik.sprawdzenia)


def test_document_flag():
    wynik = waliduj_deklaracje("", "https://gmina.pl/pobierz?id=5", dzis=DZIS, dokument=True)
    assert wynik.struktura == "dokument" and [s.kod for s in wynik.sprawdzenia] == ["A3"]


# --- dopisywanie A4 i odtwarzanie z bazy ---------------------------------------------------------
def test_roundtrip_through_dict():
    dane = _wynik(WZORCOWA).to_dict()
    assert WynikWalidacji.z_dict(json.loads(json.dumps(dane))).to_dict() == dane


def test_append_check_recomputes_assessment():
    dane = _wynik(WZORCOWA).to_dict()
    nowe = dopisz_sprawdzenie(dane, Sprawdzenie("A4", "A", "dostępna", BLAD, "3 naruszenia"))
    assert nowe["ocena"] == OCENA_NIEZGODNA and nowe["liczba_bledow"] == 1
    assert nowe["podsumowanie"]["A"][BLAD] == 1
    # ponowne dopisanie zastępuje, a nie dubluje
    jeszcze = dopisz_sprawdzenie(nowe, Sprawdzenie("A4", "A", "dostępna", OK))
    assert jeszcze["ocena"] == OCENA_ZGODNA and sum(s["kod"] == "A4" for s in jeszcze["sprawdzenia"]) == 1


def test_a4_from_axe_problems():
    problemy = [
        {"zrodlo": "axe", "status": "blad", "regula": "color-contrast"},
        {"zrodlo": "axe", "status": "blad", "regula": "color-contrast"},
        {"zrodlo": "axe", "status": "do_weryfikacji", "regula": "region"},
        {"zrodlo": "ai", "status": "blad", "regula": "ai-alt-tekst"},
    ]
    a4 = sprawdzenie_a4(problemy, "wynik tej podstrony w skanie")
    assert a4.wynik == BLAD and "2 naruszeń" in a4.szczegoly and "color-contrast" in a4.szczegoly
    assert sprawdzenie_a4([], "x").wynik == OK
    assert sprawdzenie_a4(None, powod="Pominięto – za mało czasu").wynik == NIE_DOTYCZY
    assert sprawdzenie_a4(None, powod="Błąd audytu: timeout").wynik == OSTRZEZENIE


def test_a4_only_for_validated_html_declaration():
    walidacja = _wynik(WZORCOWA).to_dict()
    dane = {"declaration_url": URL, "walidacja": walidacja}
    assert potrzebuje_a4(dane)
    assert not potrzebuje_a4({"declaration_url": URL, "walidacja": {"wykonano": False, "powod": "PAD"}})
    pdf = waliduj_deklaracje("", URL + ".pdf", dzis=DZIS, dokument=True).to_dict()
    assert not potrzebuje_a4({"declaration_url": URL + ".pdf", "walidacja": pdf})
    dopisz_a4(dane, sprawdzenie_a4([], "osobny audyt"))
    assert any(s["kod"] == "A4" for s in dane["walidacja"]["sprawdzenia"])


@pytest.mark.parametrize("html, witryna, rodzaj", [
    ("<p>zgodnie z ustawą z dnia 26 kwietnia 2024 r. o zapewnianiu spełniania wymagań dostępności</p>",
     "https://sklep.pl/", "prywatny"),
    ("<p>Urząd Gminy Lipowo dba o dostępność.</p>", "https://lipowo.pl/", "publiczny"),
    ("<p>Dostępność</p>", "https://www.gov.pl/web/x", "publiczny"),
    ("<p>Dostępność</p>", "https://bip.lipowo.pl/", "publiczny"),
    ("<p>Dostępność usług</p>", "https://www.x-kom.pl/", "nieznany"),
])
def test_entity_type(html, witryna, rodzaj):
    assert rodzaj_podmiotu(html, witryna) == rodzaj
