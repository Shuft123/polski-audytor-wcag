"""Krok `linki` w workerze (osoba 3, F10, sprint 3) – bez prawdziwego modelu."""

import json

import pytest

from audytor.ai.cache import CacheOcen
from audytor.worker.kroki import KontekstPodstrony
from audytor.worker.kroki import alt as krok_alt
from audytor.worker.kroki import linki as krok_linki
from audytor.wyniki import WynikStrony

URL = "https://www.wasilkow.pl/"
HTML = """<html><body>
<h2>Aktualności</h2>
<p>Przetarg na przebudowę ul. Lipowej. <a href="/p/1">Czytaj dalej</a></p>
<p>Nabór do przedszkoli 2027. <a href="/p/2">Czytaj dalej</a></p>
<a href="/kontakt">Kontakt</a>
<a href="/plik">regulamin_2026.pdf</a>
<a href="/fb"><img src="fb.png" alt="IMG_1.jpg"></a>
<a href="/pusty"></a>
<div aria-hidden="true"><a href="/u">»</a></div>
</body></html>"""


class Atrapa:
    nazwa_modelu = "atrapa"

    def __init__(self, odpowiedz=None):
        self.odp = odpowiedz or {"kategoria": "ok_z_kontekstem", "uzasadnienie": "ok"}
        self.wywolania = 0

    def odpowiedz(self, system, uzytkownik, temperatura=None):
        self.wywolania += 1
        if isinstance(self.odp, Exception):
            raise self.odp
        return json.dumps(self.odp)


@pytest.fixture(autouse=True)
def czysty_stan(monkeypatch):
    cache = CacheOcen()
    monkeypatch.setattr(krok_alt, "_cache", lambda: cache)
    monkeypatch.setattr(krok_alt, "_bez_modelu", set())
    monkeypatch.delenv("AUDYTOR_AI_W_SKANIE", raising=False)


def kontekst(tmp_path, parametry=None, skan_id=1):
    (tmp_path / "dom.html").write_text(HTML, encoding="utf-8")
    wynik = WynikStrony(url=URL, requested_url=URL, sprawdzono="2026-12-13T18:00:00+00:00")
    return KontekstPodstrony(skan_id=skan_id, wynik=wynik, folder=tmp_path, jest_startowa=True, ustawienia=None,
                             parametry=parametry or {}, otworz=None, pozostalo_s=lambda: 400.0)


def linkowe(ctx):
    return [p for p in ctx.wynik.problemy if p.regula == "ai-cel-linku"]


def test_rules_only_by_default(tmp_path, monkeypatch):
    atrapa = Atrapa()
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa)
    ctx = kontekst(tmp_path)
    krok_linki.ocen_linki(ctx)
    assert atrapa.wywolania == 0
    # tylko nazwa pliku; obraz w linku – F9, pusty link – axe-core, ukryty – pominięty
    assert [(p.zrodlo, p.fragment_html) for p in linkowe(ctx)] == [
        ("heurystyka", '<a href="/plik">regulamin_2026.pdf</a>')]
    assert ctx.wynik.ostrzezenia == [
        "Ocena linków: nieocenione linki o ogólnej nazwie – 2 (model wyłączony – parametr linki_model)"]


def test_model_evaluates_generic_links(tmp_path, monkeypatch):
    atrapa = Atrapa({"kategoria": "niejasny", "uzasadnienie": "?"})
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa)
    ctx = kontekst(tmp_path, {"alt_model": True})        # ten sam przełącznik co alt
    krok_linki.ocen_linki(ctx)
    assert atrapa.wywolania == 6                         # 2 linki × (1 + 2 potwierdzenia)
    ai = [p for p in linkowe(ctx) if p.zrodlo == "ai"]
    assert len(ai) == 2 and all(p.poziom_pewnosci == 1.0 for p in ai)
    assert ctx.wynik.ostrzezenia == []


def test_links_switch_overrides_alt_switch(tmp_path, monkeypatch):
    atrapa = Atrapa()
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa)
    krok_linki.ocen_linki(kontekst(tmp_path, {"alt_model": True, "linki_model": False}))
    assert atrapa.wywolania == 0


def test_limit_and_model_down(tmp_path, monkeypatch):
    atrapa = Atrapa(ConnectionError("refused"))
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa)
    ctx = kontekst(tmp_path, {"alt_model": True}, skan_id=5)
    krok_linki.ocen_linki(ctx)
    assert atrapa.wywolania == 2 and 5 in krok_alt._bez_modelu
    assert "model nie odpowiedział – linki: 2" in ctx.wynik.ostrzezenia[-1]

    atrapa2 = Atrapa()
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa2)
    ctx = kontekst(tmp_path, {"alt_model": True, "linki_max": 1})
    krok_linki.ocen_linki(ctx)
    assert atrapa2.wywolania == 1
    assert "limit linków na podstronę: 1" in ctx.wynik.ostrzezenia[0]


def test_no_snapshot():
    wynik = WynikStrony(url=URL, requested_url=URL, sprawdzono="2026-12-13T18:00:00+00:00")
    ctx = KontekstPodstrony(skan_id=1, wynik=wynik, folder=None, jest_startowa=True, ustawienia=None,
                            parametry={}, otworz=None, pozostalo_s=lambda: 400.0)
    krok_linki.ocen_linki(ctx)
    assert ctx.wynik.ostrzezenia == ["Ocena linków pominięta – brak migawki DOM podstrony"]


def test_link_cache_hits_do_not_use_up_limit(tmp_path, monkeypatch):
    atrapa = Atrapa()
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa)
    parametry = {"alt_model": True, "linki_max": 1}
    krok_linki.ocen_linki(kontekst(tmp_path, parametry, skan_id=1))
    krok_linki.ocen_linki(kontekst(tmp_path, parametry, skan_id=2))
    assert atrapa.wywolania == 2                      # 2 ogólne linki, po jednym nowym na skan
    ctx = kontekst(tmp_path, parametry, skan_id=3)
    krok_linki.ocen_linki(ctx)
    assert atrapa.wywolania == 2 and ctx.wynik.ostrzezenia == []
