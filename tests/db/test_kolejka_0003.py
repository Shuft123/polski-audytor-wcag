"""Migracja 0003 (sprint 3): status podstrony, odkryte adresy, dokumenty – funkcje dla kolejki (docs/kolejka.md)."""

from datetime import datetime, timezone

import pytest

from audytor.db import (
    Skan,
    StatusPodstrony,
    StatusSkanu,
    otworz_baze,
    oznacz_w_trakcie,
    podstrony_do_sprawdzenia,
    zapisz_odkrywanie,
    zapisz_podstrone,
)
from audytor.wyniki import WynikStrony

START = "https://gmina-testowa.pl/"

# Kształt jak CrawlResult.to_dict() z audytor.crawler.crawl (osoba 1), skrócony.
CRAWL = {
    "schema_version": "1.0",
    "start_url": START,
    "site_url": START,
    "stop_reason": "limit_stron",
    "summary": {"ok": 3, "blad": 1, "pominieta": 1, "nie_odwiedzone": 7},
    "pages": [
        {"url": START, "final_url": START, "depth": 0, "found_on": None, "status": "ok", "http_status": 200},
        {"url": START + "kontakt", "final_url": START + "kontakt", "depth": 1, "found_on": START,
         "status": "ok", "http_status": 200},
        {"url": START + "stary", "final_url": START + "aktualnosci", "depth": 1, "found_on": START,
         "status": "ok", "http_status": 200},
        {"url": START + "brak", "final_url": START + "brak", "depth": 1, "found_on": START,
         "status": "ok", "http_status": 404},                                   # błąd HTTP – nie skanujemy
        {"url": START + "wolna", "depth": 1, "found_on": START, "status": "blad"},
        {"url": START + "prywatne", "depth": 1, "found_on": START, "status": "pominieta"},
    ],
    "documents": [START + "plan.pdf", START + "deklaracja.docx"],
    "not_visited": [{"url": START + "dalej", "depth": 2, "reason": "limit stron"}],
}


def _wynik(url: str, requested: str | None = None, blad: str | None = None) -> WynikStrony:
    return WynikStrony(url=url, requested_url=requested or url, sprawdzono="2026-12-09T12:00:00+00:00", blad=blad)


@pytest.fixture
def sesja():
    sesje = otworz_baze("sqlite://")
    with sesje() as s:
        s.add(Skan(url_startowy=START, status=StatusSkanu.W_TRAKCIE, utworzono=datetime.now(timezone.utc),
                   parametry={}))
        s.commit()
        yield s


def _skan(sesja) -> Skan:
    return sesja.get(Skan, 1)


def test_discovery_saves_pending_pages_documents_and_summary(sesja):
    skan = _skan(sesja)
    assert zapisz_odkrywanie(sesja, skan, CRAWL) == 3
    sesja.commit()

    assert [(p.url, p.status, p.glebokosc) for p in skan.podstrony] == [
        (START, StatusPodstrony.OCZEKUJE, 0),
        (START + "kontakt", StatusPodstrony.OCZEKUJE, 1),
        (START + "aktualnosci", StatusPodstrony.OCZEKUJE, 1),      # adres końcowy, nie link
    ]
    assert all(p.sprawdzono is None for p in skan.podstrony)
    assert skan.podstrony[1].znaleziono_na == START
    assert skan.dokumenty == [START + "plan.pdf", START + "deklaracja.docx"]
    assert skan.odkrywanie["stop_reason"] == "limit_stron"
    assert "pages" not in skan.odkrywanie and "documents" not in skan.odkrywanie
    assert skan.odkrywanie["not_visited"][0]["url"] == START + "dalej"


def test_discovery_twice_does_not_duplicate(sesja):
    skan = _skan(sesja)
    zapisz_odkrywanie(sesja, skan, CRAWL)
    assert zapisz_odkrywanie(sesja, skan, CRAWL) == 0
    assert len(skan.podstrony) == 3
    assert len(skan.dokumenty) == 2


def test_batches_take_pending_and_interrupted_in_order(sesja):
    skan = _skan(sesja)
    zapisz_odkrywanie(sesja, skan, CRAWL)
    paczka = podstrony_do_sprawdzenia(sesja, skan.id, limit=2)
    assert [p.url for p in paczka] == [START, START + "kontakt"]
    oznacz_w_trakcie(sesja, paczka)
    sesja.commit()
    # w_trakcie też wraca – po padnięciu workera ponowienie paczki je dokończy
    assert len(podstrony_do_sprawdzenia(sesja, skan.id)) == 3

    zapisz_podstrone(sesja, skan, _wynik(START))
    sesja.commit()
    assert [p.url for p in podstrony_do_sprawdzenia(sesja, skan.id)] == [START + "kontakt", START + "aktualnosci"]


def test_checking_fills_pending_row_instead_of_adding_new(sesja):
    skan = _skan(sesja)
    zapisz_odkrywanie(sesja, skan, CRAWL)
    pierwotne_id = skan.podstrony[1].id

    p = zapisz_podstrone(sesja, skan, _wynik(START + "kontakt"))
    sesja.commit()
    assert p.id == pierwotne_id and p.status == StatusPodstrony.GOTOWA and p.sprawdzono is not None
    assert p.glebokosc == 1                          # dane z odkrywania zostają

    zly = zapisz_podstrone(sesja, skan, _wynik(START + "aktualnosci", blad="Pominięto zgodnie z robots.txt"))
    assert zly.status == StatusPodstrony.BLAD
    assert len(skan.podstrony) == 3


def test_pending_found_by_requested_url_after_redirect(sesja):
    skan = _skan(sesja)
    from audytor.db import dodaj_odkryte

    dodaj_odkryte(sesja, skan, [START + "kontakt.php"])
    p = zapisz_podstrone(sesja, skan, _wynik(START + "kontakt", requested=START + "kontakt.php"))
    assert p.url == START + "kontakt" and p.requested_url == START + "kontakt.php"
    assert len(skan.podstrony) == 1


def test_redirect_to_already_checked_page_removes_pending_row(sesja):
    skan = _skan(sesja)
    zapisz_odkrywanie(sesja, skan, CRAWL)
    zapisz_podstrone(sesja, skan, _wynik(START + "kontakt"))
    # /aktualnosci okazało się przekierowaniem na /kontakt – to nie osobna strona
    wynik = zapisz_podstrone(sesja, skan, _wynik(START + "kontakt", requested=START + "aktualnosci"))
    sesja.commit()
    assert wynik is None
    assert [p.url for p in skan.podstrony] == [START, START + "kontakt"]


def test_old_flow_without_discovery_still_works(sesja):
    """Skan listy podstron (sprint 2) nie tworzy oczekujących – od razu zapisuje sprawdzone."""
    skan = _skan(sesja)
    p = zapisz_podstrone(sesja, skan, _wynik(START))
    assert p.status == StatusPodstrony.GOTOWA and p.glebokosc is None
