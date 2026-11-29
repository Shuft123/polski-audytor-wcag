"""Krok: test widoczności fokusu w przebiegu skanu (osoba 4, F8, WCAG 2.4.7 i 2.1.2).

Strona jest otwierana na nowo (axe-core i migawka już ją zamknęły), we wspólnej przeglądarce skanu
i z tym samym limitem tempa. Moduł testu: `audytor.fokus` (docs/ai-wizja-fokus.md).

Zakres i limit kroków:
- **tylko strona startowa** (`tylko_startowa=True`) – przejście Tabem trwa ok. 1 s na element, a budżet
  całego skanu to ok. 8 minut (`BUDZET_S` w zadania.py). Elementy nawigacji (menu, stopka) powtarzają się
  na podstronach, więc strona startowa pokrywa większość z nich; więcej podstron – sprint 3 (kolejka F4);
- limit naciśnięć Tab: `parametry["fokus_max_krokow"]` (domyślnie `LIMIT_KROKOW`, maks. `MAX_LIMIT_KROKOW`),
  dodatkowo przycinany do czasu, który został ze skanu; gdy zostało za mało na `MIN_KROKOW` – krok
  jest pomijany z ostrzeżeniem.

Wynik:
- `ctx.fokus` (`WynikFokusu.to_dict()`) – worker zapisuje go w tabeli `wynik_fokusu` (z problemami),
- problemy fokusu trafiają też do `wynik.json` podstrony (`ctx.dodaj_problemy`, bez duplikatów w bazie),
- pliki w folderze migawki: `mapa-fokusu.jpg` (kolejność Tab, kolor = werdykt) i `fokus/NN_porownanie.png`
  tylko dla elementów z problemem (ścieżki w `kroki[].plik_porownania` – względem folderu podstrony).
"""

from __future__ import annotations

from typing import Any

from audytor.fokus import mapa_fokusu, przejdz_tabem

from . import KontekstPodstrony, KrokPodstrony

LIMIT_KROKOW = 40          # domyślna liczba naciśnięć Tab na stronę
MAX_LIMIT_KROKOW = 200     # górna granica dla parametru z API
MIN_KROKOW = 5             # mniej nie ma sensu – krok pomijany
SEKUNDY_NA_KROK = 1.0      # zmierzone w sprincie 1: ~0,9 s na element (2 zrzuty + pauzy)
NARZUT_S = 20.0            # ponowne wczytanie strony (~8 s), baner cookies, mapa fokusu
FOLDER_ZRZUTOW = "fokus"
PLIK_MAPY = "mapa-fokusu.jpg"


def limit_krokow(parametry: dict[str, Any], pozostalo_s: float) -> int:
    """Liczba naciśnięć Tab: z parametrów skanu, przycięta do czasu, który został ze skanu.

    Zwraca 0, gdy nie ma czasu nawet na `MIN_KROKOW` (krok należy pominąć).
    """
    zadany = parametry.get("fokus_max_krokow", LIMIT_KROKOW)
    try:
        zadany = int(zadany)
    except (TypeError, ValueError):
        zadany = LIMIT_KROKOW
    zadany = max(1, min(zadany, MAX_LIMIT_KROKOW))
    na_czas = int((pozostalo_s - NARZUT_S) / SEKUNDY_NA_KROK)
    limit = min(zadany, na_czas)
    return limit if limit >= min(MIN_KROKOW, zadany) else 0


def test_fokusu(ctx: KontekstPodstrony) -> None:
    """Przejście Tabem po podstronie – wynik w `ctx.fokus`, problemy także w `wynik.json`."""
    limit = limit_krokow(ctx.parametry, ctx.pozostalo_s())
    if limit == 0:
        ctx.wynik.ostrzezenia.append("Test fokusu pominięty – za mało czasu skanu")
        return

    folder_zrzutow = ctx.folder / FOLDER_ZRZUTOW if ctx.folder is not None else None
    with ctx.otworz(ctx.url) as opened:
        wynik = przejdz_tabem(opened.page, url=opened.final_url, max_krokow=limit,
                              folder_zrzutow=folder_zrzutow, tylko_problemy=True)
        if ctx.folder is not None:
            mapa_fokusu(opened.page, wynik).save(ctx.folder / PLIK_MAPY, quality=80)
            ctx.fokus_mapa = PLIK_MAPY

    dane = wynik.to_dict()
    for krok in dane["kroki"]:
        if krok.get("plik_porownania"):
            krok["plik_porownania"] = f"{FOLDER_ZRZUTOW}/{krok['plik_porownania']}"
    ctx.fokus = dane
    ctx.fokus_limit_krokow = limit
    ctx.dodaj_problemy(dane["problemy"])


KROK = KrokPodstrony(nazwa="fokus", funkcja=test_fokusu, tylko_startowa=True)
