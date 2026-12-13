"""Odkrywanie podstron dla trybu „witryna” (F1, F2, sprint 3, osoba 1) – pierwszy krok skanu w kolejce.

Zwykła funkcja, bez Celery: zadanie kolejki (osoba 6, docs/kolejka.md) ustawia status skanu, woła
`odkryj_podstrony`, a potem rozdziela odkryte podstrony na paczki `skanuj_paczke`.

    liczba = odkryj_podstrony(sesje, skan_id, ustawienia)     # -> podstrony „oczekuje” w bazie

Przebieg:
1. Parametry skanu: `{"tryb": "witryna", "glebokosc": 2, "max_podstron": 20}` – `max_podstron` liczy stronę
   startową (jak w trybie listy). `podstrony` w tym trybie nie ma (API je odrzuca), więc są pomijane.
2. Crawler (`SiteCrawler`) w trybie szybkiego odkrywania (`render.discovery_options()`: bez migawek, obrazków,
   czcionek i przewijania) + mapa witryny (`sitemap.xml`). Wczytuje strony tylko do chwili, gdy zna dość adresów
   (`CrawlOptions.enough_urls`) – resztę bierze z kolejki crawlera bez wczytywania: skan i tak każdą podstronę
   otworzy, a serwer gminy dostaje mniej zapytań. Adres, który okaże się błędny (404, przekierowanie poza
   witrynę), skan oznaczy jako podstronę z błędem albo pominie jako duplikat – nic nie ginie po cichu.
3. Kolejność podstron: strona startowa, linki z niej, linki z kolejnych stron (wszerz), na końcu adresy z mapy
   witryny. To próba „najbliższych” podstron, a NIE reprezentatywna (WCAG-EM) – dobór próby: kolejny sprint.
4. Zapis: `crawl.json` w folderze skanu (`wyniki/skan-<id>/`), a w bazie przez `zapisz_odkrywanie`: podstrony
   „oczekuje”, `skan.dokumenty`, `skan.odkrywanie` (podsumowanie, z `site_url` i `stop_reason`) i
   `skan.ostatnie_zapytanie` – żeby pierwsza paczka zachowała pauzę po odkrywaniu.

Limit czasu: `budzet_s` albo `ustawienia.odkrywanie_s` (AUDYTOR_ODKRYWANIE_S, domyślnie 120 s). Po jego
upływie funkcja zwraca to, co już odkryła (`stop_reason: limit_czasu`), a nie wyjątek. Uwaga: crawler sprawdza
czas między stronami, więc może go przekroczyć o czas wczytania jednej strony (`AUDYTOR_TIMEOUT_S`).

Ponowne wywołanie dla tego samego skanu (kolejka z acks_late po padnięciu workera) jest bezpieczne: znane
adresy są pomijane, łączna liczba podstron nie przekracza `max_podstron`, a `crawl.json` jest nadpisywany.

Błąd, przez który skanu nie da się zacząć (strona startowa niedostępna, z błędem HTTP, zablokowana w robots.txt,
przeglądarka nie wstała), to wyjątek `OdkrywanieNieudane` z opisem po polsku – do `skan.opis_bledu`. Statusu skanu ta
funkcja nie zmienia (to robi zadanie kolejki).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from audytor.crawler.crawl import (
    BLAD,
    KONIEC_START,
    OK,
    POMINIETA,
    CrawlOptions,
    CrawlResult,
    SiteCrawler,
    crawl_key,
)
from audytor.crawler.render import Renderer, discovery_options
from audytor.crawler.tempo import RateLimiter, crawl_delay_from_renderer
from audytor.db import Skan, zapisz_odkrywanie
from audytor.skan.lista import DOMYSLNIE_MAX_PODSTRON, LIMIT_PODSTRON
from audytor.ustawienia import Ustawienia

log = logging.getLogger(__name__)

TRYB_WITRYNA = "witryna"
DOMYSLNA_GLEBOKOSC = 2
MAKS_GLEBOKOSC = 5                 # jak w API; większa głębokość przy limicie 50 podstron nic nie daje
DOMYSLNY_BUDZET_S = 120.0          # gdy Ustawienia nie mają jeszcze `odkrywanie_s` (AUDYTOR_ODKRYWANIE_S)


class OdkrywanieNieudane(Exception):
    """Skanu witryny nie da się zacząć. `str(wyjątek)` to opis po polsku – do `skan.opis_bledu`."""


def renderer_odkrywania(ustawienia: Ustawienia) -> Renderer:
    """Przeglądarka do odkrywania: tylko linki – bez obrazków, czcionek, przewijania i migawek."""
    return Renderer(discovery_options(timeout_ms=int(ustawienia.timeout_s * 1000), channel=ustawienia.przegladarka))


def _liczba(wartosc: Any, domyslna: int, od: int, do: int) -> int:
    try:
        liczba = int(wartosc)
    except (TypeError, ValueError):
        liczba = domyslna
    return min(max(liczba, od), do)


def _utc(czas: datetime) -> datetime:
    return czas if czas.tzinfo else czas.replace(tzinfo=timezone.utc)   # SQLite oddaje czas bez strefy


def _powod_startowej(wynik: CrawlResult) -> str:
    """Opis po polsku, dlaczego strona startowa nie dała adresów do skanu."""
    start = wynik.pages[0] if wynik.pages else None
    adres = wynik.start_url
    if start is None:
        return f"Nie udało się otworzyć strony startowej {adres}"
    if start.status == POMINIETA:
        if start.reason and "nieosiągalny" in start.reason:
            return (f"Plik robots.txt witryny {adres} jest nieosiągalny (błąd serwera albo sieci) – zgodnie "
                    "z RFC 9309 nie skanujemy witryny, dopóki nie wiadomo, na co pozwala")
        if start.reason and "robots" in start.reason:
            return f"Strona startowa {adres} jest zablokowana w robots.txt – skan niedozwolony"
        return f"Strona startowa {adres} pominięta: {start.reason}"
    if start.status == BLAD:
        return f"Strona startowa {adres} niedostępna: {start.reason}"
    if start.http_status and start.http_status >= 400:
        return f"Strona startowa {adres} zwróciła błąd HTTP {start.http_status}"
    return f"Na stronie startowej {adres} nie znaleziono żadnych podstron do skanu"


def _kandydaci(wynik: CrawlResult) -> list[dict[str, Any]]:
    """Adresy do skanu w kolejności odkrycia: strony wczytane (HTTP < 400), potem niewczytane z kolejki."""
    wybrane: list[dict[str, Any]] = []
    widziane: set[str] = set()

    def dodaj(url: str, glebokosc: int, znaleziono_na: str | None, wczytana: bool, http: int | None) -> None:
        klucz = crawl_key(url)
        if klucz in widziane:
            return
        widziane.add(klucz)
        # format strony z crawl.json – tego oczekuje zapisz_odkrywanie (strony „ok” z HTTP < 400)
        wybrane.append({"url": url, "final_url": url, "status": OK, "http_status": http, "depth": glebokosc,
                        "found_on": znaleziono_na, "wczytana": wczytana})

    for p in wynik.pages:
        if p.status == OK and p.final_url and (p.http_status or 200) < 400:
            dodaj(p.final_url, p.depth, p.found_on, True, p.http_status)
    for n in wynik.not_visited:
        dodaj(n["url"], n["depth"], n.get("found_on"), False, None)
    return wybrane


def odkryj_podstrony(
    sesje: sessionmaker[Session],
    skan_id: int,
    ustawienia: Ustawienia,
    renderer: Callable[[Ustawienia], AbstractContextManager[Renderer]] = renderer_odkrywania,
    spij: Callable[[float], None] = time.sleep,
    budzet_s: float | None = None,
) -> int:
    """Odkrywa podstrony skanu w trybie „witryna” i zapisuje je w bazie (status „oczekuje”).

    Zwraca liczbę NOWO dodanych podstron (przy ponownym wywołaniu może być 0). Strona startowa jest zawsze
    pierwsza. Błąd uniemożliwiający skan -> `OdkrywanieNieudane`. Szczegóły: opis modułu.
    """
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan is None:
            raise OdkrywanieNieudane(f"Nie ma skanu #{skan_id}")
        url_startowy = skan.url_startowy
        parametry = dict(skan.parametry or {})
        juz_w_skanie = len(skan.podstrony)
        ostatnie_zapytanie = skan.ostatnie_zapytanie

    max_podstron = _liczba(parametry.get("max_podstron"), DOMYSLNIE_MAX_PODSTRON, 1, LIMIT_PODSTRON)
    glebokosc = _liczba(parametry.get("glebokosc"), DOMYSLNA_GLEBOKOSC, 0, MAKS_GLEBOKOSC)
    miejsca = max_podstron - juz_w_skanie
    if miejsca <= 0:
        log.info("Skan #%s: ma już %d podstron (limit %d) – odkrywanie pominięte", skan_id, juz_w_skanie,
                 max_podstron)
        return 0
    if budzet_s is None:
        budzet_s = float(getattr(ustawienia, "odkrywanie_s", DOMYSLNY_BUDZET_S))

    folder_skanu = ustawienia.wyniki_dir / f"skan-{skan_id}"
    opcje = CrawlOptions(
        max_depth=glebokosc,
        max_pages=max_podstron,          # wczytujemy najwyżej tyle stron, ile skan i tak sprawdzi
        delay_s=ustawienia.opoznienie_s,
        time_budget_s=budzet_s,
        save_snapshots=False,
        use_sitemap=True,
        enough_urls=max_podstron,
    )
    try:
        with renderer(ustawienia) as r:
            # Zegar ścienny: chwila ostatniego zapytania idzie przez bazę do następnego zadania (paczki).
            limiter = RateLimiter(ustawienia.opoznienie_s, crawl_delay_from_renderer(r), clock=time.time, sleep=spij)
            if ostatnie_zapytanie is not None:
                limiter.visited(url_startowy, at=_utc(ostatnie_zapytanie).timestamp())
            wynik = SiteCrawler(r, opcje, limiter=limiter).crawl(url_startowy, out_dir=folder_skanu)
    except OdkrywanieNieudane:
        raise
    except Exception as exc:  # przeglądarka nie wstała, błąd zapisu crawl.json… – opis dla audytora
        log.exception("Skan #%s: odkrywanie podstron nie powiodło się", skan_id)
        raise OdkrywanieNieudane(f"Odkrywanie podstron nie powiodło się: {type(exc).__name__}: {exc}") from exc

    # Strona startowa musi działać: 404 albo błąd na niej to zwykle literówka w adresie zlecenia – skan reszty
    # witryny (np. z mapy) bez niej wprowadzałby w błąd.
    start = wynik.pages[0] if wynik.pages else None
    if wynik.stop_reason == KONIEC_START or start is None or start.status != OK or (start.http_status or 200) >= 400:
        raise OdkrywanieNieudane(_powod_startowej(wynik))
    kandydaci = _kandydaci(wynik)

    crawl = wynik.to_dict()
    pelny = len(crawl.pop("not_visited"))
    zablokowane = len(crawl.pop("blocked_by_robots"))
    crawl["pages"] = kandydaci
    # do skan.odkrywanie trafia podsumowanie – pełne listy są w crawl.json w folderze skanu
    crawl.update(plik=f"skan-{skan_id}/crawl.json", nie_odwiedzone=pelny, zablokowane_robots=zablokowane,
                 tryb=TRYB_WITRYNA)
    if crawl.get("sitemap"):
        crawl["sitemap"] = {k: v for k, v in crawl["sitemap"].items() if k != "files"} | {
            "pliki": [f["url"] for f in crawl["sitemap"]["files"]]}

    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        znane = {crawl_key(p.url) for p in skan.podstrony} | {crawl_key(p.requested_url) for p in skan.podstrony}
        nowe = [k for k in kandydaci if crawl_key(k["url"]) not in znane]
        crawl["pages"] = nowe[: max(max_podstron - len(skan.podstrony), 0)]
        crawl["wybrane"] = len(crawl["pages"])
        dodane = zapisz_odkrywanie(sesja, skan, crawl)
        ostatnio = [t for t in (limiter.last_visit(wynik.site_url or url_startowy), limiter.last_visit(url_startowy))
                    if t is not None]
        if ostatnio:
            skan.ostatnie_zapytanie = datetime.fromtimestamp(max(ostatnio), timezone.utc)
        sesja.commit()

    log.info("Skan #%s: odkryto %d podstron (%s, wczytano %d stron, z mapy witryny: %d)", skan_id, dodane,
             wynik.stop_reason, len(wynik.pages), wynik.summary()["z_sitemap"])
    return dodane
