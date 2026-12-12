"""Podsumowanie witryny w API (/skany/{id}/wyniki → podsumowanie): problemy z szablonu zgrupowane (sprint 3)."""

from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from audytor.api import create_app
from audytor.db import Skan, StatusSkanu
from audytor.worker.kroki import Kroki
from audytor.worker.zadania import wykonaj_skan
from audytor.wyniki import Problem, WynikStrony

START = "https://gmina-testowa.pl/"


def _problem(url, regula, selektor, html, waga="powazna"):
    return Problem(url_podstrony=url, zrodlo="axe", regula=regula, kryteria_wcag=["1.1.1"], status="blad",
                   selektor=selektor, fragment_html=html, waga=waga, poziom_wcag="A")


def test_results_contain_site_summary_with_template_groups(monkeypatch, sesje, ustawienia):
    from audytor.worker import zadania

    def skanuj(renderer, url, out_dir, name=None):
        problemy = [
            _problem(url, "image-alt", "#naglowek > img", '<img src="herb.png">', waga="krytyczna"),   # szablon
            _problem(url, "link-name", f"#tresc a:nth-child({len(url)})", f'<a href="{url}x"></a>'),     # treść
        ]
        return WynikStrony(url=url, requested_url=url, sprawdzono="2026-12-09T12:00:00+00:00",
                           problemy=problemy, http_status=200), None

    monkeypatch.setattr(zadania, "skanuj_strone", skanuj)
    with sesje() as s:
        skan = Skan(url_startowy=START, status=StatusSkanu.OCZEKUJE, utworzono=datetime.now(timezone.utc),
                    parametry={"podstrony": [START + "kontakt", START + "aktualnosci"]})
        s.add(skan)
        s.commit()
        skan_id = skan.id
    wykonaj_skan(sesje, skan_id, ustawienia, renderer=lambda _u: nullcontext(None), kroki=Kroki(),
                 spij=lambda _s: None)

    app = create_app(ustawienia, sesje=sesje, kolejka=lambda _id: None, sprawdz_kolejke=lambda: True)
    with TestClient(app) as klient:
        podsumowanie = klient.get(f"/skany/{skan_id}/wyniki").json()["podsumowanie"]

    assert podsumowanie["liczba_podstron"] == 3
    assert podsumowanie["problemy"] == {"razem": 6, "z_szablonu": 3, "unikalne": 3, "po_zgrupowaniu": 4}
    [grupa] = podsumowanie["szablon"]
    assert (grupa["regula"], grupa["liczba_stron"], grupa["waga"]) == ("image-alt", 3, "krytyczna")
    assert Path(grupa["strony"][0]).name == "gmina-testowa.pl"


def test_summary_of_scan_without_pages_is_empty(sesje, ustawienia):
    with sesje() as s:
        skan = Skan(url_startowy=START, status=StatusSkanu.OCZEKUJE, utworzono=datetime.now(timezone.utc),
                    parametry={})
        s.add(skan)
        s.commit()
        skan_id = skan.id
    app = create_app(ustawienia, sesje=sesje, kolejka=lambda _id: None, sprawdz_kolejke=lambda: True)
    with TestClient(app) as klient:
        p = klient.get(f"/skany/{skan_id}/wyniki").json()["podsumowanie"]
    assert p["liczba_podstron"] == 0 and p["szablon"] == []
