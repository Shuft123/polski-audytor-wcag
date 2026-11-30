"""Krok: deklaracja dostępności witryny w przebiegu skanu (osoba 5, F17 + walidator F18 v1).

Krok skanu – raz, po wszystkich podstronach (deklaracja dotyczy całej witryny). Moduł:
`audytor.deklaracja.sprawdz_deklaracje` – wyszukanie na DOM strony startowej z migawki, weryfikacja
kandydatów (przeglądarka skanu jako zapasowa – SSL, blokady botów), walidacja sekcji B i C checklisty.
Worker zapisuje `ctx.deklaracja` w tabeli `wynik_deklaracji`.

- Błąd albo brak czasu nie psuje skanu: zapisujemy wtedy stan `blad_sprawdzenia` z powodem
  (`audytor.deklaracja.przebieg.wynik_bledu`) – w raporcie widać, że deklaracji nie sprawdzono, a nie że jej nie ma.
- Bez `ZAPAS_DEKLARACJI_S` sekund budżetu skanu nie zaczynamy (kilka zapytań z pauzami).
- Wyłączenie dla jednego skanu: `parametry["pomin_kroki"] = ["deklaracja"]` albo `parametry["deklaracja"] = false`.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from celery.exceptions import SoftTimeLimitExceeded

from audytor.crawler.snapshot import DOM_FILE
from audytor.deklaracja import RendererFetcher, sprawdz_deklaracje
from audytor.deklaracja.przebieg import wynik_bledu

from . import KontekstSkanu, KrokSkanu

log = logging.getLogger(__name__)

# Deklaracja to kilka zapytań (kandydaci, typowe adresy) z pauzami – bez tylu sekund budżetu jej nie zaczynamy.
ZAPAS_DEKLARACJI_S = 90


def _dom_startowej(ctx: KontekstSkanu) -> str | None:
    """DOM strony startowej z migawki (None – deklaracja pobierze stronę sama)."""
    if ctx.folder_startowej is None:
        return None
    try:
        return (ctx.folder_startowej / DOM_FILE).read_text(encoding="utf-8")
    except OSError:
        return None


def sprawdz_deklaracje_witryny(ctx: KontekstSkanu) -> None:
    if (ctx.parametry or {}).get("deklaracja", True) is False:
        return
    # Po przekierowaniu – adres końcowy strony startowej (od niego liczą się linki w DOM).
    url = ctx.startowa.url if ctx.startowa is not None else ctx.url_startowy
    pozostalo = ctx.pozostalo_s()
    if pozostalo < ZAPAS_DEKLARACJI_S:
        ctx.deklaracja = wynik_bledu(url, f"pominięto – zostało {max(pozostalo, 0):.0f} s czasu skanu")
        return
    ctx.czekaj(url)
    try:
        ctx.deklaracja = sprawdz_deklaracje(
            url,
            html=_dom_startowej(ctx),
            delay=ctx.ustawienia.opoznienie_s,
            # Przeglądarka skanu (z limitem tempa) jako zapasowe pobieranie.
            browser=RendererFetcher(SimpleNamespace(open=ctx.otworz)),
        )
    except SoftTimeLimitExceeded:
        # Do twardego limitu Celery zostaje chwila – wystarczy, żeby zapisać skan jako zakończony.
        log.warning("Deklaracja %s przerwana – miękki limit czasu zadania", url)
        ctx.deklaracja = wynik_bledu(url, "przekroczony limit czasu zadania")
    except Exception as exc:
        log.exception("Sprawdzanie deklaracji %s nieudane", url)
        ctx.deklaracja = wynik_bledu(url, str(exc).strip() or type(exc).__name__)


KROK = KrokSkanu(nazwa="deklaracja", funkcja=sprawdz_deklaracje_witryny)
