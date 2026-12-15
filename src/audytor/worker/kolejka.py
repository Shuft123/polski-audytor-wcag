"""Kolejka skanu w trybie „witryna” (F4, sprint 3, osoba 6) – projekt w docs/kolejka.md.

    POST /skany {"tryb": "witryna"} -> odkryj_podstrony -> skanuj_paczke -> skanuj_paczke … -> zakoncz_skan

1. `odkryj_podstrony` – ustawia skan `w_trakcie` i woła odkrywanie podstron (`audytor.worker.odkrywanie`,
   osoba 1): podstrony trafiają do bazy ze statusem `oczekuje`. Gdy skanu nie da się zacząć
   (`OdkrywanieNieudane` – strona startowa niedostępna, robots.txt) – skan `blad` z opisem.
2. `skanuj_paczke` – bierze do `ROZMIAR_PACZKI` następnych podstron (`oczekuje` / `w_trakcie`), sprawdza je
   tak jak tryb listy (render + axe-core + kroki modułów) i zapisuje każdą od razu – API pokazuje postęp.
   Podstrony, na które zabrakło czasu paczki, wracają do `oczekuje` i weźmie je następna paczka.
   Po paczce zadanie samo zleca następną albo – gdy nic nie zostało – `zakoncz_skan`. Paczki jednej witryny
   idą więc po kolei (łańcuch), a pauza między zapytaniami przechodzi między nimi przez `skan.ostatnie_zapytanie`.
3. `zakoncz_skan` – kroki skanu (deklaracja dostępności), podsumowanie witryny (zapisywane raz, w
   `skan.podsumowanie`) i końcowy status: `zakonczony`, gdy choć jedna podstrona sprawdzona, inaczej `blad`.

Odporność:
- błąd jednej podstrony (timeout, robots.txt, HTTP >= 400) – podstrona ze statusem `blad`, skan idzie dalej;
- błąd całej paczki (przeglądarka nie wstała, baza chwilowo niedostępna, limit czasu zadania) – ponowienie
  z rosnącą przerwą (`MAKS_PONOWIEN`); gdy i to zawiedzie, podstrony tej paczki dostają `blad`, a łańcuch
  idzie dalej – skan nigdy nie zostaje „w trakcie” na zawsze;
- padnięty worker (`acks_late`) – zadanie wraca do kolejki, a podstrony `w_trakcie` są brane jeszcze raz;
- każde zadanie sprawdza status skanu, więc drugie dostarczenie tego samego zadania nic nie psuje.

Logika jest w zwykłych funkcjach (testy bez Redisa i przeglądarki), zadania Celery tylko je wołają.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session, sessionmaker

from audytor.crawler.render import Renderer
from audytor.crawler.tempo import RateLimiter, crawl_delay_from_renderer
from audytor.db import (
    Podstrona,
    Skan,
    StatusPodstrony,
    StatusSkanu,
    oznacz_w_trakcie,
    podstrony_do_sprawdzenia,
    podsumowanie_witryny,
    wynik_podstrony,
    zapisz_podstrone,
    zapisz_wynik_deklaracji,
    zapisz_wynik_fokusu,
)
from audytor.ustawienia import Ustawienia
from audytor.wyniki import WynikStrony, zapisz_wynik

from . import zadania
from .celery_app import ZADANIE_ODKRYWANIA, ZADANIE_PACZKI, ZADANIE_ZAKONCZENIA, app
from .kroki import KontekstPodstrony, KontekstSkanu, Kroki, domyslne_kroki, uruchom_kroki_podstrony, uruchom_kroki_skanu
from .odkrywanie import OdkrywanieNieudane, odkryj_podstrony
from .zadania import (
    _nieudana,
    _opis_wyjatku,
    _oznacz_blad,
    _sesje,
    _teraz,
    _utc,
    _zapamietaj_zapytanie,
    domyslny_renderer,
    oznacz_blad_http,
)

log = logging.getLogger(__name__)

ROZMIAR_PACZKI = 5
# Czas paczki na nowe podstrony – duży zapas przed miękkim limitem zadania (540 s): jedna podstrona z krokami
# (fokus, opisy AI) potrafi zająć ponad minutę, a paczka ma skończyć się porządnie, nie wyjątkiem.
BUDZET_PACZKI_S = 300
MAKS_PONOWIEN = 2
PRZERWA_PONOWIENIA_S = 15          # 15 s, potem 30 s
ZAPAS_ODKRYWANIA_S = 60            # crawler może przekroczyć swój budżet o wczytanie jednej strony (PR #44)

Fabryka = Callable[[Ustawienia], AbstractContextManager[Renderer]]


def _adres_witryny(skan: Skan) -> str:
    """Adres, po którego hoście liczy się pauza między zapytaniami. Gdy strona startowa przekierowała na inną
    witrynę (np. gmina.pl -> bip.gmina.pl), odkrywanie zapisuje ją w `site_url` – tam idą zapytania skanu."""
    return (skan.odkrywanie or {}).get("site_url") or skan.url_startowy


def _jest_startowa(podstrona: Podstrona, skan: Skan) -> bool:
    if podstrona.glebokosc is not None:
        return podstrona.glebokosc == 0
    return skan.url_startowy in (podstrona.url, podstrona.requested_url)


def _limiter(sesje: sessionmaker[Session], skan_id: int, ustawienia: Ustawienia, r: Renderer | None,
             spij: Callable[[float], None]) -> RateLimiter:
    """Limit tempa skanu z pauzą liczoną od ostatniego zapytania poprzedniego zadania (zegar ścienny)."""
    crawl_delay = crawl_delay_from_renderer(r) if r is not None else None
    limiter = RateLimiter(ustawienia.opoznienie_s, crawl_delay, clock=time.time, sleep=spij)
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan.ostatnie_zapytanie is not None:
            limiter.visited(_adres_witryny(skan), at=_utc(skan.ostatnie_zapytanie).timestamp())
    return limiter


# --- 1. odkrywanie -------------------------------------------------------------------------------------


def wykonaj_odkrywanie(
    sesje: sessionmaker[Session],
    skan_id: int,
    ustawienia: Ustawienia,
    odkryj: Callable[..., int] = odkryj_podstrony,
) -> bool:
    """Pierwszy krok skanu witryny. Zwraca True, gdy można zlecać paczki (False – skan pominięty albo `blad`)."""
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan is None or skan.status not in (StatusSkanu.OCZEKUJE, StatusSkanu.W_TRAKCIE):
            log.info("Skan #%s: odkrywanie pominięte (%s)", skan_id, skan.status if skan else "brak skanu")
            return False
        if skan.status == StatusSkanu.OCZEKUJE:
            skan.status = StatusSkanu.W_TRAKCIE
            skan.rozpoczeto = _teraz()
            sesja.commit()
    try:
        liczba = odkryj(sesje, skan_id, ustawienia)
    except OdkrywanieNieudane as exc:
        log.warning("Skan #%s: odkrywanie nieudane: %s", skan_id, exc)
        _oznacz_blad(sesje, skan_id, str(exc))
        return False
    except Exception as exc:
        log.exception("Skan #%s: odkrywanie zakończone błędem", skan_id)
        _oznacz_blad(sesje, skan_id, f"Nie udało się odkryć podstron – {_opis_wyjatku(exc)}")
        return False
    log.info("Skan #%s: odkryto %d podstron", skan_id, liczba)
    return True


# --- 2. paczki ------------------------------------------------------------------------------------------


def skanuj_paczke(
    sesje: sessionmaker[Session],
    skan_id: int,
    ustawienia: Ustawienia,
    renderer: Fabryka = domyslny_renderer,
    rozmiar: int = ROZMIAR_PACZKI,
    budzet_s: float = BUDZET_PACZKI_S,
    spij: Callable[[float], None] = time.sleep,
    kroki: Kroki | None = None,
) -> bool:
    """Sprawdza następną paczkę podstron skanu. Zwraca True, gdy zostały jeszcze podstrony do sprawdzenia.

    Wyjątek (np. przeglądarka nie wstała) wychodzi na zewnątrz – zadanie Celery ponawia paczkę.
    """
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan is None or skan.status != StatusSkanu.W_TRAKCIE:
            log.info("Skan #%s: paczka pominięta (%s)", skan_id, skan.status if skan else "brak skanu")
            return False
        paczka = podstrony_do_sprawdzenia(sesja, skan_id, limit=rozmiar)
        if not paczka:
            return False
        oznacz_w_trakcie(sesja, paczka)
        sesja.commit()
        adresy = [(p.id, p.url, _jest_startowa(p, skan)) for p in paczka]
        parametry = dict(skan.parametry or {})
        adres_witryny = _adres_witryny(skan)

    kroki = (kroki if kroki is not None else domyslne_kroki()).bez(parametry.get("pomin_kroki") or [])
    folder_skanu = ustawienia.wyniki_dir / f"skan-{skan_id}"
    start = time.monotonic()

    def pozostalo_s() -> float:
        return budzet_s - (time.monotonic() - start)

    with renderer(ustawienia) as r:
        limiter = _limiter(sesje, skan_id, ustawienia, r, spij)
        otworz = _otwieracz(r, limiter)

        for i, (pid, url, startowa) in enumerate(adresy):
            if i > 0 and pozostalo_s() <= 0:       # pierwsza podstrona zawsze – paczka musi posunąć skan
                _przywroc(sesje, [pid for pid, _, _ in adresy[i:]])
                log.info("Skan #%s: koniec czasu paczki, %d podstron wraca do kolejki", skan_id, len(adresy) - i)
                break
            wynik, folder = _sprawdz(r, limiter, url, folder_skanu, skan_id)
            ctx = None
            if wynik.blad is None:
                ctx = KontekstPodstrony(
                    skan_id=skan_id, wynik=wynik, folder=folder, jest_startowa=startowa, ustawienia=ustawienia,
                    parametry=parametry, otworz=otworz, pozostalo_s=pozostalo_s,
                )
                uruchom_kroki_podstrony(kroki.podstrony, ctx)
                if folder is not None:
                    zapisz_wynik(wynik, folder)
            with sesje() as sesja:
                skan = sesja.get(Skan, skan_id)
                podstrona = zapisz_podstrone(sesja, skan, wynik)
                if podstrona is None:
                    log.info("Skan #%s: %s to ta sama strona co już sprawdzona (%s)", skan_id, url, wynik.url)
                elif ctx is not None and ctx.fokus is not None:
                    zapisz_wynik_fokusu(sesja, podstrona, ctx.fokus,
                                        limit_krokow=ctx.fokus_limit_krokow, mapa=ctx.fokus_mapa)
                _zapamietaj_zapytanie(skan, limiter, adres_witryny)
                sesja.commit()

    with sesje() as sesja:
        return bool(podstrony_do_sprawdzenia(sesja, skan_id, limit=1))


def _otwieracz(r: Renderer, limiter: RateLimiter):
    @contextmanager
    def otworz(url: str) -> Iterator:
        limiter.wait(url)
        try:
            with r.open(url) as opened:
                yield opened
        finally:
            limiter.visited(url)
    return otworz


def _sprawdz(r: Renderer, limiter: RateLimiter, url: str, folder_skanu: Path,
             skan_id: int) -> tuple[WynikStrony, Path | None]:
    limiter.wait(url)
    try:
        wynik, folder = zadania.skanuj_strone(r, url, folder_skanu)
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:   # jedna zepsuta podstrona nie przerywa paczki
        log.warning("Skan #%s: podstrona %s nie sprawdzona: %s", skan_id, url, exc)
        return _nieudana(url, _opis_wyjatku(exc)), None
    finally:
        limiter.visited(url)
    return oznacz_blad_http(wynik), folder


def _przywroc(sesje: sessionmaker[Session], ids: list[int]) -> None:
    with sesje() as sesja:
        for pid in ids:
            p = sesja.get(Podstrona, pid)
            if p is not None and p.status == StatusPodstrony.W_TRAKCIE:
                p.status = StatusPodstrony.OCZEKUJE
        sesja.commit()


def porzuc_paczke(sesje: sessionmaker[Session], skan_id: int, opis: str) -> None:
    """Paczka nie udała się mimo ponowień – jej podstrony (`w_trakcie`) dostają `blad`, łańcuch idzie dalej."""
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan is None:
            return
        for p in [p for p in skan.podstrony if p.status == StatusPodstrony.W_TRAKCIE]:
            zapisz_podstrone(sesja, skan, _nieudana(p.url, f"Nie sprawdzono – {opis}"))
        sesja.commit()


# --- 3. zakończenie -------------------------------------------------------------------------------------


def zakoncz_skan(
    sesje: sessionmaker[Session],
    skan_id: int,
    ustawienia: Ustawienia,
    renderer: Fabryka = domyslny_renderer,
    budzet_s: float = BUDZET_PACZKI_S,
    spij: Callable[[float], None] = time.sleep,
    kroki: Kroki | None = None,
) -> StatusSkanu | None:
    """Kroki skanu (deklaracja), podsumowanie witryny i końcowy status skanu."""
    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if skan is None:
            return None
        if skan.status != StatusSkanu.W_TRAKCIE:
            return skan.status
        for p in podstrony_do_sprawdzenia(sesja, skan_id):    # nie powinno się zdarzyć – ale skan musi się skończyć
            zapisz_podstrone(sesja, skan, _nieudana(p.url, "Nie sprawdzono – skan zakończony wcześniej"))
        sesja.commit()
        gotowe = [p for p in skan.podstrony if p.status == StatusPodstrony.GOTOWA]
        if not gotowe:
            pierwszy = next((p.blad for p in skan.podstrony if p.blad), None)
            opis = pierwszy or "Nie sprawdzono żadnej podstrony"
        else:
            opis = None
            podstrony = [wynik_podstrony(p) for p in gotowe]
            startowa_db = next((p for p in gotowe if _jest_startowa(p, skan)), None)
        parametry = dict(skan.parametry or {})
        url_startowy = skan.url_startowy

    if opis is not None:
        _oznacz_blad(sesje, skan_id, opis)
        return StatusSkanu.BLAD

    kroki = (kroki if kroki is not None else domyslne_kroki()).bez(parametry.get("pomin_kroki") or [])
    folder_skanu = ustawienia.wyniki_dir / f"skan-{skan_id}"
    start = time.monotonic()
    startowa = podstrony[gotowe.index(startowa_db)] if startowa_db is not None else None
    folder_startowej = folder_skanu / startowa.migawka if startowa is not None and startowa.migawka else None

    deklaracja = None
    if kroki.skanu:
        limiter = _limiter(sesje, skan_id, ustawienia, None, spij)
        with ExitStack() as stos:
            przegladarka: list[Renderer] = []

            @contextmanager
            def otworz(url: str):
                # Przeglądarka dopiero, gdy krok jej potrzebuje (deklaracja zwykle czyta migawkę startowej).
                if not przegladarka:
                    przegladarka.append(stos.enter_context(renderer(ustawienia)))
                with _otwieracz(przegladarka[0], limiter)(url) as opened:
                    yield opened

            def czekaj(url: str) -> None:
                limiter.wait(url)
                limiter.visited(url)

            ctx = KontekstSkanu(
                skan_id=skan_id, url_startowy=url_startowy, podstrony=podstrony, folder_skanu=folder_skanu,
                ustawienia=ustawienia, parametry=parametry, otworz=otworz,
                pozostalo_s=lambda: budzet_s - (time.monotonic() - start),
                startowa=startowa, folder_startowej=folder_startowej, czekaj=czekaj,
            )
            uruchom_kroki_skanu(kroki.skanu, ctx)
            deklaracja = ctx

    with sesje() as sesja:
        skan = sesja.get(Skan, skan_id)
        if kroki.skanu:
            _zapamietaj_zapytanie(skan, limiter, _adres_witryny(skan))
        if deklaracja is not None and deklaracja.deklaracja is not None:
            zapisz_wynik_deklaracji(sesja, skan, deklaracja.deklaracja, sprawdzono=deklaracja.deklaracja_sprawdzono)
        skan.podsumowanie = podsumowanie_witryny(skan)
        skan.status = StatusSkanu.ZAKONCZONY
        skan.zakonczono = _teraz()
        sesja.commit()
    log.info("Skan #%s (witryna) zakończony: %d podstron sprawdzonych", skan_id, len(podstrony))
    return StatusSkanu.ZAKONCZONY


# --- zadania Celery -------------------------------------------------------------------------------------


def _limit_odkrywania() -> float:
    try:
        return float(os.environ.get("AUDYTOR_ODKRYWANIE_S") or Ustawienia.odkrywanie_s) + ZAPAS_ODKRYWANIA_S
    except ValueError:
        return Ustawienia.odkrywanie_s + ZAPAS_ODKRYWANIA_S


def zlec_skan_witryny(skan_id: int) -> None:
    """Początek łańcucha – wołane przez API po utworzeniu skanu w trybie „witryna”."""
    odkryj_podstrony_zadanie.delay(skan_id)


@app.task(name=ZADANIE_ODKRYWANIA, soft_time_limit=_limit_odkrywania(), time_limit=_limit_odkrywania() + 30)
def odkryj_podstrony_zadanie(skan_id: int) -> bool:
    ustawienia = Ustawienia.ze_srodowiska()
    sesje = _sesje(ustawienia.db_url)
    try:
        dalej = wykonaj_odkrywanie(sesje, skan_id, ustawienia)
    except SoftTimeLimitExceeded:
        _oznacz_blad(sesje, skan_id, "Przekroczony czas odkrywania podstron")
        return False
    if dalej:
        skanuj_paczke_zadanie.delay(skan_id)
    return dalej


@app.task(name=ZADANIE_PACZKI, bind=True, max_retries=MAKS_PONOWIEN)
def skanuj_paczke_zadanie(self, skan_id: int) -> bool:
    ustawienia = Ustawienia.ze_srodowiska()
    sesje = _sesje(ustawienia.db_url)
    try:
        zostalo = skanuj_paczke(sesje, skan_id, ustawienia)
    except Exception as exc:     # także SoftTimeLimitExceeded
        if self.request.retries < self.max_retries:
            log.warning("Skan #%s: paczka nieudana (%s) – ponawiam", skan_id, exc)
            raise self.retry(exc=exc, countdown=PRZERWA_PONOWIENIA_S * 2 ** self.request.retries) from exc
        log.exception("Skan #%s: paczka nieudana po %d ponowieniach", skan_id, self.max_retries)
        porzuc_paczke(sesje, skan_id, f"błąd paczki po ponowieniach: {_opis_wyjatku(exc)}")
        with sesje() as sesja:
            zostalo = bool(podstrony_do_sprawdzenia(sesja, skan_id, limit=1))
    if zostalo:
        skanuj_paczke_zadanie.delay(skan_id)
    else:
        zakoncz_skan_zadanie.delay(skan_id)
    return zostalo


@app.task(name=ZADANIE_ZAKONCZENIA, bind=True, max_retries=MAKS_PONOWIEN)
def zakoncz_skan_zadanie(self, skan_id: int) -> str | None:
    ustawienia = Ustawienia.ze_srodowiska()
    sesje = _sesje(ustawienia.db_url)
    try:
        status = zakoncz_skan(sesje, skan_id, ustawienia)
    except Exception as exc:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=PRZERWA_PONOWIENIA_S * 2 ** self.request.retries) from exc
        log.exception("Skan #%s: zakończenie nieudane", skan_id)
        _oznacz_blad(sesje, skan_id, f"Nie udało się zakończyć skanu – {_opis_wyjatku(exc)}")
        return StatusSkanu.BLAD.value
    return status.value if status else None
