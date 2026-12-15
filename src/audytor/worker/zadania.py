"""Zadania workera: wykonanie skanu zleconego przez API.

Przebieg (sprint 2 – lista podstron, F6):
    oczekuje -> w_trakcie -> dla każdej podstrony: skanuj_strone (render + axe-core) -> zapis podstrony
                          -> zakonczony (gdy choć jedna podstrona sprawdzona) albo blad (gdy żadna)

Lista podstron: `url_startowy` + `parametry["podstrony"]` (tylko ta sama witryna, limit `max_podstron`) –
`audytor.skan.lista_podstron`. Jedna przeglądarka na cały skan; między podstronami tej samej witryny
pauza `AUDYTOR_OPOZNIENIE_S` albo Crawl-delay z robots.txt – wspólny z crawlerem `RateLimiter`
(`audytor.crawler.tempo`). Chwila ostatniego zapytania trafia do `skan.ostatnie_zapytanie`, więc pauza
działa też między zadaniami tego samego skanu (paczki kolejki, docs/kolejka.md). Podstrona, której nie
udało się sprawdzić (robots.txt, timeout), jest zapisywana z polem `blad` – skan idzie dalej. Każda
podstrona trafia do bazy od razu, więc API pokazuje postęp w trakcie skanu.

Po axe-core każdej podstrony worker uruchamia kroki modułów (alt, fokus), a na końcu kroki skanu
(deklaracja) – punkty podpięcia w `audytor.worker.kroki`, każdy moduł w osobnym pliku.

Migawki i wynik.json lądują w `AUDYTOR_WYNIKI_DIR/skan-<id>/<podstrona>/`, wyniki także w bazie.
Tryb „witryna” (odkrywanie podstron + paczki z ponawianiem, sprint 3) – `audytor.worker.kolejka`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from audytor.crawler.render import Renderer, RenderOptions, RobotsDisallowedError
from audytor.db import (
    Skan,
    StatusSkanu,
    otworz_baze,
    podsumowanie_witryny,
    zapisz_podstrone,
    zapisz_wynik_deklaracji,
    zapisz_wynik_fokusu,
)
from audytor.crawler.tempo import RateLimiter, crawl_delay_from_renderer
from audytor.skan import lista_podstron, skanuj_strone
from audytor.ustawienia import Ustawienia
from audytor.wyniki import WynikStrony, teraz_utc, zapisz_wynik

from .celery_app import ZADANIE_SKANU, app
from .kroki import (
    KontekstPodstrony,
    KontekstSkanu,
    Kroki,
    domyslne_kroki,
    uruchom_kroki_podstrony,
    uruchom_kroki_skanu,
)

log = logging.getLogger(__name__)

MAX_OPIS_BLEDU = 2000
# Ile sekund skanu na nowe podstrony: zapas przed miękkim limitem Celery (task_soft_time_limit = 540 s),
# żeby skan długiej listy skończył się porządnie (reszta podstron z „blad”), a nie wyjątkiem w połowie.
BUDZET_S = 480


def _teraz() -> datetime:
    return datetime.now(timezone.utc)


def domyslny_renderer(ustawienia: Ustawienia) -> Renderer:
    options = RenderOptions(
        timeout_ms=int(ustawienia.timeout_s * 1000),
        screenshot_type="jpeg",
        save_mhtml=False,
        channel=ustawienia.przegladarka,
    )
    return Renderer(options)


def _opis_wyjatku(exc: BaseException) -> str:
    if isinstance(exc, RobotsDisallowedError):
        return f"Pominięto zgodnie z robots.txt – {exc}"
    tekst = str(exc).strip() or type(exc).__name__
    return tekst[:MAX_OPIS_BLEDU]


def _nieudana(url: str, opis: str) -> WynikStrony:
    return WynikStrony(url=url, requested_url=url, sprawdzono=teraz_utc(), blad=opis)


def oznacz_blad_http(wynik: WynikStrony) -> WynikStrony:
    """Strona z kodem HTTP >= 400 (np. 500 serwera gminy, 404) to podstrona NIE sprawdzona: axe-core oceniał
    stronę błędu, a nie właściwą treść. Zapisujemy ją z `blad`, bez problemów (uwaga z PR #46)."""
    if wynik.blad is None and wynik.http_status is not None and wynik.http_status >= 400:
        wynik.blad = f"Strona zwróciła błąd HTTP {wynik.http_status} – wyniki pominięte"
        wynik.problemy = []
    return wynik


def _utc(czas: datetime) -> datetime:
    # SQLite oddaje czas bez strefy – zapisujemy UTC, więc brak strefy = UTC.
    return czas if czas.tzinfo else czas.replace(tzinfo=timezone.utc)


def _zapamietaj_zapytanie(skan: Skan, limiter: RateLimiter, url: str) -> None:
    """Chwila ostatniego zapytania do witryny → `skan.ostatnie_zapytanie` (limit tempa w kolejnym zadaniu)."""
    chwila = limiter.last_visit(url)
    if chwila is not None:
        skan.ostatnie_zapytanie = datetime.fromtimestamp(chwila, timezone.utc)


def _oznacz_blad(sesje: sessionmaker[Session], skan_id: int, opis: str) -> None:
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        skan.status = StatusSkanu.BLAD
        skan.opis_bledu = opis[:MAX_OPIS_BLEDU]
        skan.zakonczono = _teraz()
        sesja.commit()


def wykonaj_skan(
    sesje: sessionmaker[Session],
    skan_id: int,
    ustawienia: Ustawienia,
    renderer: Callable[[Ustawienia], AbstractContextManager[Renderer]] = domyslny_renderer,
    budzet_s: float = BUDZET_S,
    spij: Callable[[float], None] = time.sleep,
    kroki: Kroki | None = None,
) -> StatusSkanu | None:
    """Wykonuje skan o podanym id (wszystkie jego podstrony) i zapisuje wyniki w bazie.

    Po axe-core na każdej podstronie uruchamia kroki podstrony (alt, fokus), a na końcu kroki skanu
    (deklaracja) – `audytor.worker.kroki`. Zwraca końcowy status (None = brak skanu).
    """
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan is None:
            log.warning("Skan #%s nie istnieje – pomijam", skan_id)
            return None
        if skan.status != StatusSkanu.OCZEKUJE:
            # Np. to samo zadanie dostarczone drugi raz po restarcie workera.
            log.info("Skan #%s ma status %s – pomijam", skan_id, skan.status)
            return skan.status
        skan.status = StatusSkanu.W_TRAKCIE
        skan.rozpoczeto = _teraz()
        sesja.commit()
        url_startowy = skan.url_startowy
        parametry = dict(skan.parametry or {})
        lista = lista_podstron(url_startowy, parametry)
        ostatnie_zapytanie = skan.ostatnie_zapytanie

    kroki = (kroki if kroki is not None else domyslne_kroki()).bez(parametry.get("pomin_kroki") or [])
    for uwaga in lista.pominiete:
        log.info("Skan #%s: %s", skan_id, uwaga)
    folder_skanu = ustawienia.wyniki_dir / f"skan-{skan_id}"
    start = time.monotonic()

    def pozostalo_s() -> float:
        return budzet_s - (time.monotonic() - start)

    zapisane: set[str] = set()       # final_url zapisanych podstron (dwa adresy mogą przekierować w to samo miejsce)
    sprawdzone: list[WynikStrony] = []
    startowa: tuple[WynikStrony, Path | None] | None = None   # wynik i migawka strony startowej
    pierwszy_blad: str | None = None
    ctx_skanu: KontekstSkanu | None = None

    try:
        with renderer(ustawienia) as r:
            # Zegar ścienny (time.time), bo chwila ostatniego zapytania jest przenoszona przez bazę między zadaniami.
            limiter = RateLimiter(ustawienia.opoznienie_s, crawl_delay_from_renderer(r), clock=time.time, sleep=spij)
            if ostatnie_zapytanie is not None:
                limiter.visited(url_startowy, at=_utc(ostatnie_zapytanie).timestamp())

            @contextmanager
            def otworz(url: str):
                # Dla kroków: ta sama przeglądarka i ten sam limit tempa co skan podstron.
                limiter.wait(url)
                try:
                    with r.open(url) as opened:
                        yield opened
                finally:
                    limiter.visited(url)

            def czekaj(url: str) -> None:
                # Dla kroków pobierających stronę własnym klientem (np. wyszukiwanie deklaracji).
                limiter.wait(url)
                limiter.visited(url)

            for url in lista.adresy:
                folder = None
                if pozostalo_s() <= 0:
                    wynik = _nieudana(url, f"Nie sprawdzono – przekroczony czas skanu ({budzet_s:.0f} s)")
                else:
                    limiter.wait(url)
                    try:
                        wynik, folder = skanuj_strone(r, url, folder_skanu)
                    except Exception as exc:   # jedna zepsuta podstrona nie przerywa skanu
                        log.warning("Skan #%s: podstrona %s nie sprawdzona: %s", skan_id, url, exc)
                        wynik = _nieudana(url, _opis_wyjatku(exc))
                    finally:
                        limiter.visited(url)
                    oznacz_blad_http(wynik)

                if wynik.url in zapisane:
                    log.info("Skan #%s: %s to ta sama strona co już sprawdzona (%s)", skan_id, url, wynik.url)
                    continue
                zapisane.add(wynik.url)

                ctx = None
                if wynik.blad is None:
                    ctx = KontekstPodstrony(
                        skan_id=skan_id, wynik=wynik, folder=folder, jest_startowa=url == lista.adresy[0],
                        ustawienia=ustawienia, parametry=parametry, otworz=otworz, pozostalo_s=pozostalo_s,
                    )
                    uruchom_kroki_podstrony(kroki.podstrony, ctx)
                    if folder is not None:
                        zapisz_wynik(wynik, folder)     # wynik.json z problemami dopisanymi przez kroki
                    sprawdzone.append(wynik)
                    if ctx.jest_startowa:
                        startowa = (wynik, folder)
                elif pierwszy_blad is None:
                    pierwszy_blad = wynik.blad

                with sesje() as sesja:
                    skan = sesja.get(Skan, skan_id)
                    podstrona = zapisz_podstrone(sesja, skan, wynik)
                    if podstrona is not None and ctx is not None and ctx.fokus is not None:
                        zapisz_wynik_fokusu(sesja, podstrona, ctx.fokus,
                                            limit_krokow=ctx.fokus_limit_krokow, mapa=ctx.fokus_mapa)
                    _zapamietaj_zapytanie(skan, limiter, url_startowy)
                    sesja.commit()

            if sprawdzone and kroki.skanu:
                ctx_skanu = KontekstSkanu(
                    skan_id=skan_id, url_startowy=url_startowy, podstrony=sprawdzone, folder_skanu=folder_skanu,
                    ustawienia=ustawienia, parametry=parametry, otworz=otworz, pozostalo_s=pozostalo_s,
                    startowa=startowa[0] if startowa else None, folder_startowej=startowa[1] if startowa else None,
                    czekaj=czekaj,
                )
                uruchom_kroki_skanu(kroki.skanu, ctx_skanu)
    except BaseException as exc:  # przeglądarka nie wstała, SoftTimeLimitExceeded, KeyboardInterrupt…
        log.exception("Skan #%s zakończony błędem", skan_id)
        _oznacz_blad(sesje, skan_id, _opis_wyjatku(exc))
        if not isinstance(exc, Exception):
            raise
        return StatusSkanu.BLAD

    if not sprawdzone:
        _oznacz_blad(sesje, skan_id, pierwszy_blad or "Nie sprawdzono żadnej podstrony")
        return StatusSkanu.BLAD
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if ctx_skanu is not None and ctx_skanu.deklaracja is not None:
            zapisz_wynik_deklaracji(sesja, skan, ctx_skanu.deklaracja, sprawdzono=ctx_skanu.deklaracja_sprawdzono)
        _zapamietaj_zapytanie(skan, limiter, url_startowy)
        skan.podsumowanie = podsumowanie_witryny(skan)    # raz na końcu – API nie liczy go przy każdym GET
        skan.status = StatusSkanu.ZAKONCZONY
        skan.zakonczono = _teraz()
        sesja.commit()
    log.info("Skan #%s zakończony: %d z %d podstron sprawdzonych", skan_id, len(sprawdzone), len(zapisane))
    return StatusSkanu.ZAKONCZONY


@lru_cache(maxsize=4)
def _sesje(db_url: str) -> sessionmaker[Session]:
    # Jedna pula połączeń na proces workera. Tabele tworzą migracje (alembic upgrade head).
    return otworz_baze(db_url, utworz=False)


@app.task(name=ZADANIE_SKANU)
def skanuj_strone_zadanie(skan_id: int) -> str | None:
    """Wejście do kolejki dla każdego skanu z API. Tryb „witryna” idzie łańcuchem zadań z `kolejka.py`."""
    ustawienia = Ustawienia.ze_srodowiska()
    sesje = _sesje(ustawienia.db_url)
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        witryna = skan is not None and (skan.parametry or {}).get("tryb") == "witryna"
    if witryna:
        from .kolejka import zlec_skan_witryny
        zlec_skan_witryny(skan_id)
        return "odkrywanie"
    status = wykonaj_skan(sesje, skan_id, ustawienia)
    return status.value if status else None
