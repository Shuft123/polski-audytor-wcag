"""Kolejka trybu „witryna” (F4, sprint 3): odkrywanie -> paczki -> zakończenie – bez Redisa i przeglądarki."""

import json
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import pytest

from audytor.axe import axe_na_problemy
from audytor.crawler.render import RenderError
from audytor.db import Skan, StatusPodstrony, StatusSkanu, dodaj_odkryte
from audytor.worker import kolejka
from audytor.worker.kroki import Kroki, KrokSkanu
from audytor.worker.odkrywanie import OdkrywanieNieudane
from audytor.wyniki import WynikStrony

AXE = Path(__file__).parent.parent / "axe" / "data" / "axe_wynik_przyklad.json"
START = "https://gmina-testowa.pl/"
PODSTRONY = [START + p for p in ("kontakt", "aktualnosci", "urzad", "bip", "mapa")]
BEZ_RENDERERA = lambda _ustawienia: nullcontext(None)   # noqa: E731


def _wynik(url: str, http: int = 200) -> WynikStrony:
    problemy = axe_na_problemy(json.loads(AXE.read_text(encoding="utf-8")), url)
    return WynikStrony(url=url, requested_url=url, sprawdzono="2026-12-15T12:00:00+00:00", problemy=problemy,
                       narzedzia={"axe-core": "4.12.1"}, migawka="m", http_status=http)


@pytest.fixture
def strony(monkeypatch):
    """Podmienia skanuj_strone: wynik albo wyjątek z `bledy`, kod HTTP z `http`."""
    from audytor.worker import zadania

    stan = {"wywolania": [], "bledy": {}, "http": {}}

    def skanuj(renderer, url, out_dir, name=None):
        stan["wywolania"].append(url)
        if url in stan["bledy"]:
            raise stan["bledy"][url]
        return _wynik(url, stan["http"].get(url, 200)), Path(out_dir) / "x"

    monkeypatch.setattr(zadania, "skanuj_strone", skanuj)
    return stan


def _udawane_odkrywanie(adresy):
    def odkryj(sesje, skan_id, ustawienia):
        with sesje() as s:
            skan = s.get(Skan, skan_id)
            dodane = dodaj_odkryte(s, skan, [{"url": u, "depth": 0 if u == START else 1} for u in adresy])
            skan.odkrywanie = {"site_url": START, "stop_reason": "kolejka_pusta"}
            skan.dokumenty = [START + "pliki/plan.pdf"]
            s.commit()
            return dodane
    return odkryj


def _skan(sesje, parametry=None, **pola) -> int:
    with sesje() as s:
        pola.setdefault("status", StatusSkanu.OCZEKUJE)
        skan = Skan(url_startowy=START, utworzono=datetime.now(timezone.utc),
                    parametry=parametry or {"tryb": "witryna", "glebokosc": 2, "max_podstron": 20}, **pola)
        s.add(skan)
        s.commit()
        return skan.id


def _krok_skanu(zapis):
    def krok(ctx):
        zapis.append(ctx)
        ctx.deklaracja = {"site_url": ctx.url_startowy, "found": False, "declaration_url": None, "method": "brak",
                          "confidence": 0.0, "verified": False, "a11y_ids": [], "missing_required_ids": [],
                          "candidates": [], "warnings": [], "status": "nie_znaleziono"}
    return Kroki(skanu=(KrokSkanu("deklaracja", krok),))


def _cala_kolejka(sesje, ustawienia, skan_id, rozmiar=2, kroki_skanu=None, pauzy=None):
    assert kolejka.wykonaj_odkrywanie(sesje, skan_id, ustawienia, odkryj=_udawane_odkrywanie([START, *PODSTRONY]))
    paczki = 0
    spij = (pauzy if pauzy is not None else []).append
    while kolejka.skanuj_paczke(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, rozmiar=rozmiar,
                                spij=spij, kroki=Kroki()):
        paczki += 1
    return paczki + 1, kolejka.zakoncz_skan(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, spij=spij,
                                            kroki=kroki_skanu or Kroki())


def test_site_scan_goes_through_discovery_packages_and_finish(sesje, ustawienia, strony):
    skan_id = _skan(sesje)
    kontekst = []
    paczki, status = _cala_kolejka(sesje, ustawienia, skan_id, rozmiar=2, kroki_skanu=_krok_skanu(kontekst))

    assert status == StatusSkanu.ZAKONCZONY
    assert paczki == 3                                   # 6 podstron po 2
    assert strony["wywolania"] == [START, *PODSTRONY]    # kolejność odkrycia, każda raz
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        assert all(p.status == StatusPodstrony.GOTOWA for p in skan.podstrony)
        assert skan.deklaracja is not None and skan.deklaracja.status == "nie_znaleziono"
        assert skan.podsumowanie["liczba_podstron"] == 6          # policzone raz, zapisane w skanie
        assert skan.zakonczono is not None
    ctx = kontekst[0]
    assert ctx.startowa.url == START and len(ctx.podstrony) == 6
    assert ctx.folder_startowej == ustawienia.wyniki_dir / f"skan-{skan_id}" / "m"


def test_pause_is_kept_between_pages_and_packages(sesje, ustawienia, strony):
    from dataclasses import replace

    skan_id = _skan(sesje)
    pauzy: list[float] = []
    _cala_kolejka(sesje, replace(ustawienia, opoznienie_s=2.0), skan_id, rozmiar=2, pauzy=pauzy)
    # 6 podstron w 3 paczkach: pauza przed każdą poza pierwszą – także na początku 2. i 3. paczki.
    assert len(pauzy) == 5 and all(1.5 < p <= 2.0 for p in pauzy)


def test_pause_uses_site_after_redirect(sesje, ustawienia, strony):
    """Strona startowa przekierowała na bip.gmina… – pauza liczy się od zapytań do tej witryny (uwaga z PR #44)."""
    from dataclasses import replace

    bip = "https://bip.gmina-testowa.pl/"
    skan_id = _skan(sesje, ostatnie_zapytanie=datetime.now(timezone.utc) - timedelta(seconds=0.5),
                    odkrywanie={"site_url": bip}, status=StatusSkanu.W_TRAKCIE)
    with sesje() as s:
        dodaj_odkryte(s, s.get(Skan, skan_id), [bip, bip + "kontakt"])
        s.commit()
    pauzy: list[float] = []
    kolejka.skanuj_paczke(sesje, skan_id, replace(ustawienia, opoznienie_s=3.0), renderer=BEZ_RENDERERA,
                          spij=pauzy.append, kroki=Kroki())
    assert 2.0 < pauzy[0] <= 2.5 and len(pauzy) == 2


def test_failed_discovery_marks_scan_as_error(sesje, ustawienia, strony):
    skan_id = _skan(sesje)

    def odkryj(*_):
        raise OdkrywanieNieudane("Strona startowa zwróciła błąd HTTP 404")

    assert not kolejka.wykonaj_odkrywanie(sesje, skan_id, ustawienia, odkryj=odkryj)
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        assert skan.status == StatusSkanu.BLAD and "404" in skan.opis_bledu
    assert not kolejka.skanuj_paczke(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, kroki=Kroki())
    assert strony["wywolania"] == []


def test_broken_pages_do_not_stop_scan(sesje, ustawienia, strony):
    strony["bledy"] = {PODSTRONY[0]: RenderError("Przekroczono limit 30000 ms")}
    strony["http"] = {PODSTRONY[1]: 500}
    skan_id = _skan(sesje)
    _, status = _cala_kolejka(sesje, ustawienia, skan_id)

    assert status == StatusSkanu.ZAKONCZONY
    with sesje() as s:
        po_adresie = {p.url: p for p in s.get(Skan, skan_id).podstrony}
        assert po_adresie[PODSTRONY[0]].status == StatusPodstrony.BLAD
        assert "30000" in po_adresie[PODSTRONY[0]].blad
        blad_500 = po_adresie[PODSTRONY[1]]          # serwer zwrócił 500 – to nie jest strona „bez problemów”
        assert blad_500.status == StatusPodstrony.BLAD and "HTTP 500" in blad_500.blad and blad_500.problemy == []
        assert sum(p.status == StatusPodstrony.GOTOWA for p in po_adresie.values()) == 4


def test_package_out_of_time_returns_pages_to_queue(sesje, ustawienia, strony):
    skan_id = _skan(sesje)
    kolejka.wykonaj_odkrywanie(sesje, skan_id, ustawienia, odkryj=_udawane_odkrywanie([START, *PODSTRONY]))

    zostalo = kolejka.skanuj_paczke(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, rozmiar=4, budzet_s=0,
                                    spij=lambda _: None, kroki=Kroki())
    assert zostalo and strony["wywolania"] == [START]          # pierwsza zawsze – paczka posuwa skan
    with sesje() as s:
        statusy = [p.status for p in s.get(Skan, skan_id).podstrony]
    assert statusy == [StatusPodstrony.GOTOWA] + [StatusPodstrony.OCZEKUJE] * 5


def test_interrupted_pages_are_taken_again(sesje, ustawienia, strony):
    """Padnięty worker zostawił podstrony „w_trakcie” – ponowienie paczki je dokończy."""
    skan_id = _skan(sesje, status=StatusSkanu.W_TRAKCIE, odkrywanie={"site_url": START})
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        dodaj_odkryte(s, skan, [START, PODSTRONY[0]])
        skan.podstrony[0].status = StatusPodstrony.W_TRAKCIE
        s.commit()
    assert not kolejka.skanuj_paczke(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, spij=lambda _: None,
                                     kroki=Kroki())
    assert strony["wywolania"] == [START, PODSTRONY[0]]


def test_given_up_package_marks_its_pages_and_scan_still_finishes(sesje, ustawienia, strony):
    skan_id = _skan(sesje, status=StatusSkanu.W_TRAKCIE, odkrywanie={"site_url": START})
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        dodaj_odkryte(s, skan, [START, *PODSTRONY[:2]])
        s.commit()
    kolejka.skanuj_paczke(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, rozmiar=1, spij=lambda _: None,
                          kroki=Kroki())
    with sesje() as s:
        for p in s.get(Skan, skan_id).podstrony[1:2]:
            p.status = StatusPodstrony.W_TRAKCIE
        s.commit()

    kolejka.porzuc_paczke(sesje, skan_id, "błąd paczki po ponowieniach: przeglądarka nie wstała")

    with sesje() as s:
        statusy = [(p.status, p.blad) for p in s.get(Skan, skan_id).podstrony]
    assert statusy[1][0] == StatusPodstrony.BLAD and "przeglądarka" in statusy[1][1]
    assert statusy[2] == (StatusPodstrony.OCZEKUJE, None)
    assert kolejka.zakoncz_skan(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, kroki=Kroki()) \
        == StatusSkanu.ZAKONCZONY
    with sesje() as s:
        assert s.get(Skan, skan_id).podstrony[2].status == StatusPodstrony.BLAD    # nic nie zostaje „oczekuje”


def test_scan_without_any_checked_page_is_error(sesje, ustawienia, strony):
    strony["bledy"] = {u: RenderError("Strona nie odpowiada") for u in [START, *PODSTRONY]}
    skan_id = _skan(sesje)
    _, status = _cala_kolejka(sesje, ustawienia, skan_id, rozmiar=10)
    assert status == StatusSkanu.BLAD
    with sesje() as s:
        assert s.get(Skan, skan_id).opis_bledu == "Strona nie odpowiada"


def test_repeated_tasks_do_nothing_after_finish(sesje, ustawienia, strony):
    skan_id = _skan(sesje)
    _cala_kolejka(sesje, ustawienia, skan_id)
    wywolania = len(strony["wywolania"])
    assert not kolejka.wykonaj_odkrywanie(sesje, skan_id, ustawienia, odkryj=_udawane_odkrywanie([START]))
    assert not kolejka.skanuj_paczke(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA, kroki=Kroki())
    assert kolejka.zakoncz_skan(sesje, skan_id, ustawienia, renderer=BEZ_RENDERERA) == StatusSkanu.ZAKONCZONY
    assert len(strony["wywolania"]) == wywolania


# --- zadania Celery (bez brokera: task_always_eager) -------------------------------------------------------


@pytest.fixture
def celery_bez_brokera(monkeypatch, sesje, ustawienia, strony):
    from audytor.worker.celery_app import app

    monkeypatch.setitem(app.conf, "task_always_eager", True)
    monkeypatch.setenv("AUDYTOR_DB_URL", ustawienia.db_url)
    monkeypatch.setenv("AUDYTOR_WYNIKI_DIR", str(ustawienia.wyniki_dir))
    monkeypatch.setattr(kolejka, "_sesje", lambda _url: sesje)
    monkeypatch.setattr(kolejka, "odkryj_podstrony", _udawane_odkrywanie([START, *PODSTRONY]))
    monkeypatch.setattr(kolejka.wykonaj_odkrywanie, "__defaults__", (kolejka.odkryj_podstrony,))
    monkeypatch.setattr(kolejka, "skanuj_paczke", partial(kolejka.skanuj_paczke, renderer=BEZ_RENDERERA,
                                                          spij=lambda _: None, kroki=Kroki()))
    monkeypatch.setattr(kolejka, "zakoncz_skan", partial(kolejka.zakoncz_skan, renderer=BEZ_RENDERERA,
                                                         kroki=Kroki()))
    return strony


def test_scan_task_from_api_runs_whole_site_chain(monkeypatch, sesje, celery_bez_brokera):
    from audytor.worker import zadania

    monkeypatch.setattr(zadania, "_sesje", lambda _url: sesje)
    skan_id = _skan(sesje)

    assert zadania.skanuj_strone_zadanie.apply(args=[skan_id]).get() == "odkrywanie"

    with sesje() as s:
        skan = s.get(Skan, skan_id)
        assert skan.status == StatusSkanu.ZAKONCZONY
        assert len(skan.podstrony) == 6 and skan.podsumowanie is not None
    assert celery_bez_brokera["wywolania"] == [START, *PODSTRONY]


def test_package_task_retries_and_then_gives_up(monkeypatch, sesje, celery_bez_brokera):
    """Paczka padła 3 razy (przeglądarka nie wstaje) – podstrony z błędem, skan i tak się kończy."""
    proby = []

    def zepsuta(*args, **kw):
        proby.append(1)
        raise RenderError("Chromium nie wystartował")

    skan_id = _skan(sesje)
    kolejka.wykonaj_odkrywanie(sesje, skan_id, kolejka.Ustawienia.ze_srodowiska(),
                               odkryj=_udawane_odkrywanie([START]))
    with sesje() as s:
        s.get(Skan, skan_id).podstrony[0].status = StatusPodstrony.W_TRAKCIE
        s.commit()
    monkeypatch.setattr(kolejka, "skanuj_paczke", zepsuta)

    kolejka.skanuj_paczke_zadanie.apply(args=[skan_id])

    assert len(proby) == 1 + kolejka.MAKS_PONOWIEN
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        assert skan.podstrony[0].status == StatusPodstrony.BLAD
        assert "Chromium" in skan.podstrony[0].blad
        assert skan.status == StatusSkanu.BLAD               # jedyna podstrona z błędem -> skan „blad”
