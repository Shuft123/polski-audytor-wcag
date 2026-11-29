"""Deklaracja dostępności w przebiegu skanu (F17 + F18 v1): wyszukanie, a potem walidacja.

    wynik = sprawdz_deklaracje("https://www.wasilkow.pl/", html=dom_strony_glownej, browser=RendererFetcher(r))
    zapisz_wynik_deklaracji(sesja, skan, wynik)      # audytor.db – tabela wynik_deklaracji

Wynik to `DeclarationResult.to_dict()` z dodatkowym polem `walidacja`:
- słownik `WynikWalidacji.to_dict()` – gdy znaleziono deklarację podmiotu publicznego (stan `zweryfikowana`),
- `{"wykonano": false, "powod": "..."}` – gdy walidacji nie było sensu robić (brak deklaracji, informacja PAD
  sklepu, brak pobranej strony),
- None – tryb bez sieci (`verify=False`).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .walidacja import waliduj_deklaracje
from .wyszukiwanie import (
    STATUS_NO_A11Y,
    STATUS_NONE,
    STATUS_VERIFIED,
    DeclarationResult,
    Fetcher,
    fetch_html,
    find_declaration,
)

# Stan wyniku, gdy samo sprawdzanie się wywróciło (błąd programu, nie brak deklaracji).
STATUS_ERROR = "blad_sprawdzenia"

POWOD_PAD = ("Strona bez identyfikatorów a11y-* – u podmiotu prywatnego to informacja wg ustawy z 2024 r. (PAD), "
             "której walidator nie ocenia według warunków dla podmiotów publicznych (checklista, sekcja F). "
             "U podmiotu publicznego oznacza deklarację niezgodną z warunkami technicznymi.")


def waliduj_wynik(wynik: DeclarationResult, dzis: date | None = None) -> dict[str, Any] | None:
    """Pole `walidacja` dla wyniku wyszukiwania (patrz opis modułu)."""
    if wynik.status == STATUS_VERIFIED:
        html = wynik.declaration_html
        if html is None:
            return {"wykonano": False, "powod": "Strona deklaracji nie została pobrana."}
        return waliduj_deklaracje(html, wynik.declaration_url, dzis=dzis).to_dict()
    if wynik.status == STATUS_NO_A11Y:
        return {"wykonano": False, "powod": POWOD_PAD}
    if wynik.status == STATUS_NONE:
        return {"wykonano": False, "powod": "Nie znaleziono deklaracji."}
    return None


def sprawdz_deklaracje(
    url: str,
    *,
    html: str | None = None,
    delay: float = 1.0,
    respect_robots: bool = True,
    fetch: Fetcher = fetch_html,
    browser: Fetcher | None = None,
    dzis: date | None = None,
) -> dict[str, Any]:
    """Wyszukuje deklarację witryny i waliduje ją. Zwraca słownik do zapisu w bazie (`zapisz_wynik_deklaracji`)."""
    wynik = find_declaration(url, html=html, delay=delay, respect_robots=respect_robots, fetch=fetch,
                             browser=browser)
    dane = wynik.to_dict()
    dane["walidacja"] = waliduj_wynik(wynik, dzis=dzis)
    return dane


def wynik_bledu(url: str, opis: str) -> dict[str, Any]:
    """Wynik do zapisu, gdy sprawdzanie deklaracji zgłosiło wyjątek – skan idzie dalej."""
    return {
        "site_url": url, "found": False, "declaration_url": None, "method": "brak", "confidence": 0.0,
        "verified": False, "a11y_ids": [], "missing_required_ids": [], "candidates": [],
        "warnings": [f"Nie udało się sprawdzić deklaracji: {opis}"], "status": STATUS_ERROR, "walidacja": None,
    }
