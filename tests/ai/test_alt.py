"""Ocena altu (F9): reguły i obsługa odpowiedzi modelu – bez prawdziwego modelu (atrapa klienta)."""

import json
from pathlib import Path

import pytest

from audytor.ai import NIEOCENIONE, ocen_alt, reguly
from audytor.ai.alt import SYSTEM, parsuj_odpowiedz, zbuduj_prompt
from audytor.ai.ewaluacja import ewaluuj, podsumuj, wczytaj_zestaw

ZESTAW = Path(__file__).parents[1] / "data" / "alt" / "alt_testy.jsonl"


class AtrapaKlienta:
    """Zwraca kolejne odpowiedzi z listy (ostatnią w kółko); wyjątek z listy jest rzucany."""

    nazwa_modelu = "atrapa"

    def __init__(self, *odpowiedzi):
        self.odpowiedzi = list(odpowiedzi)
        self.wywolania: list[tuple[str, str, float | None]] = []

    def odpowiedz(self, system, uzytkownik, temperatura=None):
        self.wywolania.append((system, uzytkownik, temperatura))
        o = self.odpowiedzi.pop(0) if len(self.odpowiedzi) > 1 else self.odpowiedzi[0]
        if isinstance(o, Exception):
            raise o
        return o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)


# --- reguły -------------------------------------------------------------------------------------

@pytest.mark.parametrize("alt, kategoria, werdykt", [
    (None, "brak_atrybutu", "blad"),
    ("IMG_0423.jpg", "nazwa_pliku", "blad"),
    ("Wasilków-029.jpg", "nazwa_pliku", "blad"),
    ("DSC 0042", "nazwa_pliku", "blad"),
    ("810350877_2103749340218734_8840162146397120070_n (1).jpeg", "nazwa_pliku", "blad"),
    ("zdjęcie", "zbyt_ogolny", "blad"),
    ("Logo.", "zbyt_ogolny", "blad"),
])
def test_reguly_bledy(alt, kategoria, werdykt):
    w = reguly(alt)
    assert (w.kategoria, w.werdykt, w.zrodlo) == (kategoria, werdykt, "regula")


def test_regula_ikony_tylko_w_linku():
    assert reguly("Lupa", w_linku=True).werdykt == "do_weryfikacji"
    assert reguly("Lupa", w_linku=False) is None


def test_pusty_alt_w_linku_zalezy_od_tekstu_linku():
    assert reguly("", w_linku=True, tekst_linku="Aktualności").kategoria == "pusty_dekoracyjny"
    assert reguly("", w_linku=True, tekst_linku="").kategoria == "pusty_informacyjny"
    assert reguly("", w_linku=True, tekst_linku=None) is None      # nie wiadomo – decyduje model
    assert reguly("", w_linku=False) is None


def test_zwykly_alt_idzie_do_modelu():
    assert reguly("Wójt wręcza nagrodę laureatce konkursu") is None


# --- model --------------------------------------------------------------------------------------

def test_bez_modelu_nieocenione():
    w = ocen_alt("Wójt wręcza nagrodę", klient=None)
    assert w.werdykt == NIEOCENIONE


def test_regula_rozstrzyga_bez_pytania_modelu():
    k = AtrapaKlienta({"kategoria": "ok", "pewnosc": 1})
    assert ocen_alt("IMG_1.jpg", klient=k).kategoria == "nazwa_pliku"
    assert k.wywolania == []


def test_werdykt_liczy_kod_nie_model():
    k = AtrapaKlienta({"kategoria": "wyglad_zamiast_funkcji", "pewnosc": 0.9, "uzasadnienie": "Opisuje kształt."})
    w = ocen_alt("Szkło powiększające", w_linku=True, klient=k)
    assert (w.werdykt, w.kategoria, w.zrodlo, w.model) == ("blad", "wyglad_zamiast_funkcji", "ai", "atrapa")
    system, prompt, _ = k.wywolania[0]
    assert system == SYSTEM and "Obraz jest w linku/przycisku: tak" in prompt


def test_model_mowi_pusty_przy_niepustym_alcie():
    """Migawka wasilkow-pl: model uznał alt logo UE za pusty – kod tego nie przyjmuje."""
    k = AtrapaKlienta({"kategoria": "pusty_informacyjny", "pewnosc": 1, "uzasadnienie": "Alt jest pusty."})
    w = ocen_alt("Unia Europejska Funduszu Rozwoju Regionalnego", klient=k)
    assert (w.kategoria, w.werdykt) == ("niepewne", "do_weryfikacji")
    assert "niespójna" in w.uzasadnienie


def test_niska_pewnosc_do_weryfikacji():
    k = AtrapaKlienta({"kategoria": "zbyt_ogolny", "pewnosc": 0.4})
    assert ocen_alt("Grafika artykułu", klient=k).werdykt == "do_weryfikacji"


def test_json_w_komentarzu_i_nieznana_kategoria():
    assert parsuj_odpowiedz('Oto ocena: {"kategoria": "ok", "pewnosc": 2} koniec')["pewnosc"] == 1.0
    assert parsuj_odpowiedz('{"kategoria": "cos_innego"}')["kategoria"] == "niepewne"
    assert parsuj_odpowiedz('{"kategoria": "ok", "pewnosc": "dużo"}')["pewnosc"] == 0.5


def test_blad_modelu_idzie_do_czlowieka():
    w = ocen_alt("Wójt wręcza nagrodę", klient=AtrapaKlienta(TimeoutError("za długo")))
    assert (w.werdykt, w.kategoria, w.pewnosc) == ("do_weryfikacji", "niepewne", 0.0)
    assert "za długo" in w.uzasadnienie


def test_zly_json_idzie_do_czlowieka():
    assert ocen_alt("Wójt wręcza nagrodę", klient=AtrapaKlienta("nie wiem")).werdykt == "do_weryfikacji"


def test_kilka_prob_pewnosc_ze_zgodnosci():
    k = AtrapaKlienta({"kategoria": "ok", "pewnosc": 1}, {"kategoria": "zbyt_ogolny", "pewnosc": 1},
                      {"kategoria": "ok", "pewnosc": 1})
    w = ocen_alt("Plakat dożynek", klient=k, liczba_prob=3)
    assert (w.kategoria, w.pewnosc) == ("ok", 0.667)
    assert all(t > 0 for _, _, t in k.wywolania)   # przy kilku próbach temperatura > 0


def test_kilka_prob_niezgodne_do_weryfikacji():
    k = AtrapaKlienta({"kategoria": "zbyt_ogolny", "pewnosc": 1}, {"kategoria": "ok", "pewnosc": 1},
                      {"kategoria": "niepewne", "pewnosc": 1})
    assert ocen_alt("Plakat", klient=k, liczba_prob=3).werdykt == "do_weryfikacji"   # 1/3 < próg


def test_prompt_z_opisem_obrazu():
    p = zbuduj_prompt("", kontekst="", obraz_opis="Herb gminy")
    assert "Alt: (pusty)" in p and "Tekst wokół obrazu: (brak)" in p and "Herb gminy" in p


# --- zestaw testowy -----------------------------------------------------------------------------

def test_zestaw_reguly_jak_w_notebooku():
    """Bez modelu: 4 przykłady rozstrzygają reguły; jedyna „pomyłka” to zamierzona „Lupa”."""
    wyniki = ewaluuj(wczytaj_zestaw(ZESTAW), klient=None)
    s = podsumuj(wyniki)
    assert (s["przykladow"], s["ocenionych"], s["pominiete"], s["falszywe_alarmy"]) == (18, 4, 0, 0)
    assert s["trafnosc"] == (3, 4)


def test_zestaw_z_atrapa_liczy_metryki():
    wyniki = ewaluuj(wczytaj_zestaw(ZESTAW), klient=AtrapaKlienta({"kategoria": "ok", "pewnosc": 1}))
    s = podsumuj(wyniki)
    assert s["ocenionych"] == 18 and s["trafnosc_ai"][1] == 14
    assert s["pominiete"] > 0   # model mówiący zawsze „ok” gubi problemy – metryka to widzi
