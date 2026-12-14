"""F15: pewność ze zgodności odpowiedzi (potwierdzenia) i cache ocen – bez prawdziwego modelu."""

import json

from audytor.ai import ocen_alt
from audytor.ai.cache import CacheOcen, klucz

BLAD = {"kategoria": "zbyt_ogolny", "pewnosc": 1.0, "uzasadnienie": "ogólnik"}
OK = {"kategoria": "ok", "pewnosc": 1.0, "uzasadnienie": "dobry"}


class Atrapa:
    nazwa_modelu = "atrapa"

    def __init__(self, *odpowiedzi):
        self.odpowiedzi = list(odpowiedzi)
        self.temperatury = []

    def odpowiedz(self, system, uzytkownik, temperatura=None):
        self.temperatury.append(temperatura)
        o = self.odpowiedzi.pop(0) if len(self.odpowiedzi) > 1 else self.odpowiedzi[0]
        if isinstance(o, Exception):
            raise o
        return json.dumps(o)


def test_ok_answer_needs_no_confirmation():
    k = Atrapa(OK)
    w = ocen_alt("Widok na rynek", klient=k, potwierdzenia=2)
    assert (w.werdykt, k.temperatury) == ("ok", [None])


def test_confirmed_problem_has_full_confidence():
    k = Atrapa(BLAD, BLAD, BLAD)
    w = ocen_alt("Grafika artykułu", klient=k, potwierdzenia=2)
    assert (w.werdykt, w.kategoria, w.pewnosc) == ("blad", "zbyt_ogolny", 1.0)
    assert k.temperatury == [None, 0.7, 0.7]


def test_partly_confirmed_problem_has_lower_confidence():
    w = ocen_alt("Grafika artykułu", klient=Atrapa(BLAD, BLAD, OK), potwierdzenia=2)
    assert (w.werdykt, w.pewnosc) == ("blad", 0.667)


def test_false_alarm_overturned_by_majority():
    w = ocen_alt("Strona główna", klient=Atrapa(BLAD, OK, OK), potwierdzenia=2)
    assert (w.werdykt, w.kategoria, w.pewnosc) == ("ok", "ok", 0.667)


def test_low_agreement_goes_to_human():
    # 4 potwierdzenia: 2× błąd, 3× ok -> większość ok; 1 błąd + 2 nieudane -> pewność < progu
    w = ocen_alt("Coś", klient=Atrapa(BLAD, TimeoutError(), TimeoutError(), OK, OK), potwierdzenia=4)
    assert w.werdykt == "ok" and w.pewnosc == 0.4
    w = ocen_alt("Coś", klient=Atrapa(BLAD, TimeoutError(), TimeoutError()), potwierdzenia=2)
    assert (w.werdykt, w.pewnosc) == ("do_weryfikacji", 0.333)


def test_model_error_is_marked_and_not_cached():
    cache = CacheOcen()
    w = ocen_alt("Coś", klient=Atrapa(ConnectionError("refused")), cache=cache)
    assert w.blad_modelu and w.werdykt == "do_weryfikacji"
    assert len(cache) == 0


def test_cache_returns_same_result_without_model():
    cache = CacheOcen()
    k = Atrapa(BLAD, BLAD, BLAD)
    pierwszy = ocen_alt("Grafika artykułu", "Aktualności", klient=k, potwierdzenia=2, cache=cache)
    drugi = ocen_alt("Grafika artykułu", "Aktualności", klient=k, potwierdzenia=2, cache=cache)
    assert not pierwszy.z_cache and drugi.z_cache
    assert (drugi.werdykt, drugi.kategoria, drugi.pewnosc) == (pierwszy.werdykt, pierwszy.kategoria, pierwszy.pewnosc)
    assert len(k.temperatury) == 3
    ocen_alt("Grafika artykułu", "Inny kontekst", klient=k, potwierdzenia=2, cache=cache)
    assert len(k.temperatury) == 6                     # inny prompt – inny klucz


def test_rules_do_not_touch_cache():
    cache = CacheOcen()
    ocen_alt("IMG_0423.jpg", klient=Atrapa(OK), cache=cache)
    assert (len(cache), cache.trafienia, cache.chybienia) == (0, 0, 0)


def test_sqlite_cache_survives_restart(tmp_path):
    sciezka = tmp_path / "cache" / "ai.sqlite"
    CacheOcen(sciezka).zapisz("k1", {"werdykt": "ok"})
    nowy = CacheOcen(sciezka)
    assert nowy.pobierz("k1") == {"werdykt": "ok"} and nowy.trafienia == 1
    assert nowy.pobierz("k2") is None


def test_memory_limit():
    cache = CacheOcen(max_w_pamieci=2)
    for i in range(3):
        cache.zapisz(str(i), {"i": i})
    assert cache.pobierz("0") is None and cache.pobierz("2") == {"i": 2}


def test_bad_cache_path_falls_back_to_memory(tmp_path):
    plik = tmp_path / "plik"
    plik.write_text("x")
    cache = CacheOcen(plik / "ai.sqlite")          # katalog nadrzędny jest plikiem
    cache.zapisz("k", {"a": 1})
    assert cache.pobierz("k") == {"a": 1}


def test_key_is_stable_and_order_sensitive():
    assert klucz("alt", "v3", 1) == klucz("alt", "v3", 1)
    assert klucz("alt", "v3", 1) != klucz("v3", "alt", 1)


# --- poprawki po recenzji PR #45 ------------------------------------------------------------------

def test_failed_confirmation_is_not_cached():
    """Serwer pada w trakcie potwierdzeń -> zaniżona pewność nie może zostać w cache na stałe."""
    cache = CacheOcen()
    w = ocen_alt("Coś", klient=Atrapa(BLAD, TimeoutError(), TimeoutError()), potwierdzenia=2, cache=cache)
    assert (w.pewnosc, w.nieudane_proby, w.blad_modelu) == (0.333, 2, False)
    assert len(cache) == 0
    k = Atrapa(BLAD, BLAD, BLAD)                      # drugi skan, serwer działa – pytamy od nowa
    w = ocen_alt("Coś", klient=k, potwierdzenia=2, cache=cache)
    assert (w.pewnosc, len(k.temperatury), len(cache)) == (1.0, 3, 1)


def test_only_cache_mode():
    cache = CacheOcen()
    k = Atrapa(OK)
    assert ocen_alt("Widok na rynek", klient=k, cache=cache, tylko_cache=True) is None
    assert k.temperatury == []
    ocen_alt("Widok na rynek", klient=k, cache=cache)
    assert ocen_alt("Widok na rynek", klient=k, cache=cache, tylko_cache=True).z_cache
    assert ocen_alt("IMG_1.jpg", klient=k, tylko_cache=True).zrodlo == "regula"   # reguły zawsze


def test_celery_time_limit_is_not_swallowed():
    import pytest
    from celery.exceptions import SoftTimeLimitExceeded

    k = Atrapa(SoftTimeLimitExceeded())
    with pytest.raises(SoftTimeLimitExceeded):
        ocen_alt("Coś", klient=k, potwierdzenia=2)
    assert len(k.temperatury) == 1                   # żadnych kolejnych zapytań po przekroczeniu limitu
