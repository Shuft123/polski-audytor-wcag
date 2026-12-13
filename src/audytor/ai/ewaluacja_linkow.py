"""Ewaluacja oceny celu linku (F10) na zestawie testowym JSONL.

Każda linia: {"nazwa": str, "kontekst": str, "naglowek": str, "href": str, "oczekiwany": "ok"|"blad"|"do_weryfikacji"}.

    python -m audytor.ai ewaluacja-linkow tests/data/linki/linki_testy.jsonl --csv docs/wyniki/linki_wyniki.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path
from typing import Any

from .ewaluacja import _procent, podsumuj, wczytaj_zestaw
from .klient import KlientLLM
from .linki import ocen_link


def ewaluuj_linki(przyklady: list[dict[str, Any]], klient: KlientLLM | None,
                  potwierdzenia: int = 0) -> list[dict[str, Any]]:
    wyniki = []
    for p in przyklady:
        if not p.get("oczekiwany"):
            continue
        t = time.time()
        w = ocen_link(p["nazwa"], p.get("kontekst", ""), p.get("naglowek", ""), p.get("href", ""),
                      klient=klient, potwierdzenia=potwierdzenia)
        wyniki.append({**p, **w.to_dict(), "czas_s": round(time.time() - t, 2),
                       "trafiony": w.werdykt == p["oczekiwany"]})
    return wyniki


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m audytor.ai ewaluacja-linkow",
                                     description="Trafność oceny celu linku (F10) na zestawie JSONL.")
    parser.add_argument("zestaw", type=Path, help="plik JSONL (np. tests/data/linki/linki_testy.jsonl)")
    parser.add_argument("--bez-modelu", action="store_true", help="tylko reguły")
    parser.add_argument("--potwierdzenia", type=int, default=0, help="dodatkowe zapytania przy zgłoszonym problemie")
    parser.add_argument("--csv", type=Path, help="zapisz wyniki do CSV (separator ;, UTF-8 z BOM)")
    args = parser.parse_args(argv)

    klient = None
    if not args.bez_modelu:
        from .klient import KlientOpenAI

        klient = KlientOpenAI()
        print(f"Model: {klient.nazwa_modelu} @ {klient.ustawienia.url}")
    wyniki = ewaluuj_linki(wczytaj_zestaw(args.zestaw), klient, args.potwierdzenia)
    s = podsumuj(wyniki)
    print(f"Przykładów: {s['przykladow']}  (ocenionych {s['ocenionych']}, bez oceny {s['nieocenionych']})")
    print(f"Trafność ogółem:    {_procent(s['trafnosc'])}")
    print(f"Trafność samego AI: {_procent(s['trafnosc_ai'])}")
    if s["sredni_czas_ai_s"] is not None:
        print(f"Średni czas AI:     {s['sredni_czas_ai_s']} s")
    print(f"Wykryte problemy:   {s['wykryte']}/{s['problemow']}   Pominięte: {s['pominiete']}   "
          f"Fałszywe alarmy: {s['falszywe_alarmy']}")
    print("Oczekiwany -> werdykt:", dict(s["macierz"]))
    pomylki = [w for w in wyniki if not w["trafiony"] and w["werdykt"] != "nieocenione"]
    if pomylki:
        print("\nPOMYŁKI:")
        for w in pomylki:
            print(f"- {w['nazwa']!r} ({w.get('kontekst', '')[:60]!r}): oczekiwany={w['oczekiwany']}, "
                  f"werdykt={w['werdykt']}, kat={w['kategoria']}, źródło={w['zrodlo']}\n  -> {w['uzasadnienie']}")
    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        pola = ["nazwa", "kontekst", "naglowek", "href", "oczekiwany", "werdykt", "kategoria", "pewnosc", "zrodlo",
                "model", "czas_s", "trafiony", "uzasadnienie"]
        with args.csv.open("w", encoding="utf-8-sig", newline="") as f:
            zapis = csv.DictWriter(f, fieldnames=pola, delimiter=";", extrasaction="ignore")
            zapis.writeheader()
            zapis.writerows(wyniki)
        print(f"\nZapisano: {args.csv}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
