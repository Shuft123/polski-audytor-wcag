"""REST API (F21): zdrowie usługi, zlecenie skanu (z podstronami), status, podstrony, wyniki i zrzuty.

Sprint 2: wyniki testu fokusu i deklaracji w odpowiedzi, podgląd zrzutów ekranu i map fokusu,
walidowane parametry skanu (`podstrony`, `max_podstron`, `pomin_kroki`).

Uruchomienie:
    audytor-api                       # = uvicorn audytor.api.app:create_app --factory
Dokumentacja interaktywna (Swagger): http://localhost:8000/docs
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from audytor import __version__
from audytor.crawler.snapshot import SCREENSHOT_FILES
from audytor.db import (
    Podstrona,
    Skan,
    StatusSkanu,
    otworz_baze,
    podsumowanie_witryny,
    wynik_deklaracji_dict,
    wynik_fokusu_dict,
    wynik_podstrony,
)
from audytor.ustawienia import Ustawienia

from .schematy import NowySkan, PodstronaOut, SkanOut, WynikiSkanu, Zdrowie

log = logging.getLogger(__name__)

Kolejka = Callable[[int], None]            # wysyła skan o danym id do workera
SprawdzKolejke = Callable[[], bool]        # True, gdy broker (Redis) odpowiada


def _sesja(request: Request) -> Iterator[Session]:
    with request.app.state.sesje() as s:
        yield s


# Na poziomie modułu (nie w create_app), bo FastAPI rozwiązuje adnotacje przy `from __future__ import annotations`.
SesjaDep = Annotated[Session, Depends(_sesja)]


def _pobierz_skan(s: Session, skan_id: int) -> Skan:
    skan = s.get(Skan, skan_id)
    if skan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Nie ma skanu #{skan_id}")
    return skan


def _pobierz_podstrone(s: Session, skan_id: int, podstrona_id: int) -> Podstrona:
    podstrona = s.get(Podstrona, podstrona_id)
    if podstrona is None or podstrona.skan_id != skan_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Nie ma podstrony #{podstrona_id} w skanie #{skan_id}")
    return podstrona


def _plik_w_migawce(ustawienia: Ustawienia, podstrona: Podstrona, nazwy: Iterable[str | None]) -> Path | None:
    """Pierwszy istniejący plik z `nazwy` w folderze migawki podstrony (None – brak).

    Nazwy folderu i pliku pochodzą z bazy, ale i tak nie pozwalamy wyjść poza folder wyników (`..`, `/`).
    """
    if not podstrona.migawka or Path(podstrona.migawka).name != podstrona.migawka:
        return None
    baza = (ustawienia.wyniki_dir / f"skan-{podstrona.skan_id}").resolve()
    folder = (baza / podstrona.migawka).resolve()
    if folder.parent != baza:
        return None
    for nazwa in nazwy:
        if nazwa and Path(nazwa).name == nazwa and (folder / nazwa).is_file():
            return folder / nazwa
    return None


def _zrzut(ustawienia: Ustawienia, podstrona: Podstrona) -> Path | None:
    return _plik_w_migawce(ustawienia, podstrona, SCREENSHOT_FILES.values())


def _mapa_fokusu(ustawienia: Ustawienia, podstrona: Podstrona) -> Path | None:
    mapa = podstrona.fokus.mapa if podstrona.fokus is not None else None
    return _plik_w_migawce(ustawienia, podstrona, [mapa])


def _sciezka_zrzutu(ustawienia: Ustawienia, p: Podstrona) -> str | None:
    return f"/skany/{p.skan_id}/podstrony/{p.id}/zrzut" if _zrzut(ustawienia, p) else None


def _sciezka_mapy(ustawienia: Ustawienia, p: Podstrona) -> str | None:
    return f"/skany/{p.skan_id}/podstrony/{p.id}/mapa-fokusu" if _mapa_fokusu(ustawienia, p) else None


def _wyniki(ustawienia: Ustawienia, skan: Skan) -> WynikiSkanu:
    podstrony = []
    for p in skan.podstrony:
        if p.sprawdzono is None:      # odkryta, jeszcze nie sprawdzona (kolejka) – w /podstrony ze statusem
            continue
        dane = wynik_podstrony(p).to_dict()
        dane.update(id=p.id, fokus=wynik_fokusu_dict(p), zrzut=_sciezka_zrzutu(ustawienia, p))
        podstrony.append(dane)
    # Podsumowanie jest zapisywane raz na końcu skanu; w trakcie (i dla starych skanów) – liczone na bieżąco.
    return WynikiSkanu(skan=SkanOut.z_bazy(skan), podstrony=podstrony, deklaracja=wynik_deklaracji_dict(skan),
                       podsumowanie=skan.podsumowanie or podsumowanie_witryny(skan))


def _kolejka_celery(ustawienia: Ustawienia) -> tuple[Kolejka, SprawdzKolejke]:
    import redis

    from audytor.worker.celery_app import ZADANIE_SKANU, utworz_celery

    celery = utworz_celery(ustawienia)

    def wyslij(skan_id: int) -> None:
        celery.send_task(ZADANIE_SKANU, args=[skan_id])

    def sprawdz() -> bool:
        try:
            return bool(redis.Redis.from_url(ustawienia.redis_url, socket_connect_timeout=1, socket_timeout=1).ping())
        except redis.RedisError:
            return False

    return wyslij, sprawdz


def create_app(
    ustawienia: Ustawienia | None = None,
    sesje: sessionmaker[Session] | None = None,
    kolejka: Kolejka | None = None,
    sprawdz_kolejke: SprawdzKolejke | None = None,
) -> FastAPI:
    """Tworzy aplikację. Parametry pozwalają w testach podmienić bazę i kolejkę."""
    ustawienia = ustawienia or Ustawienia.ze_srodowiska()
    if sesje is None:
        sesje = otworz_baze(ustawienia.db_url, utworz=False)   # tabele tworzy: alembic upgrade head
    if kolejka is None or sprawdz_kolejke is None:
        domyslna, domyslne_sprawdzenie = _kolejka_celery(ustawienia)
        kolejka = kolejka or domyslna
        sprawdz_kolejke = sprawdz_kolejke or domyslne_sprawdzenie

    app = FastAPI(
        title="Polski audytor WCAG – API",
        version=__version__,
        description="Zlecanie skanów dostępności (WCAG 2.1 AA) i pobieranie wyników.",
    )
    app.state.ustawienia = ustawienia
    app.state.sesje = sesje
    app.state.kolejka = kolejka
    app.state.sprawdz_kolejke = sprawdz_kolejke

    @app.get("/health", response_model=Zdrowie, tags=["usługa"],
             responses={503: {"model": Zdrowie, "description": "Baza lub kolejka niedostępna"}})
    def health(request: Request, s: SesjaDep):
        """Stan usługi: API, baza danych (z tabelami) i broker kolejki."""
        try:
            s.execute(text("SELECT 1 FROM skan LIMIT 1"))
            baza = "ok"
        except (ProgrammingError, OperationalError) as exc:
            komunikat = str(exc.orig).lower()
            brak_tabeli = "no such table" in komunikat or "does not exist" in komunikat
            baza = "brak tabel – uruchom: alembic upgrade head" if brak_tabeli else "niedostepna"
        except DBAPIError:
            baza = "niedostepna"
        kolejka_ok = request.app.state.sprawdz_kolejke()
        wynik = Zdrowie(
            status="ok" if baza == "ok" and kolejka_ok else "blad",
            wersja=__version__,
            baza=baza,
            kolejka="ok" if kolejka_ok else "niedostepna",
        )
        kod = status.HTTP_200_OK if wynik.status == "ok" else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(wynik.model_dump(), status_code=kod)

    @app.post("/skany", response_model=SkanOut, status_code=status.HTTP_202_ACCEPTED, tags=["skany"],
              responses={503: {"description": "Nie udało się dodać skanu do kolejki"}})
    def utworz_skan(dane: NowySkan, request: Request, response: Response, s: SesjaDep):
        """Zleca skan strony. Skan trafia do kolejki ze statusem `oczekuje`; stan sprawdzaj przez GET."""
        skan = Skan(
            url_startowy=dane.url,
            status=StatusSkanu.OCZEKUJE,
            utworzono=datetime.now(timezone.utc),
            parametry=dane.do_parametrow(),
        )
        s.add(skan)
        s.commit()
        try:
            request.app.state.kolejka(skan.id)
        except Exception as exc:
            log.exception("Nie udało się wysłać skanu #%s do kolejki", skan.id)
            skan.status = StatusSkanu.BLAD
            skan.opis_bledu = f"Nie udało się dodać skanu do kolejki: {exc}"[:2000]
            skan.zakonczono = datetime.now(timezone.utc)
            s.commit()
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                                f"Kolejka skanów niedostępna (skan #{skan.id} oznaczony jako błąd)") from exc
        response.headers["Location"] = f"/skany/{skan.id}"
        return SkanOut.z_bazy(skan)

    @app.get("/skany", response_model=list[SkanOut], tags=["skany"])
    def lista_skanow(s: SesjaDep, limit: Annotated[int, Query(ge=1, le=200)] = 20):
        """Ostatnie skany, od najnowszego."""
        skany = s.scalars(select(Skan).order_by(Skan.id.desc()).limit(limit)).all()
        return [SkanOut.z_bazy(skan) for skan in skany]

    @app.get("/skany/{skan_id}", response_model=SkanOut, tags=["skany"],
             responses={404: {"description": "Nie ma takiego skanu"}})
    def odczytaj_skan(skan_id: int, s: SesjaDep):
        """Status skanu: `oczekuje` → `w_trakcie` → `zakonczony` albo `blad` (wtedy `opis_bledu`)."""
        return SkanOut.z_bazy(_pobierz_skan(s, skan_id))

    @app.get("/skany/{skan_id}/podstrony", response_model=list[PodstronaOut], tags=["skany"],
             responses={404: {"description": "Nie ma takiego skanu"}})
    def podstrony_skanu(skan_id: int, request: Request, s: SesjaDep):
        """Podstrony skanu w kolejności sprawdzania – także w trakcie skanu (postęp) i te z błędem."""
        ust = request.app.state.ustawienia
        skan = _pobierz_skan(s, skan_id)
        return [PodstronaOut.z_bazy(p, _sciezka_zrzutu(ust, p), _sciezka_mapy(ust, p)) for p in skan.podstrony]

    @app.get("/skany/{skan_id}/wyniki", response_model=WynikiSkanu, tags=["skany"],
             responses={404: {"description": "Nie ma takiego skanu"}})
    def wyniki_skanu(skan_id: int, request: Request, s: SesjaDep):
        """Wyniki skanu: podstrony w formacie wynik.json z wynikiem testu fokusu, deklaracja witryny.

        Lista podstron rośnie w trakcie skanu; `deklaracja` pojawia się po jego zakończeniu.
        """
        return _wyniki(request.app.state.ustawienia, _pobierz_skan(s, skan_id))

    @app.get("/skany/{skan_id}/raport.pdf", tags=["skany"], response_class=Response,
             responses={200: {"content": {"application/pdf": {}}, "description": "Raport PDF (PDF/UA-1)"},
                        404: {"description": "Nie ma takiego skanu"},
                        409: {"description": "Skan jeszcze trwa – raport po zakończeniu"},
                        503: {"description": "Generator PDF niedostępny (brak WeasyPrint / Pango)"}})
    def raport_skanu(skan_id: int, request: Request, s: SesjaDep):
        """Raport PDF z wyników skanu (te same dane co `/wyniki`) – szkielet, sprint 3."""
        skan = _pobierz_skan(s, skan_id)
        if skan.status in (StatusSkanu.OCZEKUJE, StatusSkanu.W_TRAKCIE):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Skan #{skan_id} jeszcze trwa (status {skan.status.value})")
        wyniki = _wyniki(request.app.state.ustawienia, skan).model_dump(mode="json")
        try:
            from audytor.raport import raport_pdf
            pdf = raport_pdf(wyniki)
        except (ImportError, OSError) as exc:      # brak WeasyPrint albo bibliotek Pango
            log.exception("Raport PDF niedostępny")
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Generator PDF niedostępny: {exc}") from exc
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="raport-skan-{skan_id}.pdf"'})

    @app.get("/skany/{skan_id}/podstrony/{podstrona_id}/zrzut", tags=["zrzuty"], response_class=FileResponse,
             responses={200: {"content": {"image/jpeg": {}, "image/png": {}}},
                        404: {"description": "Nie ma podstrony albo jej zrzutu"}})
    def zrzut_podstrony(skan_id: int, podstrona_id: int, request: Request, s: SesjaDep):
        """Zrzut ekranu całej podstrony z migawki (JPEG albo PNG)."""
        plik = _zrzut(request.app.state.ustawienia, _pobierz_podstrone(s, skan_id, podstrona_id))
        if plik is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Brak zrzutu ekranu tej podstrony")
        return FileResponse(plik)

    @app.get("/skany/{skan_id}/podstrony/{podstrona_id}/mapa-fokusu", tags=["zrzuty"],
             response_class=FileResponse,
             responses={200: {"content": {"image/png": {}}},
                        404: {"description": "Nie ma podstrony albo mapy fokusu"}})
    def mapa_fokusu_podstrony(skan_id: int, podstrona_id: int, request: Request, s: SesjaDep):
        """Zrzut podstrony z ponumerowaną kolejnością fokusu (gdy test fokusu zapisał mapę)."""
        plik = _mapa_fokusu(request.app.state.ustawienia, _pobierz_podstrone(s, skan_id, podstrona_id))
        if plik is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Brak mapy fokusu dla tej podstrony")
        return FileResponse(plik)

    return app
