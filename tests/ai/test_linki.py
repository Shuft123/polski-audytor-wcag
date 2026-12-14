"""F10 – cel linku (WCAG 2.4.4): wyciąganie linków z migawki, reguły, model (atrapa), wspólny format."""

import json
from pathlib import Path

import pytest

from audytor.ai.cache import CacheOcen
from audytor.ai.ewaluacja import podsumuj, wczytaj_zestaw
from audytor.ai.ewaluacja_linkow import ewaluuj_linki
from audytor.ai.linki import (
    SYSTEM_LINKU,
    jest_ogolna,
    link_na_problem,
    linki_z_migawki,
    ocen_link,
    reguly_linku,
    wyciagnij_linki,
)

ZESTAW = Path(__file__).parents[1] / "data" / "linki" / "linki_testy.jsonl"
MIGAWKI = Path(__file__).parents[1] / "data" / "snapshots"


class Atrapa:
    nazwa_modelu = "atrapa"

    def __init__(self, *odpowiedzi):
        self.odpowiedzi = list(odpowiedzi)
        self.wywolania = []

    def odpowiedz(self, system, uzytkownik, temperatura=None):
        self.wywolania.append((system, uzytkownik, temperatura))
        o = self.odpowiedzi.pop(0) if len(self.odpowiedzi) > 1 else self.odpowiedzi[0]
        if isinstance(o, Exception):
            raise o
        return o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)


OK = {"kategoria": "ok_z_kontekstem", "uzasadnienie": "kontekst mówi, o jaki przetarg chodzi"}
NIEJASNY = {"kategoria": "niejasny", "uzasadnienie": "nie wiadomo, czego dotyczy"}


# --- wyciąganie ---------------------------------------------------------------------------------

def test_accessible_name_and_context():
    html = """<html><body>
    <h2>Przetargi</h2>
    <p>Przebudowa ul. Lipowej – oferty do 20 grudnia. <a href="/p/1">Czytaj dalej</a></p>
    <a href="/kontakt" aria-label="Kontakt z urzędem">Kontakt</a>
    <span id="opis">Regulamin konkursu</span><a href="/r.pdf" aria-labelledby="opis">PDF</a>
    <a href="/fb"><img src="fb.png" alt="Facebook gminy"></a>
    <a href="/x" title="Mapa serwisu"></a>
    <div aria-hidden="true"><a href="/u">Ukryty</a></div>
    <a name="kotwica">bez href</a>
    </body></html>"""
    linki = wyciagnij_linki(html)
    assert [(x.nazwa, x.nazwa_z_obrazu, x.ukryty) for x in linki] == [
        ("Czytaj dalej", False, False), ("Kontakt z urzędem", False, False), ("Regulamin konkursu", False, False),
        ("Facebook gminy", True, False), ("Mapa serwisu", False, False), ("Ukryty", False, True)]
    pierwszy = linki[0]
    assert pierwszy.kontekst == "Przebudowa ul. Lipowej – oferty do 20 grudnia."
    assert pierwszy.naglowek == "Przetargi"
    assert pierwszy.selektor.endswith("p > a") and pierwszy.fragment_html.startswith('<a href="/p/1">')


def test_too_wide_context_is_dropped():
    html = "<div>" + "Bardzo długi tekst strony. " * 40 + '<a href="/w">Więcej</a></div>'
    assert wyciagnij_linki(html)[0].kontekst == ""


def test_real_snapshots_do_not_crash():
    for folder in MIGAWKI.iterdir():
        if (folder / "dom.html").is_file():
            assert isinstance(linki_z_migawki(folder), list)


# --- reguły -------------------------------------------------------------------------------------

@pytest.mark.parametrize("nazwa, kategoria, werdykt", [
    ("»", "sam_symbol", "blad"),
    ("...", "sam_symbol", "blad"),
    ("regulamin_2026.pdf", "nazwa_pliku", "blad"),
    ("https://www.wasilkow.pl/kontakt", "adres_url", "do_weryfikacji"),
    ("www.cerkiewwasilkow.pl", "adres_url", "do_weryfikacji"),
    ("Więcej", "ogolny_bez_kontekstu", "blad"),
    ("Strona główna", "ok", "ok"),
    ("Zobacz wszystkie usługi", "ok", "ok"),
])
def test_rules(nazwa, kategoria, werdykt):
    w = reguly_linku(nazwa)
    assert (w.kategoria, w.werdykt, w.zrodlo) == (kategoria, werdykt, "regula")


@pytest.mark.parametrize("nazwa", ["Więcej", "czytaj więcej »", "Kliknij tutaj!", "0 komentarzy", "12 komentarzy",
                                   "Read more", "Sprawdź"])
def test_generic_names(nazwa):
    assert jest_ogolna(nazwa)
    assert reguly_linku(nazwa, kontekst="Przetarg na drogi") is None      # z kontekstem – do modelu


@pytest.mark.parametrize("nazwa", ["Więcej o przetargu", "Wasilków dzisiaj", "Komentarze czytelników"])
def test_not_generic(nazwa):
    assert not jest_ogolna(nazwa)


# --- model --------------------------------------------------------------------------------------

def test_without_model_generic_link_is_not_evaluated():
    w = ocen_link("Więcej", "Przetarg na drogi")
    assert w.werdykt == "nieocenione" and link_na_problem(w, "https://a.pl/") is None


def test_model_ok_needs_one_question():
    k = Atrapa(OK)
    w = ocen_link("Czytaj dalej", "Przetarg na ul. Lipową", "Przetargi", "/p/1", klient=k, potwierdzenia=2)
    assert (w.werdykt, w.pewnosc, w.zrodlo) == ("ok", 1.0, "ai")
    system, prompt, temperatura = k.wywolania[0]
    assert system == SYSTEM_LINKU and temperatura is None
    assert 'Nazwa linku: "Czytaj dalej"' in prompt and "Nagłówek sekcji: Przetargi" in prompt


def test_model_problem_confirmed():
    k = Atrapa(NIEJASNY, NIEJASNY, NIEJASNY)
    w = ocen_link("Więcej", "Zapraszamy do lektury", klient=k, potwierdzenia=2)
    assert (w.werdykt, w.kategoria, w.pewnosc) == ("blad", "niejasny", 1.0)
    assert [t for *_, t in k.wywolania] == [None, 0.7, 0.7]


def test_single_unconfirmed_problem_goes_to_human():
    w = ocen_link("Więcej", "Zapraszamy do lektury", klient=Atrapa(NIEJASNY))
    assert (w.werdykt, w.pewnosc) == ("do_weryfikacji", 0.5)


def test_unknown_category_and_bad_json():
    assert ocen_link("Więcej", "x y z", klient=Atrapa({"kategoria": "cos"})).kategoria == "niepewne"
    w = ocen_link("Więcej", "x y z", klient=Atrapa("to nie json"))
    assert w.blad_modelu and w.werdykt == "do_weryfikacji"


def test_cache():
    cache = CacheOcen()
    k = Atrapa(OK)
    ocen_link("Więcej", "Przetarg", klient=k, cache=cache)
    ocen_link("Więcej", "Przetarg", klient=k, cache=cache)
    assert len(k.wywolania) == 1 and cache.trafienia == 1


def test_problem_format():
    w = ocen_link("Więcej", "Zapraszamy", klient=Atrapa(NIEJASNY, NIEJASNY, NIEJASNY), potwierdzenia=2)
    link = wyciagnij_linki('<p>Zapraszamy <a href="/w">Więcej</a></p>')[0]
    p = link_na_problem(w, "https://a.pl/", link)
    assert (p.zrodlo, p.regula, p.kryteria_wcag, p.status, p.waga, p.poziom_pewnosci) == (
        "ai", "ai-cel-linku", ["2.4.4"], "do_weryfikacji", "powazna", 1.0)
    assert p.selektor and p.uzasadnienie == "nie wiadomo, czego dotyczy"
    regula = link_na_problem(reguly_linku("»"), "https://a.pl/")
    assert regula.zrodlo == "heurystyka"


# --- zestaw testowy -----------------------------------------------------------------------------

def test_test_set_rules_part_is_correct():
    wyniki = ewaluuj_linki(wczytaj_zestaw(ZESTAW), klient=None)
    s = podsumuj(wyniki)
    assert s["przykladow"] == 20 and s["trafnosc"] == (6, 6)
    assert s["nieocenionych"] == 14


def test_test_set_with_perfect_model():
    przyklady = wczytaj_zestaw(ZESTAW)

    class Wyrocznia:
        nazwa_modelu = "wyrocznia"

        def odpowiedz(self, system, uzytkownik, temperatura=None):
            p = next(p for p in przyklady if f'"{p["nazwa"]}"' in uzytkownik and p.get("kontekst", "") in uzytkownik
                     and f'Adres docelowy: {p.get("href") or "(brak)"}' in uzytkownik)
            return json.dumps({"kategoria": "ok_z_kontekstem" if p["oczekiwany"] == "ok" else "niejasny",
                               "uzasadnienie": "-"})

    s = podsumuj(ewaluuj_linki(przyklady, Wyrocznia(), potwierdzenia=2))
    assert s["trafnosc"] == (20, 20) and s["trafnosc_ai"] == (14, 14)


# --- poprawki po recenzji PR #45 ------------------------------------------------------------------

def test_link_failed_confirmation_not_cached_and_time_limit():
    from celery.exceptions import SoftTimeLimitExceeded

    cache = CacheOcen()
    w = ocen_link("Więcej", "x y z", klient=Atrapa(NIEJASNY, TimeoutError(), TimeoutError()), potwierdzenia=2,
                  cache=cache)
    assert w.nieudane_proby == 2 and len(cache) == 0
    assert ocen_link("Więcej", "x y z", klient=Atrapa(OK), cache=cache, tylko_cache=True) is None
    with pytest.raises(SoftTimeLimitExceeded):
        ocen_link("Więcej", "x y z", klient=Atrapa(SoftTimeLimitExceeded()))
