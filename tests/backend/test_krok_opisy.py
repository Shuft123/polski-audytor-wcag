"""Model wizyjny w kroku `alt` (osoba 4, F9, sprint 3) – atrapy obu modeli, bez przeglądarki i internetu."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from PIL import Image

import audytor.wizja as wizja
from audytor.ai.cache import CacheOcen
from audytor.worker.kroki import KontekstPodstrony, opisy
from audytor.worker.kroki import alt as krok_alt
from audytor.wyniki import WynikStrony

URL = "https://gmina-testowa.pl/"


class Modele:
    """Atrapy obu modeli i wspólny dziennik: Z = czy alt pasuje, O = opis obrazu, T = model tekstowy."""

    def __init__(self):
        self.dziennik = []
        self.prompty = []
        self.blad_wizji = None
        self.tekstowy = SimpleNamespace(nazwa_modelu="bielik", odpowiedz=self._tekst)
        self.wizyjny = SimpleNamespace(nazwa_modelu="gemma", odpowiedz=self._obraz,
                                       ostatnie_uzycie={"prompt_tokens": 300, "completion_tokens": 20})

    def _tekst(self, system, uzytkownik, temperatura=None):
        self.dziennik.append("T")
        self.prompty.append(uzytkownik)
        return json.dumps({"kategoria": "ok", "pewnosc": 1.0, "uzasadnienie": "x"})

    def _obraz(self, jpeg, system, polecenie):
        zgodnosc = "pasuje" in polecenie
        self.dziennik.append("Z" if zgodnosc else "O")
        if self.blad_wizji:
            raise self.blad_wizji
        if zgodnosc:
            return json.dumps({"na_obrazie": "Czerwony traktor.", "pasuje": "Panorama" not in polecenie, "powod": "Inny."})
        # Numer zapytania w opisie: model nie jest w pełni powtarzalny, cache musi to ukryć.
        return json.dumps({"opis": f"Czerwony traktor, wersja {self.dziennik.count('O')}", "teksty": []})

    def ile(self, znaki):
        return sum(self.dziennik.count(z) for z in znaki)


@pytest.fixture
def modele(monkeypatch):
    m, cache = Modele(), CacheOcen()
    monkeypatch.setattr(krok_alt, "_cache", lambda: cache)
    monkeypatch.setattr(krok_alt, "_bez_modelu", set())
    monkeypatch.setattr(opisy, "_bez_wizji", set())
    monkeypatch.setattr(krok_alt, "_klient_ai", lambda: m.tekstowy)
    monkeypatch.setattr(krok_alt, "_klient_wizji", lambda: m.wizyjny)
    # Plik obrazu zależy od numeru akapitu w selektorze, więc każdy obraz na stronie jest inny.
    monkeypatch.setattr(wizja, "zrzut_elementu",
                        lambda _page, sel: Image.new("RGB", (60, 40), (40 * (sum(map(ord, sel)) % 6), 90, 30)))
    return m


@pytest.fixture
def skanuj(modele, tmp_path):
    """Uruchamia krok alt na stronie z `ile` obrazami; zwraca kontekst podstrony."""
    numer = iter(range(1000))

    def uruchom(ile=3, skan_id=1, pozostalo=400.0, alt="Czerwony traktor", html=None, **parametry):
        folder = tmp_path / f"podstrona-{next(numer)}"
        folder.mkdir()
        html = html or '<img src="{i}.jpg" alt="{alt} {i}">'
        obrazy = "".join(f"<p>Aktualność {i} {html.format(i=i, alt=alt)}</p>" for i in range(ile))
        (folder / "dom.html").write_text(f"<html><body>{obrazy}</body></html>", encoding="utf-8")

        @contextmanager
        def otworz(url):
            yield SimpleNamespace(page="strona", final_url=url)

        ctx = KontekstPodstrony(
            skan_id=skan_id, folder=folder, jest_startowa=True, ustawienia=None, otworz=otworz,
            wynik=WynikStrony(url=URL, requested_url=URL, sprawdzono="2026-12-14T10:00:00+00:00"),
            parametry={"alt_model": True, "alt_wizja": True, "alt_potwierdzenia": 0, **parametry},
            pozostalo_s=lambda: pozostalo)
        krok_alt.ocen_alty(ctx)
        return ctx

    return uruchom


def test_alt_not_matching_image_becomes_problem(skanuj, modele):
    ctx = skanuj(1, alt="Panorama miasta")
    [problem] = ctx.wynik.problemy
    assert problem.opis == "Tekst alternatywny nie pasuje do treści obrazu."
    assert (problem.zrodlo, problem.status, problem.kryteria_wcag) == ("ai", "do_weryfikacji", ["1.1.1"])
    assert problem.poziom_pewnosci == opisy.PEWNOSC_NIEZGODNOSCI
    assert problem.uzasadnienie == "Na obrazie: Czerwony traktor. Inny."
    assert "".join(modele.dziennik) == "Z"               # bez opisu i bez pytania modelu tekstowego


def test_matching_alt_is_judged_with_image_description(skanuj, modele):
    ctx = skanuj(1)
    assert ctx.wynik.problemy == []
    assert "Opis obrazu (model wizyjny): Czerwony traktor, wersja 1." in modele.prompty[0]


def test_all_vision_questions_come_before_text_model(skanuj, modele):
    skanuj(3)
    assert "".join(modele.dziennik) == "ZOZOZOTTT"       # jedno przełączenie modelu na podstronę


@pytest.mark.parametrize("w_linku, bok, ikona", [(True, 40, True), (True, 160, False), (False, 40, False)])
def test_link_icons_are_not_asked_directly(w_linku, bok, ikona):
    """Alt ikony w linku mówi, co robi link („Szukaj”), a nie co widać („lupa”) – ocenia go model tekstowy."""
    assert opisy.jest_ikona_linku(SimpleNamespace(w_linku=w_linku), Image.new("RGB", (bok * 2, bok))) is ikona


def test_linked_image_gets_no_description(skanuj, modele, monkeypatch):
    """Z opisem obrazu model tekstowy ocenia wygląd, a alt w linku ma mówić, dokąd prowadzi link."""
    monkeypatch.setattr(opisy, "MAX_IKONA_PX", 10)
    skanuj(2, html='<a href="/e"><img src="{i}.jpg" alt="Wejdź na e-usługi {i}"></a>')
    assert "".join(modele.dziennik) == "ZZTT"
    assert not any("Opis obrazu" in p for p in modele.prompty)


def test_vision_works_without_text_model(skanuj, modele):
    ctx = skanuj(2, alt="Panorama miasta", alt_model=False)
    assert "".join(modele.dziennik) == "ZZ"
    assert len(ctx.wynik.problemy) == 2


def test_second_scan_asks_neither_model(skanuj, modele):
    skanuj(3, skan_id=1)
    assert (modele.ile("ZO"), modele.ile("T")) == (6, 3)
    skanuj(3, skan_id=2)
    assert (modele.ile("ZO"), modele.ile("T")) == (6, 3)


def test_limit_counts_images_not_answers_from_cache(skanuj, modele):
    skanuj(4, alt_max_wizja=2)
    assert modele.ile("Z") == modele.ile("O") == 2
    skanuj(4, alt_max_wizja=2)
    assert modele.ile("Z") == modele.ile("O") == 4       # dwa pierwsze z cache, dwa kolejne teraz


def test_dead_vision_server_is_asked_twice_per_scan(skanuj, modele):
    modele.blad_wizji = TimeoutError("timed out")
    ctx = skanuj(6, skan_id=7)
    assert modele.ile("ZO") == 2 and modele.ile("T") == 6         # alty ocenione mimo braku opisów
    assert any("model wizyjny nie odpowiada (TimeoutError" in o for o in ctx.wynik.ostrzezenia)

    ctx = skanuj(6, skan_id=7, alt="Inny obraz")                  # kolejna podstrona tego samego skanu
    assert modele.ile("ZO") == 2
    assert any("nie odpowiadał na wcześniejszej podstronie" in o for o in ctx.wynik.ostrzezenia)
    skanuj(6, skan_id=8)                                          # nowy skan próbuje od nowa
    assert modele.ile("ZO") == 4


def test_no_time_means_no_vision(skanuj, modele):
    ctx = skanuj(2, pozostalo=opisy.ZAPAS_S - 1)
    assert modele.ile("ZO") == 0 and modele.ile("T") == 2
    assert any("bez sprawdzenia modelem wizyjnym – 2" in o for o in ctx.wynik.ostrzezenia)


def test_answers_and_cost_are_saved_next_to_the_page(skanuj):
    ctx = skanuj(2)
    dane = json.loads((ctx.folder / opisy.PLIK_OPISOW).read_text(encoding="utf-8"))
    assert dane["model"] == "gemma"
    assert [(o["alt"], o["zgodnosc"]["pasuje"]) for o in dane["obrazy"]] == [
        ("Czerwony traktor 0", True), ("Czerwony traktor 1", True)]
    assert (dane["pomiar"]["zapytania"], dane["pomiar"]["tokeny_wejscie"]) == (4, 1200)


def test_task_time_limit_is_not_swallowed(skanuj, modele):
    modele.blad_wizji = SoftTimeLimitExceeded()
    with pytest.raises(SoftTimeLimitExceeded):
        skanuj(2)
