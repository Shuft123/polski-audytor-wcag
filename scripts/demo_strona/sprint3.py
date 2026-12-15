"""Strona pokazowa – część sprintu 3: skan całej witryny i wkład każdej osoby.

Sprint 3 łączy moduły w jeden przebieg, więc widok też: jeden prawdziwy skan w trybie „witryna” przez wbudowane
API (sprint2.py: `create_app` + worker, SQLite zamiast PostgreSQL, wątek zamiast Celery) i zakładki, z których
każda pokazuje z tego samego wyniku część jednej osoby. Do tego zapisane wyniki modeli AI (docs/wyniki) i dane
testowe (tests/data), których nie da się pokazać bez serwera z modelem.

Lokalne witryny gmin osoby 5 (tests/data/witryny) są uruchamiane na żądanie – skan działa bez internetu.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import threading
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException

REPO = Path(__file__).resolve().parents[2]
DANE = REPO / "tests" / "data"
WYNIKI_AI = REPO / "docs" / "wyniki"

router = APIRouter(prefix="/api/s3")
_backend: dict[str, Any] = {}           # sesje i ustawienia wbudowanego API (sprint2.BACKEND)
_witryny: dict[str, str] = {}           # nazwa folderu -> adres lokalnej witryny gminy
_stos = ExitStack()
_blokada_witryn = threading.Lock()


def konfiguruj(app: FastAPI, *, backend: dict[str, Any], link) -> None:
    """`backend` – sprint2.BACKEND (sesje i ustawienia wbudowanego API), `link(ścieżka)` – adres pliku z demo-wyniki."""
    _backend.update(zrodlo=backend, link=link)
    app.include_router(router)


def _db():
    zrodlo = _backend.get("zrodlo") or {}
    if "sesje" not in zrodlo:
        raise HTTPException(503, "Wbudowane API nie wystartowało")
    return zrodlo["sesje"], zrodlo["ustawienia"]


# --- lokalne witryny gmin (osoba 5) – skan bez internetu ------------------------------------------

def _modul_serwera():
    spec = importlib.util.spec_from_file_location("witryny_testowe", DANE / "witryny" / "serwer.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


@router.get("/witryny-testowe")
def witryny_testowe() -> list[dict[str, Any]]:
    """Uruchamia (raz) lokalne witryny gmin i zwraca ich adresy z opisem z deklaracje-oczekiwane.json."""
    opisy = {w["folder"].split("/")[-1]: w for w in _oczekiwane().get("witryny_gmin", [])}
    with _blokada_witryn:
        if not _witryny:
            serwer = _modul_serwera()
            for nazwa in serwer.WITRYNY:
                _witryny[nazwa] = _stos.enter_context(serwer.serwuj(nazwa)) + "/"
    return [{"folder": n, "url": u, "nazwa": opisy.get(n, {}).get("nazwa", n), "opis": opisy.get(n, {}).get("opis", ""),
             "oczekiwane": opisy.get(n, {}).get("odkrywanie")} for n, u in _witryny.items()]


def _oczekiwane() -> dict[str, Any]:
    return json.loads((DANE / "deklaracje-oczekiwane.json").read_text(encoding="utf-8"))


# --- osoba 1: odkrywanie podstron skanu --------------------------------------------------------------

@router.get("/odkrywanie/{skan_id}")
def odkrywanie(skan_id: int) -> dict[str, Any]:
    """Co zrobiło odkrywanie: podsumowanie z bazy (`skan.odkrywanie`) i pełny crawl.json z folderu skanu."""
    from audytor.db import Skan

    sesje, ustawienia = _db()
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        if skan is None:
            raise HTTPException(404, "Nie ma takiego skanu")
        dane = {
            "odkrywanie": skan.odkrywanie,
            "dokumenty": list(skan.dokumenty or []),
            "podstrony": [{"url": p.url, "glebokosc": p.glebokosc, "znaleziono_na": p.znaleziono_na,
                           "status": getattr(p.status, "value", p.status), "http_status": p.http_status,
                           "blad": p.blad} for p in skan.podstrony],
        }
    plik = ustawienia.wyniki_dir / f"skan-{skan_id}" / "crawl.json"
    if plik.exists():
        crawl = json.loads(plik.read_text(encoding="utf-8"))
        dane["crawl"] = {
            "wczytane": [{"url": p["url"], "status": p["status"], "http_status": p.get("http_status"),
                          "render_ms": p.get("render_ms"), "new_links": p.get("new_links")} for p in crawl["pages"]],
            "nie_odwiedzone": len(crawl.get("not_visited", [])),
            "zablokowane_robots": crawl.get("blocked_by_robots", []),
            "sitemap": crawl.get("sitemap"),
            "plik": _backend["link"](plik),
        }
    return dane


# --- zapisane wyniki modeli AI (osoby 3 i 4) i dane testowe (osoba 5) ------------------------------

def _csv(plik: Path, sep: str = ",") -> list[dict[str, str]]:
    if not plik.exists():
        return []
    with plik.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=sep))


@router.get("/zapisane")
def zapisane() -> dict[str, Any]:
    linki = _csv(WYNIKI_AI / "linki_wyniki_v1.csv", ";")
    alt_obraz = _csv(WYNIKI_AI / "alt_obraz_sprint3.csv")

    def metoda(kolumna: str, nazwa: str) -> dict[str, Any]:
        # niepasujący alt zakwestionowany = werdykt inny niż "ok"; fałszywy alarm = zakwestionowany alt pasujący
        zle = [w for w in alt_obraz if w["pasuje"] == "False"]
        dobre = [w for w in alt_obraz if w["pasuje"] == "True"]
        return {"metoda": nazwa, "zakwestionowane": sum(w[kolumna] != "ok" for w in zle), "niepasujace": len(zle),
                "falszywe": sum(w[kolumna] != "ok" for w in dobre), "pasujace": len(dobre)}

    formularze = json.loads((DANE / "formularze" / "oczekiwane.json").read_text(encoding="utf-8"))
    return {
        "linki": {
            "plik": "docs/wyniki/linki_wyniki_v1.csv",
            "przykladow": len(linki),
            "trafionych": sum(w["trafiony"] == "True" for w in linki),
            "regula": sum(w["zrodlo"] == "regula" for w in linki),
            "model": sorted({w["model"] for w in linki if w["model"]}),
            "wiersze": linki,
        },
        "alt_obraz": {
            "plik": "docs/wyniki/alt_obraz_sprint3.csv",
            "obrazow": len(alt_obraz) // 2,          # każdy obraz z altem pasującym i niepasującym
            "metody": [
                metoda("bez_opisu", "Bielik bez opisu obrazu"),
                metoda("z_opisem", "Bielik z opisem obrazu (Gemma)"),
                metoda("wprost", "Gemma pytana wprost"),
                metoda("skan", "W skanie: wprost, potem Bielik z opisem"),
            ],
            "wiersze": alt_obraz,
        },
        "formularze": {"opis": formularze["opis"], "kryteria": formularze["kryteria"],
                       "lista": formularze["formularze"], "folder": "tests/data/formularze"},
    }


@router.get("/formularz/{plik}")
def formularz(plik: str):
    from fastapi.responses import FileResponse

    sciezka = (DANE / "formularze" / plik).resolve()
    if sciezka.parent != (DANE / "formularze").resolve() or sciezka.suffix != ".html" or not sciezka.exists():
        raise HTTPException(404, "Nie ma takiego formularza")
    return FileResponse(sciezka, media_type="text/html; charset=utf-8")
