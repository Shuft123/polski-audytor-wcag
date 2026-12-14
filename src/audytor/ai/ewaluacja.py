"""Ewaluacja oceny altów na zestawie testowym (JSONL) – to samo, co sekcja 6 notebooka, bez pandas.

Każda linia pliku: {"alt": str|null, "kontekst": str, "src": str, "w_linku": bool, "oczekiwany": "ok"|"blad"|
"do_weryfikacji", opcjonalnie "tekst_linku", "obraz_opis"}. Wiersze bez "oczekiwany" są pomijane
(np. jeszcze nieoznaczone alty z migawek).

    python -m audytor.ai ewaluacja tests/data/alt/alt_testy.jsonl --csv docs/wyniki/alt_wyniki_v3.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .alt import NIEOCENIONE, ocen_alt
from .klient import KlientLLM


def wczytaj_zestaw(sciezka: str | Path) -> list[dict[str, Any]]:
    wiersze = []
    for nr, linia in enumerate(Path(sciezka).read_text(encoding="utf-8").splitlines(), 1):
        if linia.strip() and not linia.lstrip().startswith("//"):
            try:
                wiersze.append(json.loads(linia))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{sciezka}:{nr}: niepoprawny JSON – {exc}") from exc
    return wiersze


def ewaluuj(przyklady: list[dict[str, Any]], klient: KlientLLM | None, liczba_prob: int = 1,
            potwierdzenia: int = 0) -> list[dict[str, Any]]:
    wyniki = []
    for p in przyklady:
        if not p.get("oczekiwany"):
            continue
        t = time.time()
        w = ocen_alt(p.get("alt"), p.get("kontekst", ""), p.get("src", ""), bool(p.get("w_linku")),
                     p.get("obraz_opis"), tekst_linku=p.get("tekst_linku"), klient=klient, liczba_prob=liczba_prob,
                     potwierdzenia=potwierdzenia)
        wyniki.append({**p, **w.to_dict(), "czas_s": round(time.time() - t, 2),
                       "trafiony": w.werdykt == p["oczekiwany"]})
    return wyniki


def podsumuj(wyniki: list[dict[str, Any]]) -> dict[str, Any]:
    ocenione = [w for w in wyniki if w["werdykt"] != NIEOCENIONE]
    ai = [w for w in ocenione if w["zrodlo"] == "ai"]
    problem_oczekiwany = [w["oczekiwany"] != "ok" for w in ocenione]
    problem_zgloszony = [w["werdykt"] != "ok" for w in ocenione]
    pary = list(zip(problem_oczekiwany, problem_zgloszony))
    return {
        "przykladow": len(wyniki),
        "ocenionych": len(ocenione),
        "nieocenionych": len(wyniki) - len(ocenione),
        "trafnosc": _udzial(ocenione),
        "trafnosc_ai": _udzial(ai),
        "sredni_czas_ai_s": round(sum(w["czas_s"] for w in ai) / len(ai), 2) if ai else None,
        "wykryte": sum(o and z for o, z in pary),
        "problemow": sum(problem_oczekiwany),
        "pominiete": sum(o and not z for o, z in pary),        # najgorszy błąd: problem znika z raportu
        "falszywe_alarmy": sum(z and not o for o, z in pary),  # dodatkowa praca audytora
        "macierz": Counter(f"{w['oczekiwany']} -> {w['werdykt']}" for w in ocenione),
        "rozklad_pewnosci_ai": Counter(round(w["pewnosc"], 1) for w in ai),
    }


def _udzial(wiersze: list[dict[str, Any]]) -> tuple[int, int] | None:
    return (sum(w["trafiony"] for w in wiersze), len(wiersze)) if wiersze else None


def _procent(para: tuple[int, int] | None) -> str:
    return f"{para[0] / para[1]:.0%} ({para[0]}/{para[1]})" if para else "–"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m audytor.ai ewaluacja",
                                     description="Trafność oceny altów na zestawie testowym JSONL.")
    parser.add_argument("zestaw", type=Path, help="plik JSONL (np. tests/data/alt/alt_testy.jsonl)")
    parser.add_argument("--bez-modelu", action="store_true", help="tylko reguły")
    parser.add_argument("--proby", type=int, default=1, help="liczba prób na przykład (pewność ze zgodności)")
    parser.add_argument("--potwierdzenia", type=int, default=0,
                        help="dodatkowe zapytania, gdy model zgłasza problem (F15; w skanie domyślnie 2)")
    parser.add_argument("--csv", type=Path, help="zapisz wyniki do CSV (separator ; i UTF-8 z BOM – dla Excela)")
    args = parser.parse_args(argv)

    klient = None
    if not args.bez_modelu:
        from .klient import KlientOpenAI

        klient = KlientOpenAI()
        print(f"Model: {klient.nazwa_modelu} @ {klient.ustawienia.url}")
    wyniki = ewaluuj(wczytaj_zestaw(args.zestaw), klient, args.proby, args.potwierdzenia)
    s = podsumuj(wyniki)

    print(f"Przykładów: {s['przykladow']}  (ocenionych {s['ocenionych']}, bez oceny {s['nieocenionych']})")
    print(f"Trafność ogółem:    {_procent(s['trafnosc'])}")
    print(f"Trafność samego AI: {_procent(s['trafnosc_ai'])}")
    if s["sredni_czas_ai_s"] is not None:
        print(f"Średni czas AI:     {s['sredni_czas_ai_s']} s")
    print(f"Wykryte problemy:   {s['wykryte']}/{s['problemow']}   Pominięte: {s['pominiete']}   "
          f"Fałszywe alarmy: {s['falszywe_alarmy']}")
    print("Oczekiwany -> werdykt:", dict(s["macierz"]))
    if s["rozklad_pewnosci_ai"]:
        print("Rozkład pewności AI:", dict(sorted(s["rozklad_pewnosci_ai"].items())))
    pomylki = [w for w in wyniki if not w["trafiony"] and w["werdykt"] != NIEOCENIONE]
    if pomylki:
        print("\nPOMYŁKI:")
        for w in pomylki:
            print(f"- {w.get('alt')!r}: oczekiwany={w['oczekiwany']}, werdykt={w['werdykt']}, "
                  f"kat={w['kategoria']}, źródło={w['zrodlo']}\n  -> {w['uzasadnienie']}")

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        pola = ["alt", "kontekst", "src", "w_linku", "oczekiwany", "werdykt", "kategoria", "pewnosc",
                "zrodlo", "model", "czas_s", "trafiony", "uzasadnienie"]
        with args.csv.open("w", encoding="utf-8-sig", newline="") as f:
            zapis = csv.DictWriter(f, fieldnames=pola, delimiter=";", extrasaction="ignore")
            zapis.writeheader()
            for w in wyniki:
                zapis.writerow({**w, "alt": "(brak atrybutu)" if w.get("alt") is None else w["alt"]})
        print(f"\nZapisano: {args.csv}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
