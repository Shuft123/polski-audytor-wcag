"""Moduł deklaracji dostępności (osoba 5): wykrywanie (F17) i walidacja v2 (F18).

Publiczne API dla innych modułów:
    find_in_html(html, page_url)      – kandydaci z DOM strony głównej, bez sieci
    find_declaration(site_url, ...)   – pełne wyszukiwanie z weryfikacją a11y-*
    a11y_ids_in(html)                 – identyfikatory a11y-* na stronie deklaracji
    waliduj_deklaracje(html, url)     – walidator v2: sekcje A, B, C i D checklisty (walidacja.py)
    sprawdz_deklaracje(url, ...)      – wyszukanie + walidacja, wynik do bazy (przebieg.py, worker skanu)
    RendererFetcher(renderer)         – pobieranie przez przeglądarkę workera
    wymagania                         – checklista wymogów w wersji maszynowej
"""

from . import wymagania
from .przebieg import sprawdz_deklaracje, waliduj_wynik
from .walidacja import WynikWalidacji, waliduj_deklaracje
from .wyszukiwanie import (
    Candidate,
    DeclarationResult,
    RendererFetcher,
    a11y_ids_in,
    find_candidates,
    find_declaration,
    find_in_html,
)

__all__ = [
    "Candidate",
    "DeclarationResult",
    "RendererFetcher",
    "WynikWalidacji",
    "a11y_ids_in",
    "find_candidates",
    "find_declaration",
    "find_in_html",
    "sprawdz_deklaracje",
    "waliduj_deklaracje",
    "waliduj_wynik",
    "wymagania",
]
