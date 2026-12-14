"""Krok: test widoczności fokusu w przebiegu skanu (osoba 4, F8, WCAG 2.4.7 i 2.1.2).

Strona jest otwierana na nowo (axe-core i migawka już ją zamknęły), we wspólnej przeglądarce skanu
i z tym samym limitem tempa. Moduł testu: `audytor.fokus` (docs/ai-wizja-fokus.md).

Zakres i limit kroków:
- **strona startowa** – zawsze, wszystkie elementy po kolei;
- **podstrony o innym szablonie** (sprint 3) – w trybie „witryna” do `FOKUS_PODSTRON_WITRYNA` stron razem ze
  startową; `parametry["fokus_max_podstron"]` zmienia tę liczbę w każdym trybie (1 = tylko startowa, jak
  w sprincie 2, i tak zostaje domyślnie dla listy podstron). Podstrona o szablonie już zbadanym jest pomijana,
  a na nowej pomijane są elementy znane z poprzednich (menu, stopka) – `audytor.fokus.witryna`;
- limit naciśnięć Tab: `parametry["fokus_max_krokow"]` (domyślnie `LIMIT_KROKOW`, maks. `MAX_LIMIT_KROKOW`),
  dodatkowo przycinany do czasu, który został ze skanu; gdy zostało za mało na `MIN_KROKOW` – krok
  jest pomijany z ostrzeżeniem.

Wynik:
- `ctx.fokus` (`WynikFokusu.to_dict()`) – worker zapisuje go w tabeli `wynik_fokusu` (z problemami),
- problemy fokusu trafiają też do `wynik.json` podstrony (`ctx.dodaj_problemy`, bez duplikatów w bazie),
- pliki w folderze migawki: `mapa-fokusu.jpg` (kolejność Tab, kolor = werdykt) i `fokus/NN_porownanie.png`
  tylko dla elementów z problemem (ścieżki w `kroki[].plik_porownania` – względem folderu podstrony),
- `fokus-witryna.json` w folderze skanu – zbadane szablony i elementy, wspólne dla paczek jednego skanu.
"""

from __future__ import annotations

import logging
from typing import Any

from audytor.fokus import mapa_fokusu, przejdz_tabem
from audytor.fokus.witryna import StanWitryny, podpis_szablonu

from . import KontekstPodstrony, KrokPodstrony

log = logging.getLogger(__name__)

LIMIT_KROKOW = 40          # domyślna liczba naciśnięć Tab na stronę
MAX_LIMIT_KROKOW = 200     # górna granica dla parametru z API
MIN_KROKOW = 5             # mniej nie ma sensu – krok pomijany
SEKUNDY_NA_KROK = 1.0      # zmierzone w sprincie 1: ~0,9 s na element (2 zrzuty + pauzy)
NARZUT_S = 20.0            # ponowne wczytanie strony (~8 s), baner cookies, mapa fokusu
FOLDER_ZRZUTOW = "fokus"
PLIK_MAPY = "mapa-fokusu.jpg"
FOKUS_PODSTRON_WITRYNA = 4     # strona startowa i do 3 podstron o innym szablonie
MAX_FOKUS_PODSTRON = 20
# Podstrony: do 400 szybkich Tabów po znanym menu (~15 s) i czas zostawiany kolejnym podstronom skanu.
ZAPAS_PODSTRONY_S = 75.0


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


def max_podstron(parametry: dict[str, Any]) -> int:
    """Ile stron skanu (razem ze startową) może przejść test fokusu."""
    domyslnie = FOKUS_PODSTRON_WITRYNA if parametry.get("tryb") == "witryna" else 1
    try:
        zadane = int(parametry.get("fokus_max_podstron", domyslnie))
    except (TypeError, ValueError):
        zadane = domyslnie
    return max(1, min(zadane, MAX_FOKUS_PODSTRON))


def test_fokusu(ctx: KontekstPodstrony) -> None:
    """Strona startowa albo podstrona o nowym szablonie – wynik w `ctx.fokus`, problemy także w `wynik.json`."""
    ile_stron = max_podstron(ctx.parametry)
    if not ctx.jest_startowa and (ile_stron == 1 or ctx.folder is None or (ctx.wynik.http_status or 200) >= 400):
        return        # strona błędu (404, 500) to nie szablon witryny – zająłaby miejsce prawdziwej podstronie

    stan, podpis = StanWitryny(), set()
    if ctx.folder is not None and ile_stron > 1:
        stan = StanWitryny.wczytaj(ctx.folder.parent, bez_url=ctx.url)
        podpis = podpis_szablonu((ctx.folder / "dom.html").read_text(encoding="utf-8"))
        if not ctx.jest_startowa:
            if len(stan.strony) >= ile_stron:
                return
            if (znana := stan.podobna(podpis)) is not None:
                log.info("Skan #%s, %s: fokus pominięty – szablon jak %s (%.2f)", ctx.skan_id, ctx.url, *znana)
                return

    limit = limit_krokow(ctx.parametry, ctx.pozostalo_s() - (0 if ctx.jest_startowa else ZAPAS_PODSTRONY_S))
    if limit == 0:
        ctx.wynik.ostrzezenia.append("Test fokusu pominięty – za mało czasu skanu")
        return

    folder_zrzutow = ctx.folder / FOLDER_ZRZUTOW if ctx.folder is not None else None
    with ctx.otworz(ctx.url) as opened:
        wynik = przejdz_tabem(opened.page, url=opened.final_url, max_krokow=limit,
                              folder_zrzutow=folder_zrzutow, tylko_problemy=True,
                              znane=None if ctx.jest_startowa else stan)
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

    if ctx.folder is not None and ile_stron > 1:
        if ctx.jest_startowa:            # startowa bada wszystko, więc jej elementy dopisujemy dopiero teraz
            for krok in wynik.kroki:
                if krok.klucz:
                    stan.dodaj_element(krok.klucz, krok.rodzaj, krok.werdykt)
        stan.dodaj_strone(ctx.url, podpis)
        stan.zapisz(ctx.folder.parent)


KROK = KrokPodstrony(nazwa="fokus", funkcja=test_fokusu)
