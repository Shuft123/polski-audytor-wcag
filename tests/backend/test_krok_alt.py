"""Krok `alt` w workerze (osoba 3, F9, sprint 3) – bez prawdziwego modelu (atrapa klienta)."""

import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from audytor.ai.cache import CacheOcen
from audytor.worker.kroki import KontekstPodstrony
from audytor.worker.kroki import alt as krok_alt
from audytor.wyniki import WynikStrony

MIGAWKI = Path(__file__).parents[1] / "data" / "snapshots"
URL = "https://www.bialystok.pl/"

HTML = """<html><body>
<p>Dożynki gminne 2026 <img src="a.jpg" alt="IMG_0423.jpg"></p>
<p>Nowy budynek przedszkola <img src="b.jpg" alt="Przedszkole przy ul. Leśnej"></p>
<p>Rynek <img src="c.jpg" alt="Widok na rynek z ratusza"></p>
<p><img src="d.jpg" alt="Panorama miasta"></p>
<a href="/kontakt"><img src="e.png" alt="">Kontakt</a>
<img src="f.jpg">
</body></html>"""


class AtrapaKlienta:
    nazwa_modelu = "atrapa"

    def __init__(self, *odpowiedzi):
        self.odpowiedzi = list(odpowiedzi) or [{"kategoria": "ok", "pewnosc": 1.0, "uzasadnienie": "ok"}]
        self.wywolania = []

    def odpowiedz(self, system, uzytkownik, temperatura=None):
        self.wywolania.append((uzytkownik, temperatura))
        o = self.odpowiedzi.pop(0) if len(self.odpowiedzi) > 1 else self.odpowiedzi[0]
        if isinstance(o, Exception):
            raise o
        return json.dumps(o, ensure_ascii=False)


@pytest.fixture(autouse=True)
def czysty_stan(monkeypatch):
    cache = CacheOcen()
    monkeypatch.setattr(krok_alt, "_cache", lambda: cache)
    monkeypatch.setattr(krok_alt, "_bez_modelu", set())
    monkeypatch.delenv("AUDYTOR_AI_W_SKANIE", raising=False)
    monkeypatch.delenv("AUDYTOR_AI_WIZJA_W_SKANIE", raising=False)
    return cache


@pytest.fixture
def klient(monkeypatch):
    atrapa = AtrapaKlienta()
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: atrapa)
    return atrapa


def migawka(tmp_path, html=HTML, nazwa="strona"):
    folder = tmp_path / nazwa
    folder.mkdir()
    (folder / "dom.html").write_text(html, encoding="utf-8")
    return folder


def kontekst(folder, parametry=None, pozostalo=400.0, skan_id=1, otworz=None):
    wynik = WynikStrony(url=URL, requested_url=URL, sprawdzono="2026-12-13T18:00:00+00:00")

    def nie_otwieraj(_url):
        raise AssertionError("strona nie powinna być otwierana")

    return KontekstPodstrony(skan_id=skan_id, wynik=wynik, folder=folder, jest_startowa=True, ustawienia=None,
                             parametry=parametry or {}, otworz=otworz or nie_otwieraj,
                             pozostalo_s=lambda: pozostalo)


def problemy(ctx):
    return [p for p in ctx.wynik.problemy if p.regula == "ai-alt-tekst"]


# --- tryb bez modelu (domyślny, CI) -------------------------------------------------------------

def test_rules_only_by_default(tmp_path, klient):
    ctx = kontekst(migawka(tmp_path))
    krok_alt.ocen_alty(ctx)

    assert klient.wywolania == []
    assert [(p.zrodlo, p.status, p.selektor) for p in problemy(ctx)] == [
        ("heurystyka", "do_weryfikacji", "html > body > p:nth-of-type(1) > img")]
    assert ctx.wynik.ostrzezenia == [
        "Ocena altów: nieocenione obrazy – 3 (model wyłączony – parametr alt_model)"]


def test_missing_alt_is_left_to_axe(tmp_path):
    ctx = kontekst(migawka(tmp_path, '<img src="f.jpg"><img src="g.jpg" alt="logo">'))
    krok_alt.ocen_alty(ctx)
    assert [p.fragment_html for p in problemy(ctx)] == ['<img src="g.jpg" alt="logo">']


def test_no_snapshot_gives_warning():
    ctx = kontekst(None)
    krok_alt.ocen_alty(ctx)
    assert ctx.wynik.problemy == []
    assert ctx.wynik.ostrzezenia == ["Ocena altów pominięta – brak migawki DOM podstrony"]


def test_real_snapshot_without_model(tmp_path):
    folder = tmp_path / "wasilkow-pl"
    shutil.copytree(MIGAWKI / "wasilkow-pl", folder)
    ctx = kontekst(folder)
    krok_alt.ocen_alty(ctx)
    p = problemy(ctx)
    assert p and all(x.zrodlo == "heurystyka" for x in p)
    assert len({x.id for x in p}) == len(p)
    assert ctx.dodaj_problemy(p) == 0          # drugi raz – bez duplikatów


# --- z modelem ----------------------------------------------------------------------------------

def test_model_evaluates_only_cases_rules_leave_open(tmp_path, klient):
    klient.odpowiedzi = [{"kategoria": "ok", "pewnosc": 1.0, "uzasadnienie": "dobry alt"}]
    ctx = kontekst(migawka(tmp_path), {"alt_model": True})
    krok_alt.ocen_alty(ctx)

    assert len(klient.wywolania) == 3          # 3 obrazy nierozstrzygnięte regułami
    assert all('Alt: "IMG_0423.jpg"' not in u for u, _ in klient.wywolania)
    assert [p.zrodlo for p in problemy(ctx)] == ["heurystyka"]
    assert ctx.wynik.ostrzezenia == []


def test_problem_confirmed_by_repeated_questions(tmp_path, klient):
    blad = {"kategoria": "zbyt_ogolny", "pewnosc": 1.0, "uzasadnienie": "ogólnik"}
    ok = {"kategoria": "ok", "pewnosc": 1.0, "uzasadnienie": "ok"}
    # obraz 1: problem potwierdzony 2/2; obraz 2: problem obalony przez potwierdzenia; obraz 3: ok
    klient.odpowiedzi = [blad, blad, blad, blad, ok, ok, ok]
    ctx = kontekst(migawka(tmp_path), {"alt_model": "tak"})
    krok_alt.ocen_alty(ctx)

    ai = [p for p in problemy(ctx) if p.zrodlo == "ai"]
    assert len(ai) == 1 and ai[0].poziom_pewnosci == 1.0
    assert len(klient.wywolania) == 7
    assert [t for _, t in klient.wywolania] == [None, 0.7, 0.7, None, 0.7, 0.7, None]


def test_image_limit_per_page(tmp_path, klient):
    ctx = kontekst(migawka(tmp_path), {"alt_model": True, "alt_max_obrazow": 1})
    krok_alt.ocen_alty(ctx)
    assert len(klient.wywolania) == 1
    assert "nieocenione obrazy – 2 (limit obrazów na podstronę: 1" in ctx.wynik.ostrzezenia[0]


def test_no_model_when_scan_time_is_short(tmp_path, klient):
    ctx = kontekst(migawka(tmp_path), {"alt_model": True}, pozostalo=krok_alt.ZAPAS_S - 1)
    krok_alt.ocen_alty(ctx)
    assert klient.wywolania == []
    assert [p.zrodlo for p in problemy(ctx)] == ["heurystyka"]   # reguły działają zawsze


def test_model_down_switches_scan_to_rules(tmp_path, klient):
    klient.odpowiedzi = [ConnectionError("Connection refused")]
    ctx = kontekst(migawka(tmp_path), {"alt_model": True}, skan_id=7)
    krok_alt.ocen_alty(ctx)

    assert len(klient.wywolania) == krok_alt.MAX_BLEDOW_MODELU
    assert all(p.zrodlo == "heurystyka" for p in problemy(ctx))      # błąd modelu nie jest problemem
    assert "Ocena altów: model nie odpowiedział – obrazy: 2" in ctx.wynik.ostrzezenia

    ctx2 = kontekst(migawka(tmp_path, nazwa="druga"), {"alt_model": True}, skan_id=7)
    krok_alt.ocen_alty(ctx2)
    assert len(klient.wywolania) == krok_alt.MAX_BLEDOW_MODELU     # kolejna podstrona – bez prób
    assert "model nie odpowiadał" in ctx2.wynik.ostrzezenia[0]


def test_cache_skips_model_for_repeated_images(tmp_path, klient, czysty_stan):
    krok_alt.ocen_alty(kontekst(migawka(tmp_path, nazwa="p1"), {"alt_model": True}))
    krok_alt.ocen_alty(kontekst(migawka(tmp_path, nazwa="p2"), {"alt_model": True}))
    assert len(klient.wywolania) == 3            # druga podstrona (ten sam szablon) – wszystko z cache
    assert czysty_stan.trafienia == 3


def test_model_client_error_falls_back_to_rules(tmp_path, monkeypatch):
    def brak():
        raise RuntimeError("Brak biblioteki openai")

    monkeypatch.setattr(krok_alt, "_klient_ai", brak)
    ctx = kontekst(migawka(tmp_path), {"alt_model": True})
    krok_alt.ocen_alty(ctx)
    assert ctx.wynik.ostrzezenia[0] == "Ocena altów bez modelu – Brak biblioteki openai"
    assert [p.zrodlo for p in problemy(ctx)] == ["heurystyka"]


# --- opis obrazu (osoba 4) ----------------------------------------------------------------------

def test_image_description_goes_into_prompt(tmp_path, klient, monkeypatch):
    import audytor.wizja as wizja

    otwarcia = []

    @contextmanager
    def otworz(url):
        otwarcia.append(url)
        yield SimpleNamespace(page="strona", final_url=url)

    # Każdy obraz to inny plik (inny kolor) – ten sam plik zostałby opisany raz (cache opisów).
    kolory = iter([(200, 0, 0), (0, 200, 0), (0, 0, 200)])
    monkeypatch.setattr(wizja, "zrzut_elementu", lambda page, sel: Image.new("RGB", (40, 40), next(kolory)))
    monkeypatch.setattr(krok_alt, "_klient_wizji", lambda: SimpleNamespace(
        nazwa_modelu="gemma", odpowiedz=lambda *a: '{"opis": "Plac zabaw przed budynkiem", "teksty": [], "pasuje": true}'))
    ctx = kontekst(migawka(tmp_path), {"alt_model": True, "alt_wizja": True, "alt_max_wizja": 2}, otworz=otworz)
    krok_alt.ocen_alty(ctx)

    assert otwarcia == [URL]                    # strona otwarta raz na podstronę
    z_opisem = [u for u, _ in klient.wywolania if "Opis obrazu (model wizyjny): Plac zabaw" in u]
    assert len(z_opisem) == 2 and len(klient.wywolania) == 3


def test_page_not_opened_when_vision_off(tmp_path, klient):
    ctx = kontekst(migawka(tmp_path), {"alt_model": True, "alt_wizja": False})
    krok_alt.ocen_alty(ctx)            # otworz() rzuca AssertionError, gdyby był wołany
    assert len(klient.wywolania) == 3


def test_vision_failure_does_not_stop_evaluation(tmp_path, klient, monkeypatch):
    def otworz(_url):
        raise TimeoutError("strona nie wstała")

    monkeypatch.setattr(krok_alt, "_klient_wizji", lambda: SimpleNamespace(nazwa_modelu="gemma"))
    ctx = kontekst(migawka(tmp_path), {"alt_model": True, "alt_wizja": True}, otworz=otworz)
    krok_alt.ocen_alty(ctx)
    assert len(klient.wywolania) == 3
    assert any("opis obrazów wyłączony – strona nie wstała" in o for o in ctx.wynik.ostrzezenia)


@pytest.mark.parametrize("obraz_alt, w_linku, oczekiwane", [
    ("Plac zabaw", False, True), ("Plac zabaw", True, True), ("", False, True), ("", True, False), (None, False, False),
])
def test_which_images_need_description(obraz_alt, w_linku, oczekiwane):
    obraz = SimpleNamespace(alt=obraz_alt, w_linku=w_linku)
    assert krok_alt.potrzebuje_opisu(obraz) is oczekiwane


# --- opcje ---------------------------------------------------------------------------------------

def test_options_from_parameters_and_environment():
    o = krok_alt.OpcjeAlt.z_parametrow({}, env={})
    assert (o.model, o.wizja, o.max_obrazow, o.potwierdzenia) == (False, False, 20, 2)
    assert krok_alt.OpcjeAlt.z_parametrow({}, env={"AUDYTOR_AI_W_SKANIE": "1"}).model
    assert not krok_alt.OpcjeAlt.z_parametrow({"alt_model": False}, env={"AUDYTOR_AI_W_SKANIE": "1"}).model
    o = krok_alt.OpcjeAlt.z_parametrow({"alt_max_obrazow": "9999", "alt_potwierdzenia": "x", "alt_wizja": 1}, env={})
    assert (o.max_obrazow, o.potwierdzenia, o.wizja) == (krok_alt.MAX_OBRAZOW, 2, True)   # wizja działa też bez modelu tekstowego


def test_cache_hits_do_not_use_up_model_limit(tmp_path, klient, czysty_stan):
    """Recenzja PR #45: limit alt_max_obrazow liczy tylko zapytania do modelu – kolejne skany oceniają kolejne obrazy."""
    parametry = {"alt_model": True, "alt_max_obrazow": 1, "alt_potwierdzenia": 0}
    for i in range(3):
        krok_alt.ocen_alty(kontekst(migawka(tmp_path, nazwa=f"skan{i}"), parametry, skan_id=10 + i))
    assert len(klient.wywolania) == 3                 # każdy skan: 1 nowe zapytanie, reszta z cache
    ctx = kontekst(migawka(tmp_path, nazwa="skan4"), parametry, skan_id=20)
    krok_alt.ocen_alty(ctx)
    assert len(klient.wywolania) == 3                 # wszystko już w cache – nic nieocenionego
    assert not any("nieocenione" in o for o in ctx.wynik.ostrzezenia)


def test_cache_used_when_scan_time_is_short(tmp_path, klient):
    krok_alt.ocen_alty(kontekst(migawka(tmp_path, nazwa="p1"), {"alt_model": True}))
    ctx = kontekst(migawka(tmp_path, nazwa="p2"), {"alt_model": True}, pozostalo=krok_alt.ZAPAS_S - 1)
    krok_alt.ocen_alty(ctx)
    assert len(klient.wywolania) == 3 and ctx.wynik.ostrzezenia == []
