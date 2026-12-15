"""Raport PDF (sprint 3): HTML z danych /wyniki, PDF/UA-1, endpoint API – bez sieci."""

import io
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from audytor.api import create_app
from audytor.db import Skan, StatusSkanu, zapisz_podstrone, zapisz_wynik_deklaracji
from audytor.raport import raport_html

URL = "https://gmina-testowa.pl/"


def _wyniki(wynik_strony, **skan):
    problem = wynik_strony.problemy[0].to_dict()
    return {
        "skan": {"id": 3, "url_startowy": URL, "tryb": "witryna", "status": "zakonczony",
                 "rozpoczeto": "2026-12-15T10:00:00+00:00", "zakonczono": "2026-12-15T10:04:00+00:00",
                 "uwagi": [], "dokumenty": [URL + "pliki/plan.pdf"], **skan},
        "podstrony": [wynik_strony.to_dict(),
                      {"url": URL + "500", "blad": "Strona zwróciła błąd HTTP 500 – wyniki pominięte", "problemy": []}],
        "deklaracja": None,
        "podsumowanie": {"liczba_podstron": 1, "problemy": {"razem": 6, "z_szablonu": 0, "unikalne": 6},
                         "szablon": [], "podstrony": []},
        "_problem": problem,
    }


def test_html_report_shows_pages_problems_errors_and_documents(wynik_strony):
    html = raport_html(_wyniki(wynik_strony))
    assert '<html lang="pl">' in html and "<title>Raport dostępności – " + URL in html
    assert "Elementy muszą mieć wystarczający kontrast kolorów." in html
    assert "HTTP 500" in html and URL + "pliki/plan.pdf" in html
    assert "Deklaracji dostępności nie sprawdzano" in html


def test_html_report_escapes_data_from_scanned_site(wynik_strony):
    wynik_strony.problemy[0].opis = '<script>alert("x")</script>'
    wynik_strony.problemy[0].selektor = '<img src=x onerror=alert(1)>'
    html = raport_html(_wyniki(wynik_strony))
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<img src=x" not in html


def test_pdf_is_tagged_pdf_ua_in_polish(wynik_strony):
    pytest.importorskip("weasyprint")
    pypdf = pytest.importorskip("pypdf")
    from audytor.raport import raport_pdf

    pdf = raport_pdf(_wyniki(wynik_strony))
    czytnik = pypdf.PdfReader(io.BytesIO(pdf))
    katalog = czytnik.trailer["/Root"]
    assert katalog["/Lang"] == "pl" and "/StructTreeRoot" in katalog and katalog["/MarkInfo"]["/Marked"]
    assert czytnik.metadata.title == f"Raport dostępności – {URL}"
    assert "Raport dostępności cyfrowej" in czytnik.pages[0].extract_text()


def test_pdf_does_not_fetch_external_resources(wynik_strony, monkeypatch):
    pytest.importorskip("weasyprint")
    from audytor import raport

    pobrane = []
    monkeypatch.setattr(raport, "_bez_sieci", lambda url, *a, **k: pobrane.append(url) or (_ for _ in ()).throw(
        ValueError("bez sieci")))
    dane = _wyniki(wynik_strony)
    html = raport.raport_html(dane).replace("</body>", '<img src="https://evil.example/x.png" alt=""></body>')
    monkeypatch.setattr(raport, "raport_html", lambda *_a, **_k: html)
    raport.raport_pdf(dane)
    assert pobrane == ["https://evil.example/x.png"]


@pytest.fixture
def klient(ustawienia, sesje):
    app = create_app(ustawienia, sesje=sesje, kolejka=lambda _id: None, sprawdz_kolejke=lambda: True)
    with TestClient(app) as klient:
        yield klient


def _skan(sesje, wynik_strony, status) -> int:
    with sesje() as s:
        skan = Skan(url_startowy=URL, status=status, utworzono=datetime.now(timezone.utc), parametry={})
        s.add(skan)
        zapisz_podstrone(s, skan, wynik_strony)
        zapisz_wynik_deklaracji(s, skan, {
            "site_url": URL, "found": True, "declaration_url": URL + "deklaracja", "method": "link",
            "confidence": 0.9, "verified": True, "a11y_ids": [], "missing_required_ids": [], "candidates": [],
            "warnings": [], "status": "zweryfikowana",
            "walidacja": {"ocena": "niezgodna", "sprawdzenia": [
                {"kod": "B1 a11y-wstep", "sekcja": "B", "wymog": "Wstęp", "wynik": "blad", "szczegoly": "brak"}]}})
        s.commit()
        return skan.id


def test_api_returns_pdf_for_finished_scan(klient, sesje, wynik_strony):
    pytest.importorskip("weasyprint")
    skan_id = _skan(sesje, wynik_strony, StatusSkanu.ZAKONCZONY)
    odp = klient.get(f"/skany/{skan_id}/raport.pdf")
    assert odp.status_code == 200 and odp.headers["content-type"] == "application/pdf"
    assert odp.content.startswith(b"%PDF") and f"raport-skan-{skan_id}.pdf" in odp.headers["content-disposition"]


def test_api_report_waits_for_scan_end(klient, sesje, wynik_strony):
    skan_id = _skan(sesje, wynik_strony, StatusSkanu.W_TRAKCIE)
    assert klient.get(f"/skany/{skan_id}/raport.pdf").status_code == 409
    assert klient.get("/skany/999/raport.pdf").status_code == 404
