"""Lokalne witryny gmin (tests/data/witryny) – deklaracja i odkrywanie podstron w trybie „witryna”, bez internetu.

Oczekiwane wyniki: tests/data/deklaracje-oczekiwane.json, klucz `witryny_gmin`. Wyszukiwanie i walidacja
deklaracji idą zwykłym HTTP (bez przeglądarki); odkrywanie podstron – crawlerem z Chromium (marker `browser`,
pomijany, gdy przeglądarki nie ma).
"""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from audytor.deklaracja import sprawdz_deklaracje

DATA = Path(__file__).resolve().parents[1] / "data"
OCZEKIWANE = json.loads((DATA / "deklaracje-oczekiwane.json").read_text(encoding="utf-8"))
DZIS = date.fromisoformat(OCZEKIWANE["data_walidacji"])
WITRYNY = OCZEKIWANE["witryny_gmin"]

_spec = importlib.util.spec_from_file_location("witryny_serwer", DATA / "witryny" / "serwer.py")
serwer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(serwer)


def _folder(witryna: dict) -> str:
    return Path(witryna["folder"]).name


def test_every_site_folder_has_expected_results():
    assert sorted(_folder(w) for w in WITRYNY) == sorted(serwer.WITRYNY)


def test_server_swaps_host_for_bip():
    assert serwer._drugi_host("127.0.0.1:8090") == "localhost:8090"
    assert serwer._drugi_host("localhost:8090") == "127.0.0.1:8090"
    assert serwer._drugi_host("host.docker.internal:8090") == "host.docker.internal:8090"


@pytest.mark.parametrize("witryna", WITRYNY, ids=lambda w: w["nazwa"])
def test_declaration_search_and_validation(witryna):
    oczekiwane = witryna["deklaracja"]
    with serwer.serwuj(_folder(witryna)) as baza:
        wynik = sprawdz_deklaracje(baza + "/", delay=0, dzis=DZIS)
    assert wynik["found"] is True
    assert wynik["status"] == oczekiwane["status"]
    assert wynik["method"] == oczekiwane["metoda"]
    assert wynik["declaration_url"].endswith(oczekiwane["sciezka"])
    inna_domena = not wynik["declaration_url"].startswith(baza)
    assert inna_domena is oczekiwane["inna_domena"]
    assert any("innej domenie" in w for w in wynik["warnings"]) is oczekiwane["inna_domena"]

    walidacja = wynik["walidacja"]
    assert walidacja["ocena"] == witryna["walidacja"]["ocena"]
    assert walidacja["struktura"] == witryna["walidacja"]["struktura"]
    bledy = sorted(s["kod"] for s in walidacja["sprawdzenia"] if s["wynik"] == "blad")
    ostrzezenia = sorted(s["kod"] for s in walidacja["sprawdzenia"] if s["wynik"] == "ostrzezenie")
    assert bledy == sorted(witryna["walidacja"]["bledy"])
    assert ostrzezenia == sorted(witryna["walidacja"]["ostrzezenia"])
    json.dumps(wynik)                    # gotowe do zapisu w bazie


@pytest.fixture(scope="module")
def renderer():
    pytest.importorskip("playwright")
    from audytor.crawler.render import Renderer, discovery_options

    try:
        r = Renderer(discovery_options())
        r.start()
    except Exception as exc:  # brak Chromium -> pomiń zamiast failować
        pytest.skip(f"Chromium niedostępny: {exc}")
    yield r
    r.close()


@pytest.mark.browser
@pytest.mark.parametrize("witryna", WITRYNY, ids=lambda w: w["nazwa"])
def test_site_discovery_matches_expected(witryna, renderer):
    """Szybkie odkrywanie podstron jak w trybie „witryna” (crawler osoby 1) daje oczekiwaną listę adresów."""
    from audytor.crawler.crawl import CrawlOptions, SiteCrawler

    oczekiwane = witryna["odkrywanie"]
    opcje = CrawlOptions(max_depth=3, max_pages=20, delay_s=0, save_snapshots=False, use_sitemap=True)
    with serwer.serwuj(_folder(witryna)) as baza:
        wynik = SiteCrawler(renderer, opcje).crawl(baza + "/")
        dane = wynik.to_dict()
        podstrony = [u.removeprefix(baza) for u in wynik.page_urls()]
        dokumenty = [u.removeprefix(baza) for u in dane["documents"]]
    assert sorted(podstrony) == sorted(oczekiwane["podstrony"])
    assert sorted(dokumenty) == sorted(oczekiwane["dokumenty"])
    podsumowanie = wynik.summary()
    assert podsumowanie["zablokowane_robots"] == oczekiwane["zablokowane_robots"]
    assert podsumowanie["z_sitemap"] == oczekiwane["z_sitemap"]
