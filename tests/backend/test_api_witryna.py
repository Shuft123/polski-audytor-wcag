"""API, tryb „witryna” (sprint 3): zlecenie z odkrywaniem podstron, etap skanu, dokumenty, uwagi."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from audytor.api import create_app
from audytor.db import Skan, StatusSkanu, dodaj_odkryte, zapisz_podstrone
from audytor.wyniki import WynikStrony

URL = "https://gmina-testowa.pl/"


@pytest.fixture
def wyslane():
    return []


@pytest.fixture
def klient(ustawienia, sesje, wyslane):
    app = create_app(ustawienia, sesje=sesje, kolejka=wyslane.append, sprawdz_kolejke=lambda: True)
    with TestClient(app) as klient:
        yield klient


def test_site_mode_saves_parameters_and_goes_to_queue(klient, wyslane):
    odp = klient.post("/skany", json={"url": URL, "tryb": "witryna", "glebokosc": 3, "max_podstron": 15})
    assert odp.status_code == 202
    dane = odp.json()
    assert dane["tryb"] == "witryna" and dane["etap"] == "oczekuje"
    assert dane["parametry"] == {"tryb": "witryna", "glebokosc": 3, "max_podstron": 15}
    assert wyslane == [dane["id"]]


def test_site_mode_default_depth(klient):
    dane = klient.post("/skany", json={"url": URL, "tryb": "witryna"}).json()
    assert dane["parametry"]["glebokosc"] == 2 and dane["parametry"]["max_podstron"] == 20


def test_list_mode_is_default_and_unchanged(klient):
    dane = klient.post("/skany", json={"url": URL, "podstrony": [URL + "kontakt"]}).json()
    assert dane["tryb"] == "lista" and "tryb" not in dane["parametry"] and "glebokosc" not in dane["parametry"]
    assert dane["planowane_podstrony"] == 2


@pytest.mark.parametrize("cialo", [
    {"url": URL, "tryb": "witryna", "podstrony": [URL + "kontakt"]},
    {"url": URL, "parametry": {"tryb": "witryna", "podstrony": [URL + "kontakt"]}},
    {"url": URL, "tryb": "witryna", "glebokosc": 6},
    {"url": URL, "tryb": "witryna", "max_podstron": 51},
    {"url": URL, "tryb": "cala-domena"},
    {"url": URL, "parametry": {"tryb": "cala-domena"}},
])
def test_invalid_site_mode_requests_are_rejected(klient, wyslane, cialo):
    assert klient.post("/skany", json=cialo).status_code == 422
    assert wyslane == []


def test_progress_stage_documents_and_notes(klient, sesje):
    skan_id = klient.post("/skany", json={"url": URL, "tryb": "witryna"}).json()["id"]
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        skan.status = StatusSkanu.W_TRAKCIE
        s.commit()
    assert klient.get(f"/skany/{skan_id}").json()["etap"] == "odkrywanie"

    with sesje() as s:
        skan = s.get(Skan, skan_id)
        dodaj_odkryte(s, skan, [URL, URL + "kontakt", URL + "bip"])
        skan.odkrywanie = {"site_url": "https://bip.gmina-testowa.pl/", "stop_reason": "limit_czasu",
                           "zablokowane_robots": 2}
        skan.dokumenty = [URL + "pliki/budzet.pdf"]
        zapisz_podstrone(s, skan, WynikStrony(url=URL, requested_url=URL, sprawdzono="2026-12-15T10:00:00+00:00",
                                              http_status=200))
        s.commit()

    dane = klient.get(f"/skany/{skan_id}").json()
    assert dane["etap"] == "skanowanie"
    assert (dane["liczba_podstron"], dane["planowane_podstrony"]) == (1, 3)
    assert dane["dokumenty"] == [URL + "pliki/budzet.pdf"]
    assert any("bip.gmina-testowa.pl" in u for u in dane["uwagi"])
    assert any("limicie czasu" in u for u in dane["uwagi"]) and any("robots.txt" in u for u in dane["uwagi"])


def test_results_use_summary_saved_at_finish(klient, sesje):
    with sesje() as s:
        skan = Skan(url_startowy=URL, status=StatusSkanu.ZAKONCZONY, utworzono=datetime.now(timezone.utc),
                    parametry={"tryb": "witryna"}, podsumowanie={"liczba_podstron": 7, "zapisane": True})
        s.add(skan)
        s.commit()
        skan_id = skan.id
    dane = klient.get(f"/skany/{skan_id}/wyniki").json()
    assert dane["podsumowanie"]["zapisane"] is True
    assert dane["skan"]["etap"] == "koniec"
