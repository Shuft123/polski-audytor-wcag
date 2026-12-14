"""Pomiar czasu i kosztu kroków AI i fokusu na podstronę (osoba 4, sprint 3).

Uruchamia prawdziwy skan workera (bez Celery i Redisa, baza SQLite w folderze wyników) dla podanych adresów jednej
witryny i mierzy każdy krok. Drugi przebieg tego samego skanu pokazuje, ile daje cache ocen AI.

    $env:AUDYTOR_AI_URL = $env:AUDYTOR_WIZJA_URL = "http://100.x.y.z:11434/v1"      # wspólny serwer modeli
    python scripts/pomiar_skanu.py https://www.wasilkow.pl/ https://www.wasilkow.pl/deklaracja-dostepnosci

Wynik: wyniki/pomiar-skanu/ (migawki, baza, cache) i tabela na ekranie. Wymaga: pip install -e ".[ai]"
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from audytor.db import Skan, StatusSkanu, otworz_baze, wynik_fokusu_dict
from audytor.ustawienia import Ustawienia
from audytor.worker.kroki import KrokPodstrony, Kroki, domyslne_kroki
from audytor.worker.kroki.opisy import PLIK_OPISOW
from audytor.worker.zadania import wykonaj_skan

WYJSCIE = Path("wyniki/pomiar-skanu")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("adresy", nargs="+", help="strona startowa i podstrony tej samej witryny")
    p.add_argument("--przebiegi", type=int, default=2)
    p.add_argument("--budzet", type=float, default=3600, help="budżet skanu w sekundach (worker: 480)")
    p.add_argument("--bez-fokusu", action="store_true")
    a = p.parse_args()

    WYJSCIE.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("AUDYTOR_AI_CACHE", str(WYJSCIE / "ai-cache.sqlite"))
    ust = replace(Ustawienia.ze_srodowiska(), db_url=f"sqlite:///{WYJSCIE / 'audytor.db'}", wyniki_dir=WYJSCIE)
    sesje = otworz_baze(ust.db_url)
    parametry = {"tryb": "witryna", "podstrony": a.adresy[1:], "alt_model": True, "alt_wizja": True}
    if a.bez_fokusu:
        parametry["pomin_kroki"] = ["fokus"]

    for przebieg in range(1, a.przebiegi + 1):
        czasy: dict[str, dict[str, float]] = defaultdict(dict)

        def mierzony(krok: KrokPodstrony, czasy=czasy) -> KrokPodstrony:
            def funkcja(ctx):
                start = time.monotonic()
                try:
                    krok.funkcja(ctx)
                finally:
                    czasy[ctx.url][krok.nazwa] = time.monotonic() - start
            return replace(krok, funkcja=funkcja)

        with sesje() as sesja:
            skan = Skan(url_startowy=a.adresy[0], status=StatusSkanu.OCZEKUJE, utworzono=datetime.now(timezone.utc),
                        parametry=parametry)
            sesja.add(skan)
            sesja.commit()
            skan_id = skan.id
        start = time.monotonic()
        wykonaj_skan(sesje, skan_id, ust, budzet_s=a.budzet,
                     kroki=Kroki(podstrony=tuple(mierzony(k) for k in domyslne_kroki().podstrony)))
        print(f"\nPrzebieg {przebieg}: {time.monotonic() - start:.0f} s na {len(a.adresy)} podstron")
        print(f"{'podstrona':<42} {'alt':>6} {'linki':>6} {'fokus':>6}  model wizyjny | fokus (nowe/pominięte)")
        with sesje() as sesja:
            for podstrona in sesja.get(Skan, skan_id).podstrony:
                if podstrona.blad:
                    print(f"{podstrona.url[-42:]:<42} BŁĄD: {podstrona.blad[:80]}")
                    continue
                plik = WYJSCIE / f"skan-{skan_id}" / podstrona.migawka / PLIK_OPISOW
                wizja = json.loads(plik.read_text(encoding="utf-8")) if plik.is_file() else None
                m = wizja["pomiar"] if wizja else {}
                c = czasy[podstrona.url]
                f = (wynik_fokusu_dict(podstrona) or {}).get("podsumowanie")
                kroki = " ".join(f"{c.get(k, 0):5.1f}s" for k in ("alt", "linki", "fokus"))
                print(f"{podstrona.url[-42:]:<42} {kroki}"
                      + (f"  {len(wizja['obrazy'])} obrazów, {m['zapytania']} zapytań, {m['z_cache']} z cache, "
                         f"{m['czas_s']} s, {m['tokeny_wejscie'] + m['tokeny_wyjscie']} tokenów" if wizja else "  –")
                      + (f" | {f['kroki']}/{f.get('pominiete_znane', 0)}" if f else " | –"))
                for o in podstrona.ostrzezenia:
                    if "altów" in o or "fokus" in o.lower():
                        print(f"    {o}")


if __name__ == "__main__":
    main()
