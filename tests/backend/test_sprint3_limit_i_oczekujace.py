"""Sprint 3: wspólny limit tempa w workerze (pamiętany między zadaniami) i API z podstronami oczekującymi."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from audytor.api import create_app
from audytor.db import Skan, StatusSkanu, zapisz_odkrywanie, zapisz_podstrone
from audytor.worker.kroki import Kroki
from audytor.worker.zadania import wykonaj_skan
from audytor.wyniki import WynikStrony

URL = "https://gmina-testowa.pl/"


def _skan(sesje, **pola) -> int:
    with sesje() as s:
        skan = Skan(url_startowy=URL, status=StatusSkanu.OCZEKUJE, utworzono=datetime.now(timezone.utc),
                    parametry={}, **pola)
        s.add(skan)
        s.commit()
        return skan.id


def test_worker_saves_last_request_time(sesje, ustawienia, udawany_skan):
    skan_id = _skan(sesje)
    przed = datetime.now(timezone.utc)
    wykonaj_skan(sesje, skan_id, ustawienia, renderer=udawany_skan["renderer"], kroki=Kroki(), spij=lambda s: None)
    with sesje() as s:
        zapisane = s.get(Skan, skan_id).ostatnie_zapytanie
    zapisane = zapisane if zapisane.tzinfo else zapisane.replace(tzinfo=timezone.utc)
    assert przed - timedelta(seconds=1) <= zapisane <= datetime.now(timezone.utc) + timedelta(seconds=1)


def test_worker_keeps_pause_after_previous_task(sesje, ustawienia, udawany_skan):
    """Poprzednie zadanie tego skanu zapytało witrynę przed chwilą – pierwsza strona musi poczekać."""
    from dataclasses import replace

    skan_id = _skan(sesje, ostatnie_zapytanie=datetime.now(timezone.utc) - timedelta(seconds=0.5))
    pauzy: list[float] = []
    wykonaj_skan(sesje, skan_id, replace(ustawienia, opoznienie_s=3.0), renderer=udawany_skan["renderer"],
                 kroki=Kroki(), spij=pauzy.append)
    assert len(pauzy) == 1 and 2.0 < pauzy[0] <= 2.5


def test_no_pause_when_previous_request_long_ago(sesje, ustawienia, udawany_skan):
    skan_id = _skan(sesje, ostatnie_zapytanie=datetime.now(timezone.utc) - timedelta(hours=1))
    pauzy: list[float] = []
    wykonaj_skan(sesje, skan_id, ustawienia, renderer=udawany_skan["renderer"], kroki=Kroki(), spij=pauzy.append)
    assert pauzy == []


@pytest.fixture
def klient(ustawienia, sesje):
    app = create_app(ustawienia, sesje=sesje, kolejka=lambda skan_id: None, sprawdz_kolejke=lambda: True)
    with TestClient(app) as klient:
        yield klient


def test_api_with_discovered_pending_pages(klient, sesje):
    """Kolejka (osoba 6) zapisze odkryte podstrony jako „oczekuje” – API nie może się na nich wywrócić."""
    skan_id = _skan(sesje)
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        skan.status = StatusSkanu.W_TRAKCIE
        zapisz_odkrywanie(s, skan, {"pages": [
            {"url": URL, "depth": 0, "status": "ok", "http_status": 200},
            {"url": URL + "kontakt", "depth": 1, "status": "ok", "http_status": 200},
            {"url": URL + "mapa", "depth": 1, "status": "ok", "http_status": 200},
        ], "documents": [URL + "plan.pdf"], "stop_reason": "kolejka_pusta"})
        zapisz_podstrone(s, skan, WynikStrony(url=URL, requested_url=URL, sprawdzono="2026-12-09T12:00:00+00:00"))
        s.commit()

    skan = klient.get(f"/skany/{skan_id}").json()
    assert (skan["planowane_podstrony"], skan["liczba_podstron"]) == (3, 1)     # postęp: 1 z 3

    podstrony = klient.get(f"/skany/{skan_id}/podstrony").json()
    assert [(p["status"], p["sprawdzono"] is None) for p in podstrony] == [
        ("gotowa", False), ("oczekuje", True), ("oczekuje", True)]

    wyniki = klient.get(f"/skany/{skan_id}/wyniki").json()
    assert [p["url"] for p in wyniki["podstrony"]] == [URL]          # tylko sprawdzone
