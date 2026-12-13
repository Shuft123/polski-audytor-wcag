"""Moduł AI – ocena treści tekstowych (osoba 3). Sprint 2: ocena tekstu alternatywnego (F9, WCAG 1.1.1).
Sprint 3: cel linku (F10, WCAG 2.4.4 – `audytor.ai.linki`), pewność ze zgodności odpowiedzi i cache ocen
(F15 – `potwierdzenia`, `audytor.ai.cache`), krok w workerze (`audytor.worker.kroki.alt` / `linki`).

Opis, wyniki i wnioski: docs/ai-ocena-alt.md.

Publiczne API:
    ocen_alt(alt, kontekst, src, w_linku, obraz_opis, *, tekst_linku, klient, liczba_prob) -> WynikAlt
    reguly(alt, w_linku, tekst_linku) -> WynikAlt | None   – sama część bez modelu
    wyciagnij_obrazy(html) / obrazy_z_migawki(folder) -> list[ObrazNaStronie]
    alt_na_problem(wynik, url_podstrony, obraz) -> Problem | None   – wspólny format (kontrakt 2.4)
    ocen_migawke(folder, klient) -> WynikStrony                     – cała migawka
    KlientOpenAI, UstawieniaAI                                      – backend modelu (zmienne AUDYTOR_AI_*)

Bez modelu (klient=None) działa tryb „same reguły” – wyniki mają źródło "heurystyka" i działają w CI.
"""

from .alt import NIEOCENIONE, WERDYKT, WynikAlt, ocen_alt, reguly
from .klient import KlientLLM, KlientOpenAI, UstawieniaAI
from .mapowanie import REGULA_ALT, alt_na_problem, ocen_migawke
from .obrazy import ObrazNaStronie, obrazy_z_migawki, wyciagnij_obrazy

__all__ = [
    "NIEOCENIONE",
    "REGULA_ALT",
    "WERDYKT",
    "KlientLLM",
    "KlientOpenAI",
    "ObrazNaStronie",
    "UstawieniaAI",
    "WynikAlt",
    "alt_na_problem",
    "obrazy_z_migawki",
    "ocen_alt",
    "ocen_migawke",
    "reguly",
    "wyciagnij_obrazy",
]
