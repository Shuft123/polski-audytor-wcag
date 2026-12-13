"""Komenda „oceń alty”: migawka strony -> ocena altów (F9) -> wynik.json z problemami AI.

Przykłady:
    audytor-ai-alt tests/data/snapshots/wasilkow-pl --bez-modelu      # same reguły, bez GPU
    audytor-ai-alt tests/data/snapshots/wasilkow-pl                    # z modelem (AUDYTOR_AI_*)
    python -m audytor.ai ewaluacja tests/data/alt/alt_testy.jsonl      # trafność na zestawie testowym
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from audytor.wyniki import zapisz_wynik

DEFAULT_OUT = Path("wyniki-ai")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audytor-ai-alt",
        description="Ocenia teksty alternatywne obrazów z migawek (F9, WCAG 1.1.1) i zapisuje "
        "wynik.json we wspólnym formacie. Backend modelu: zmienne AUDYTOR_AI_* (docs/ai-ocena-alt.md).",
    )
    parser.add_argument("migawki", nargs="+", type=Path, metavar="FOLDER", help="foldery migawek (z dom.html)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"folder wyników (domyślnie {DEFAULT_OUT})")
    parser.add_argument("--bez-modelu", action="store_true", help="tylko reguły (źródło „heurystyka”)")
    parser.add_argument("--proby", type=int, default=1,
                        help="ile razy pytać model o każdy obraz; >1 = pewność z zgodności odpowiedzi (F15)")
    parser.add_argument("--potwierdzenia", type=int, default=0,
                        help="dodatkowe zapytania, gdy model zgłasza problem – pewność ze zgodności (F15)")
    parser.add_argument("--z-brakiem-alt", action="store_true",
                        help="zgłaszaj też brak atrybutu alt (domyślnie pomijany – zgłasza go axe-core)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from .klient import KlientOpenAI
    from .mapowanie import ocen_migawke

    klient = None if args.bez_modelu else KlientOpenAI()
    if klient is not None:
        print(f"Model: {klient.nazwa_modelu} @ {klient.ustawienia.url}")

    def postep(i: int, n: int, obraz) -> None:
        print(f"\r  obraz {i + 1}/{n}", end="", flush=True)

    kod = 0
    for folder in args.migawki:
        if not (folder / "dom.html").is_file():
            print(f"[{folder}] brak dom.html – to nie jest migawka", file=sys.stderr)
            kod = 1
            continue
        start = time.time()
        wynik = ocen_migawke(folder, klient, pomin_brak_alt=not args.z_brakiem_alt, liczba_prob=args.proby,
                             potwierdzenia=args.potwierdzenia,
                             postep=postep if klient is not None else None)
        sciezka = zapisz_wynik(wynik, args.out / folder.name)
        pods = wynik.podsumowanie()
        print("\r" + " " * 30 + "\r", end="")
        print(f"[{folder.name}] problemów: {pods['liczba_problemow']} {pods['wg_zrodla']} "
              f"({time.time() - start:.1f} s) -> {sciezka}")
        for o in wynik.ostrzezenia:
            print(f"  ! {o}")
    return kod


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
