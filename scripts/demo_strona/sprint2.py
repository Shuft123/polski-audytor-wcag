"""Strona pokazowa – część sprintu 2: akcje w tle z postępem (po jednej zakładce na osobę).

Jak sprint 1: tylko WYWOŁUJE moduły projektu, niczego w nich nie zmienia. Wyniki w demo-wyniki/sprint2/.
Zakładka osoby 6 uruchamia prawdziwe API (`audytor.api.create_app`) i prawdziwy worker
(`audytor.worker.zadania.wykonaj_skan`) w tym samym procesie – z bazą SQLite zamiast PostgreSQL
i wątkiem zamiast Celery/Redisa, więc działa bez Dockera.
"""

from __future__ import annotations

import csv
import json
import shutil
import tempfile
import threading
import time
import traceback
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field

from audytor.crawler.render import Renderer, RenderError, RobotsDisallowedError
from audytor.crawler.snapshot import SCREENSHOT_FILES, save_snapshot

REPO = Path(__file__).resolve().parents[2]
DANE_TESTOWE = REPO / "tests" / "data"
PLIK_ALT_S2 = REPO / "docs" / "wyniki" / "alt_wyniki_sprint2.csv"
PLIKI_WIZJI = {
    "Gemma 3 4B": REPO / "docs" / "wyniki" / "wizja_gemma3_4b.csv",
    "Qwen2.5-VL 3B (CPU)": REPO / "docs" / "wyniki" / "wizja_qwen2.5vl_3b_cpu.csv",
    "Qwen2.5-VL 7B": REPO / "docs" / "wyniki" / "wizja_qwen2.5vl_7b.csv",
}
MAX_PDF_B = 15 * 1024 * 1024   # większe pliki (np. informatory 200 MB) pomijamy – pokaz ma trwać sekundy
MAX_PDF_S = 45                   # i nie dłużej niż tyle na pobieranie

router = APIRouter(prefix="/api/s2")


@dataclass
class _Wspolne:
    """To, co dzieli z serwerem sprintu 1: przeglądarka, blokada (jedna akcja naraz), folder wyników."""

    renderer: Callable[[], Renderer]
    blokada: threading.Lock
    wyniki: Path
    link: Callable[[Path], str]
    kanal: Callable[[], str | None]


_w: _Wspolne | None = None


def konfiguruj(app: FastAPI, *, renderer, blokada, wyniki: Path, link, kanal) -> None:
    """Podpina zakładki sprintu 2 pod aplikację strony pokazowej."""
    global _w
    _w = _Wspolne(renderer, blokada, wyniki, link, kanal)
    app.include_router(router)
    app.mount("/backend", _backend_w_procesie(wyniki / "sprint2" / "backend"))


# --- zadania w tle z postępem ---------------------------------------------------------------

@dataclass
class Zadanie:
    id: str
    akcja: str
    stan: str = "trwa"                            # trwa | gotowe | blad
    postep: list[str] = field(default_factory=list)
    czesciowe: list[dict[str, Any]] = field(default_factory=list)   # np. strony crawla na bieżąco
    wynik: dict[str, Any] | None = None
    blad: str | None = None
    start: float = field(default_factory=time.monotonic)
    koniec: float | None = None

    def loguj(self, tekst: str) -> None:
        self.postep.append(tekst)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "akcja": self.akcja, "stan": self.stan, "postep": self.postep[-12:],
                "czesciowe": self.czesciowe, "wynik": self.wynik, "blad": self.blad,
                "czas_s": round((self.koniec or time.monotonic()) - self.start, 1)}


_zadania: dict[str, Zadanie] = {}


def _wystartuj(akcja: str, funkcja: Callable[..., dict[str, Any]], *args, z_przegladarka: bool = True) -> dict:
    assert _w is not None
    if not _w.blokada.acquire(timeout=1):
        raise HTTPException(409, "Trwa inna akcja – poczekaj, aż się skończy.")
    zad = Zadanie(id=uuid.uuid4().hex[:10], akcja=akcja)
    _zadania[zad.id] = zad

    def praca() -> None:
        try:
            if z_przegladarka:
                zad.loguj("Uruchamiam przeglądarkę…")
                renderer = _w.renderer()
                try:
                    zad.wynik = funkcja(zad, renderer, *args)
                finally:
                    renderer.close()
            else:
                zad.wynik = funkcja(zad, *args)
            if _w.kanal():
                zad.wynik.setdefault("uwagi", []).append(f"Użyto przeglądarki z systemu: {_w.kanal()}")
            zad.stan = "gotowe"
        except RobotsDisallowedError as exc:
            zad.blad, zad.stan = f"Pominięto zgodnie z robots.txt: {exc}", "blad"
        except RenderError as exc:
            zad.blad, zad.stan = f"Nie udało się otworzyć strony: {exc}", "blad"
        except HTTPException as exc:
            zad.blad, zad.stan = str(exc.detail), "blad"
        except Exception as exc:  # noqa: BLE001 – pokaz ma pokazać błąd, a nie się wysypać
            traceback.print_exc()
            zad.blad, zad.stan = f"{type(exc).__name__}: {exc}", "blad"
        finally:
            zad.koniec = time.monotonic()
            _w.blokada.release()

    threading.Thread(target=praca, daemon=True, name=f"demo-{akcja}").start()
    return {"id": zad.id}


@router.get("/zadania/{zadanie_id}")
def stan_zadania(zadanie_id: str) -> dict[str, Any]:
    zad = _zadania.get(zadanie_id)
    if zad is None:
        raise HTTPException(404, "Nie ma takiego zadania (serwer był restartowany?)")
    return zad.to_dict()


def _folder(nazwa: str) -> Path:
    assert _w is not None
    folder = _w.wyniki / "sprint2" / nazwa / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _zrzut(folder: Path) -> str | None:
    for nazwa in SCREENSHOT_FILES.values():
        if (folder / nazwa).exists():
            return _w.link(folder / nazwa)
    return None


# --- osoba 1: crawling witryny ----------------------------------------------------------------

class ZlecenieCrawla(BaseModel):
    url: str
    glebokosc: int = Field(1, ge=0, le=3)
    max_stron: int = Field(8, ge=1, le=30)
    max_czas_s: int = Field(120, ge=10, le=600)


def _crawl(zad: Zadanie, renderer: Renderer, z: ZlecenieCrawla) -> dict[str, Any]:
    from audytor.crawler.crawl import CrawlOptions, SiteCrawler

    out = _folder("crawl")
    opcje = CrawlOptions(max_depth=z.glebokosc, max_pages=z.max_stron, delay_s=1.0, time_budget_s=z.max_czas_s)

    def po_stronie(strona) -> None:
        wiersz = strona.to_dict() if hasattr(strona, "to_dict") else dict(strona.__dict__)
        if strona.snapshot:
            wiersz["zrzut"] = _zrzut(out / strona.snapshot)
        zad.czesciowe.append(wiersz)
        zad.loguj(f"[{len(zad.czesciowe)}] {strona.status}: {strona.url}")

    zad.loguj(f"Crawluję {z.url} (głębokość {z.glebokosc}, do {z.max_stron} stron)…")
    wynik = SiteCrawler(renderer, opcje).crawl(z.url, out_dir=out, on_result=po_stronie)
    dane = wynik.to_dict()
    dane["podsumowanie"] = wynik.summary()
    dane["strony_z_zrzutami"] = zad.czesciowe
    dane["folder"] = out.relative_to(REPO).as_posix()
    if (out / "crawl.json").exists():
        dane["crawl_json"] = _w.link(out / "crawl.json")
    return dane


@router.post("/crawl")
def api_crawl(z: ZlecenieCrawla) -> dict:
    return _wystartuj("crawl", _crawl, z)


# --- osoba 2: skan listy podstron (axe) + rozpoznanie PDF ----------------------------------

class ZlecenieListy(BaseModel):
    url: str
    podstrony: list[str] = []
    max_podstron: int = Field(5, ge=1, le=20)


def _skan_listy(zad: Zadanie, renderer: Renderer, z: ZlecenieListy) -> dict[str, Any]:
    from audytor.crawler.tempo import RateLimiter, crawl_delay_from_renderer
    from audytor.skan import lista_podstron, skanuj_strone

    lista = lista_podstron(z.url, {"podstrony": z.podstrony, "max_podstron": z.max_podstron})
    out = _folder("lista")
    limiter = RateLimiter(1.0, crawl_delay_from_renderer(renderer))   # wspólny z crawlerem (sprint 3)
    zad.loguj(f"Do sprawdzenia: {len(lista.adresy)} podstron, pominięto: {len(lista.pominiete)}")
    strony = []
    for i, url in enumerate(lista.adresy, 1):
        limiter.wait(url)
        zad.loguj(f"[{i}/{len(lista.adresy)}] axe-core: {url}")
        try:
            wynik, folder = skanuj_strone(renderer, url, out)
            dane = wynik.to_dict()
            dane["zrzut"] = _zrzut(folder)
            if (folder / "wynik.json").exists():
                dane["wynik_json"] = _w.link(folder / "wynik.json")
        except Exception as exc:  # noqa: BLE001 – jak w workerze: zła podstrona nie przerywa skanu
            dane = {"url": url, "requested_url": url, "blad": str(exc) or type(exc).__name__, "problemy": []}
        finally:
            limiter.visited(url)
        strony.append(dane)
        zad.czesciowe.append({"url": dane["url"], "blad": dane.get("blad"),
                              "liczba": len(dane.get("problemy", []))})
    return {"adresy": lista.adresy, "pominiete": lista.pominiete, "strony": strony,
            "folder": out.relative_to(REPO).as_posix()}


@router.post("/lista")
def api_lista(z: ZlecenieListy) -> dict:
    return _wystartuj("lista", _skan_listy, z)


class ZleceniePdf(BaseModel):
    url: str


def _pdf(zad: Zadanie, z: ZleceniePdf) -> dict[str, Any]:
    try:
        import pikepdf  # noqa: F401
    except ImportError as exc:
        raise HTTPException(400, "Brak biblioteki pikepdf – zainstaluj: .venv\\Scripts\\pip install pikepdf") from exc
    import importlib.util

    spec = importlib.util.spec_from_file_location("rozpoznanie_pdf", REPO / "scripts" / "rozpoznanie_pdf.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)

    zad.loguj(f"Pobieram {z.url}…")
    zapytanie = urllib.request.Request(z.url, headers={"User-Agent": "PolskiAudytorWCAG-demo/0.1"})
    limit_mb = MAX_PDF_B // (1024 * 1024)
    pobrano = 0
    with urllib.request.urlopen(zapytanie, timeout=20) as odp, tempfile.NamedTemporaryFile(
            suffix=".pdf", delete=False) as plik:
        sciezka = Path(plik.name)
        rozmiar = int(odp.headers.get("Content-Length") or 0)
        try:
            if rozmiar > MAX_PDF_B:
                raise HTTPException(400, f"Plik ma {rozmiar / 1048576:.0f} MB – w pokazie sprawdzamy pliki "
                                         f"do {limit_mb} MB.")
            start, nastepny_log = time.monotonic(), 2 * 1048576
            while kawalek := odp.read(256 * 1024):
                plik.write(kawalek)
                pobrano += len(kawalek)
                if pobrano > MAX_PDF_B:
                    raise HTTPException(400, f"Plik większy niż {limit_mb} MB – w pokazie pomijamy takie pliki "
                                             "(wybierz mniejszy PDF).")
                if time.monotonic() - start > MAX_PDF_S:
                    raise HTTPException(400, f"Serwer wysyła plik za wolno (po {MAX_PDF_S} s pobrano "
                                             f"{pobrano / 1048576:.1f} MB) – wybierz inny PDF.")
                if pobrano >= nastepny_log:
                    zad.loguj(f"Pobrano {pobrano / 1048576:.0f} MB…")
                    nastepny_log += 2 * 1048576
        except BaseException:
            plik.close()
            sciezka.unlink(missing_ok=True)
            raise
    try:
        zad.loguj("Sprawdzam strukturę PDF (pikepdf)…")
        wynik = modul.sprawdz(sciezka)
    finally:
        sciezka.unlink(missing_ok=True)
    szczegoly = wynik.pop("_szczegoly", {})
    return {"url": z.url, "rozmiar_kb": round(pobrano / 1024), "sprawdzenia": wynik,
            "reguly": {k: list(v) for k, v in modul.REGULY.items()}, "szczegoly": szczegoly}


@router.post("/pdf")
def api_pdf(z: ZleceniePdf) -> dict:
    if not z.url.lower().startswith(("http://", "https://")):
        raise HTTPException(400, "Podaj adres pliku PDF zaczynający się od http:// lub https://")
    return _wystartuj("pdf", _pdf, z, z_przegladarka=False)


# --- osoba 3: ocena altów modułem AI (tryb „same reguły”) --------------------------------

class ZlecenieUrl(BaseModel):
    url: str
    max_krokow: int = Field(30, ge=5, le=80)


def _alty(zad: Zadanie, renderer: Renderer, z: ZlecenieUrl) -> dict[str, Any]:
    from audytor.ai import alt_na_problem, obrazy_z_migawki, ocen_alt

    zad.loguj("Robię migawkę strony…")
    folder = save_snapshot(renderer.render(z.url), _folder("alt"))
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    url = meta.get("final_url") or z.url
    obrazy = obrazy_z_migawki(folder)
    zad.loguj(f"Oceniam {len(obrazy)} obrazów regułami…")
    wiersze, widziane = [], set()
    for obraz in obrazy:
        klucz = (obraz.alt, obraz.src, obraz.tekst_linku or "")
        if klucz in widziane:
            continue
        widziane.add(klucz)
        if obraz.ukryty:
            wynik_alt = None
        else:
            wynik_alt = ocen_alt(obraz.alt, obraz.kontekst, obraz.src, obraz.w_linku,
                                 tekst_linku=obraz.tekst_linku, klient=None)
        problem = alt_na_problem(wynik_alt, url, obraz) if wynik_alt else None
        wiersze.append({
            "src": urljoin(url, obraz.src) if obraz.src else "",
            "alt": obraz.alt, "w_linku": obraz.w_linku, "tekst_linku": obraz.tekst_linku,
            "kontekst": obraz.kontekst[:160], "ukryty": obraz.ukryty, "selektor": obraz.selektor,
            "ocena": wynik_alt.to_dict() if wynik_alt else None,
            "problem": problem.to_dict() if problem else None,
        })
    return {"url": url, "obrazy": wiersze, "zrzut": _zrzut(folder), "wyniki_modelu": _wyniki_modelu_alt()}


def _wyniki_modelu_alt() -> dict[str, Any] | None:
    """Wyniki modelu z Colaba (sprint 2) – zapisane w docs/wyniki/alt_wyniki_sprint2.csv."""
    if not PLIK_ALT_S2.exists():
        return None
    with PLIK_ALT_S2.open(encoding="utf-8-sig") as plik:
        wiersze = list(csv.DictReader(plik, delimiter=";"))
    model = [w for w in wiersze if w.get("zrodlo") == "ai"]
    return {"plik": PLIK_ALT_S2.relative_to(REPO).as_posix(), "wiersze": wiersze,
            "modele": sorted({w["model"] for w in model if w.get("model")}),
            "przykladow": len(wiersze), "trafionych": sum(w.get("trafiony") == "True" for w in wiersze),
            "model_ocenil": len(model), "model_trafil": sum(w.get("trafiony") == "True" for w in model)}


@router.post("/alt")
def api_alt(z: ZlecenieUrl) -> dict:
    return _wystartuj("alt", _alty, z)


# --- osoba 4: test fokusu w trybie skanu + porównanie modeli wizyjnych -------------------

def _fokus(zad: Zadanie, renderer: Renderer, z: ZlecenieUrl) -> dict[str, Any]:
    from audytor.fokus import mapa_fokusu, przejdz_tabem

    out = _folder("fokus")
    zad.loguj(f"Przechodzę stronę Tabem (limit {z.max_krokow} kroków, zrzuty tylko problemów)…")
    with renderer.open(z.url) as opened:
        wynik = przejdz_tabem(opened.page, url=opened.final_url, max_krokow=z.max_krokow,
                              folder_zrzutow=out / "fokus", tylko_problemy=True)
        mapa = out / "mapa-fokusu.jpg"
        mapa_fokusu(opened.page, wynik).save(mapa, quality=80)
    dane = wynik.to_dict()
    for krok in dane["kroki"]:
        if krok.get("plik_porownania"):
            krok["porownanie"] = _w.link(out / "fokus" / krok["plik_porownania"])
    return {"wynik": dane, "mapa": _w.link(mapa)}


@router.post("/fokus")
def api_fokus(z: ZlecenieUrl) -> dict:
    return _wystartuj("fokus", _fokus, z)


def _liczba(tekst: str | None) -> float | None:
    try:
        return float(str(tekst).replace(",", "."))
    except (TypeError, ValueError):
        return None


@router.get("/modele-wizyjne")
def api_modele_wizyjne() -> dict[str, Any]:
    """Porównanie modeli wizyjnych (osoba 4) – zapisane wyniki z docs/wyniki/wizja_*.csv."""
    modele = []
    for nazwa, plik in PLIKI_WIZJI.items():
        if not plik.exists():
            continue
        with plik.open(encoding="utf-8-sig") as f:
            wiersze = list(csv.DictReader(f))
        zadania = {}
        for w in wiersze:
            zadania.setdefault(w.get("zadanie") or "?", []).append(w)

        def srednia(lista, pole):
            wartosci = [v for v in (_liczba(x.get(pole)) for x in lista) if v is not None]
            return round(sum(wartosci) / len(wartosci), 2) if wartosci else None

        modele.append({
            "model": nazwa, "plik": plik.relative_to(REPO).as_posix(), "prob": len(wiersze),
            "sredni_czas_s": srednia(wiersze, "czas_s"),
            "poprawny_json": srednia(wiersze, "poprawny_json"),
            "ocena_reczna": srednia(wiersze, "ocena_reczna"),
            "wg_zadania": {k: {"prob": len(v), "sredni_czas_s": srednia(v, "czas_s"),
                               "ocena_reczna": srednia(v, "ocena_reczna")} for k, v in zadania.items()},
            "przyklady": [{"zrzut": w.get("zrzut"), "zadanie": w.get("zadanie"), "czas_s": w.get("czas_s"),
                           "odpowiedz": (w.get("odpowiedz") or "")[:400], "uwagi": w.get("uwagi")}
                          for w in wiersze[:6]],
        })
    return {"modele": modele}


# --- osoba 5: wyszukanie + walidator deklaracji ---------------------------------------------

def _deklaracja(zad: Zadanie, renderer: Renderer, z: ZlecenieUrl) -> dict[str, Any]:
    from audytor.deklaracja import RendererFetcher, sprawdz_deklaracje

    zad.loguj("Wczytuję stronę główną…")
    with renderer.open(z.url) as opened:
        url, html = opened.final_url, opened.page.content()
    zad.loguj("Szukam deklaracji i waliduję ją (sekcje B i C checklisty)…")
    return {"wynik": sprawdz_deklaracje(url, html=html, browser=RendererFetcher(renderer))}


@router.post("/deklaracja")
def api_deklaracja(z: ZlecenieUrl) -> dict:
    return _wystartuj("deklaracja", _deklaracja, z)


def _oczekiwane() -> dict[str, Any]:
    return json.loads((DANE_TESTOWE / "deklaracje-oczekiwane.json").read_text(encoding="utf-8"))


@router.get("/deklaracje-przyklady")
def api_przyklady() -> list[dict[str, Any]]:
    return [{"nr": i, "nazwa": s["nazwa"], "typ": s.get("typ"), "ocena": s["walidacja"]["ocena"]}
            for i, s in enumerate(_oczekiwane()["strony"]) if s.get("walidacja") and s.get("strona_deklaracji")]


@router.get("/deklaracje-przyklady/{nr}")
def api_przyklad(nr: int) -> dict[str, Any]:
    """Walidacja zapisanej deklaracji (bez sieci) i porównanie z oczekiwanym wynikiem – jak w testach."""
    from audytor.deklaracja import waliduj_deklaracje

    dane = _oczekiwane()
    strony = dane["strony"]
    if not 0 <= nr < len(strony) or not strony[nr].get("walidacja"):
        raise HTTPException(404, "Nie ma takiego przykładu")
    s = strony[nr]
    sciezka = DANE_TESTOWE / s["strona_deklaracji"]
    if sciezka.is_dir():
        meta = json.loads((sciezka / "meta.json").read_text(encoding="utf-8"))
        html, url = (sciezka / meta["files"]["dom"]).read_text(encoding="utf-8"), meta["final_url"]
    else:
        html, url = sciezka.read_text(encoding="utf-8"), None
    # Sprint 3 (walidator v2): adres deklaracji i witryny z pliku oczekiwanych wyników – jak w testach (A3, A6).
    wynik = waliduj_deklaracje(html, s.get("adres_deklaracji") or url, dzis=date.fromisoformat(dane["data_walidacji"]),
                               adres_witryny=s.get("adres_witryny"))
    return {"przyklad": s, "plik": f"tests/data/{s['strona_deklaracji']}", "data_walidacji": dane["data_walidacji"],
            "wynik": wynik.to_dict(), "zgodny": wynik.ocena == s["walidacja"]["ocena"]}


# --- osoba 6: prawdziwe API + worker w tym procesie (SQLite, wątek zamiast Celery) --------

# Baza i ustawienia wbudowanego API – czyta je też strona sprintu 3 (sprint3.py: odkrywanie, crawl.json).
BACKEND: dict[str, Any] = {}


def _backend_w_procesie(folder: Path) -> FastAPI:
    from audytor.api.app import create_app
    from audytor.db import otworz_baze
    from audytor.ustawienia import Ustawienia
    from audytor.worker.zadania import wykonaj_skan

    if folder.exists():               # każde uruchomienie strony = czysta baza pokazu
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    ustawienia = Ustawienia(db_url=f"sqlite:///{(folder / 'audytor.db').as_posix()}", wyniki_dir=folder / "wyniki")
    sesje = otworz_baze(ustawienia.db_url)
    BACKEND.update(sesje=sesje, ustawienia=ustawienia)

    def renderer_workera(_ustawienia: Ustawienia) -> Renderer:
        return _w.renderer()          # już uruchomiony; `with` go tylko zamknie na końcu

    def kolejka(skan_id: int) -> None:
        def praca() -> None:
            _w.blokada.acquire()      # czeka, aż skończy się inna akcja pokazu
            try:
                with sesje() as sesja:
                    from audytor.db import Skan

                    skan = sesja.get(Skan, skan_id)
                    witryna = skan is not None and (skan.parametry or {}).get("tryb") == "witryna"
                if witryna:
                    _skan_witryny(sesje, skan_id, ustawienia, renderer_workera)
                else:
                    wykonaj_skan(sesje, skan_id, ustawienia, renderer=renderer_workera)
            except Exception:  # noqa: BLE001 – worker sam zapisuje status „blad”
                traceback.print_exc()
            finally:
                _w.blokada.release()

        threading.Thread(target=praca, daemon=True, name=f"worker-skan-{skan_id}").start()

    return create_app(ustawienia, sesje=sesje, kolejka=kolejka, sprawdz_kolejke=lambda: True)


def _skan_witryny(sesje, skan_id: int, ustawienia, renderer_workera) -> None:
    """Tryb „witryna” (sprint 3) tak jak łańcuch zadań Celery z worker/kolejka.py, tylko po kolei w wątku:
    odkrywanie podstron (osoba 1) -> paczki podstron -> zakończenie skanu (deklaracja, podsumowanie witryny)."""
    from audytor.crawler.render import discovery_options
    from audytor.worker.kolejka import skanuj_paczke, wykonaj_odkrywanie, zakoncz_skan
    from audytor.worker.odkrywanie import odkryj_podstrony

    def renderer_odkrywania(u) -> Renderer:
        r = _w.renderer()             # ta sama przeglądarka co reszta pokazu, ustawienia szybkiego odkrywania
        r.options = discovery_options(timeout_ms=r.options.timeout_ms, channel=r.options.channel,
                                      respect_robots=r.options.respect_robots)
        return r

    if not wykonaj_odkrywanie(sesje, skan_id, ustawienia,
                              odkryj=lambda s, i, u: odkryj_podstrony(s, i, u, renderer=renderer_odkrywania)):
        return
    while skanuj_paczke(sesje, skan_id, ustawienia, renderer=renderer_workera):
        pass
    zakoncz_skan(sesje, skan_id, ustawienia, renderer=renderer_workera)
