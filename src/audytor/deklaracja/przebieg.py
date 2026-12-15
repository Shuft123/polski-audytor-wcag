"""Deklaracja dostępności w przebiegu skanu (F17 + F18 v2): wyszukanie, a potem walidacja.

    wynik = sprawdz_deklaracje("https://www.wasilkow.pl/", html=dom_strony_glownej, browser=RendererFetcher(r))
    zapisz_wynik_deklaracji(sesja, skan, wynik)      # audytor.db – tabela wynik_deklaracji

Wynik to `DeclarationResult.to_dict()` z dodatkowym polem `walidacja`:
- `walidacja` – słownik `WynikWalidacji.to_dict()`, gdy jest co oceniać:
  - deklaracja ze stanem `zweryfikowana` (identyfikatory a11y-* albo formuła wstępu),
  - deklaracja w pliku PDF/DOC (stan `dokument`) – wynik A3 „niezgodna”,
  - strona bez a11y-* (stan `bez_a11y`) podmiotu publicznego – deklaracja niezgodna z warunkami technicznymi,
- `{"wykonano": false, "powod": "..."}` – gdy walidacji nie ma sensu robić (brak deklaracji, informacja
  o dostępności sklepu wg ustawy z 2024 r. – PAD, brak pobranej strony),
- None – tryb bez sieci (`verify=False`).

`walidacja["rodzaj_podmiotu"]`: `publiczny` | `prywatny` | `nieznany` – z treści strony deklaracji i adresu
witryny (checklista, sekcja F). Deklaracja na innej domenie niż witryna (np. w BIP) dostaje ostrzeżenie, a walidator
sprawdza, czy dotyczy sprawdzanej strony (A6).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from audytor.crawler.links import site_host

from .walidacja import (
    BLAD,
    NIE_DOTYCZY,
    OK,
    OSTRZEZENIE,
    STRUKTURA_DOKUMENT,
    Sprawdzenie,
    dopisz_sprawdzenie,
    waliduj_deklaracje,
)
from .wyszukiwanie import (
    STATUS_DOCUMENT,
    STATUS_NO_A11Y,
    STATUS_NONE,
    STATUS_VERIFIED,
    DeclarationResult,
    Fetcher,
    fetch_html,
    find_declaration,
    normalize_text,
)

# Stan wyniku, gdy samo sprawdzanie się wywróciło (błąd programu, nie brak deklaracji).
STATUS_ERROR = "blad_sprawdzenia"

POWOD_PAD = ("Strona bez identyfikatorów a11y-* – u podmiotu prywatnego to informacja wg ustawy z 2024 r. (PAD), "
             "której walidator nie ocenia według warunków dla podmiotów publicznych (checklista, sekcja F). "
             "U podmiotu publicznego oznacza deklarację niezgodną z warunkami technicznymi.")


PUBLICZNY = "publiczny"
PRYWATNY = "prywatny"
NIEZNANY = "nieznany"

# Ustawa z 2024 r. (PAD) – informacja o dostępności podmiotu gospodarczego (sklepu).
_ZNACZNIKI_PAD = re.compile(r"26 kwietnia 2024|spelniania wymagan dostepnosci niektorych produktow")
# Ustawa z 2019 r. i typowe nazwy podmiotów publicznych.
_ZNACZNIKI_PUBLICZNE = re.compile(
    r"4 kwietnia 2019|podmiot\w* publiczn|biuletyn\w* informacji publicznej|urzad\w* (gminy|miejski|miasta)"
    r"|starostw|zobowiazuje sie zapewnic dostepnosc"
)
_HOSTY_PUBLICZNE = re.compile(r"(^|\.)(gov|edu)\.pl$|(^|[.-])(bip|gmina|powiat|starostwo|ug|um|umig)([.-]|$)")


def rodzaj_podmiotu(html: str | None, adres_witryny: str | None) -> str:
    """Podmiot publiczny (ustawa z 2019 r.) czy prywatny (PAD) – po treści strony deklaracji i adresie."""
    tekst = normalize_text(re.sub(r"<[^>]+>", " ", html or ""))
    if _ZNACZNIKI_PAD.search(tekst):
        return PRYWATNY
    if _ZNACZNIKI_PUBLICZNE.search(tekst) or _HOSTY_PUBLICZNE.search(site_host(adres_witryny or "")):
        return PUBLICZNY
    return NIEZNANY


def waliduj_wynik(wynik: DeclarationResult, dzis: date | None = None) -> dict[str, Any] | None:
    """Pole `walidacja` dla wyniku wyszukiwania (patrz opis modułu)."""
    walidacja = _walidacja(wynik, dzis)
    if walidacja is not None and wynik.found:
        walidacja["rodzaj_podmiotu"] = rodzaj_podmiotu(wynik.declaration_html, wynik.site_url)
    return walidacja


def _walidacja(wynik: DeclarationResult, dzis: date | None) -> dict[str, Any] | None:
    if wynik.status == STATUS_VERIFIED:
        html = wynik.declaration_html
        if html is None:
            return {"wykonano": False, "powod": "Strona deklaracji nie została pobrana."}
        return waliduj_deklaracje(html, wynik.declaration_url, dzis=dzis, adres_witryny=wynik.site_url).to_dict()
    if wynik.status == STATUS_DOCUMENT:
        return waliduj_deklaracje("", wynik.declaration_url, dzis=dzis, dokument=True).to_dict()
    if wynik.status == STATUS_NO_A11Y:
        html = wynik.declaration_html
        if html is not None and rodzaj_podmiotu(html, wynik.site_url) == PUBLICZNY:
            return waliduj_deklaracje(html, wynik.declaration_url, dzis=dzis,
                                      adres_witryny=wynik.site_url).to_dict()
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
    if wynik.found and wynik.declaration_url and site_host(wynik.declaration_url) != site_host(wynik.site_url):
        dane["warnings"].append(
            f"Deklaracja opublikowana na innej domenie ({site_host(wynik.declaration_url)}, np. w BIP) – "
            "walidator sprawdza, czy dotyczy tej strony (A6).")
    return dane


def wynik_bledu(url: str, opis: str) -> dict[str, Any]:
    """Wynik do zapisu, gdy sprawdzanie deklaracji zgłosiło wyjątek – skan idzie dalej."""
    return {
        "site_url": url, "found": False, "declaration_url": None, "method": "brak", "confidence": 0.0,
        "verified": False, "a11y_ids": [], "missing_required_ids": [], "candidates": [],
        "warnings": [f"Nie udało się sprawdzić deklaracji: {opis}"], "status": STATUS_ERROR, "walidacja": None,
    }


# --- A4: dostępność samej strony deklaracji (wynik axe-core z kroku skanu) ------------------------
WYMOG_A4 = "Strona deklaracji sama jest dostępna cyfrowo (axe-core, WCAG 2.1 A i AA)"


def sprawdzenie_a4(problemy: list | None, zrodlo: str = "", powod: str = "") -> Sprawdzenie:
    """A4 z problemów axe-core strony deklaracji (`Problem` albo słowniki z `to_dict()`).

    `problemy` None – audytu nie było (`powod` mówi dlaczego): wynik `nie_dotyczy` albo `ostrzezenie`,
    gdy `powod` zaczyna się od „błąd”.
    """
    if problemy is None:
        wynik = OSTRZEZENIE if powod.lower().startswith("błąd") else NIE_DOTYCZY
        return Sprawdzenie("A4", "A", WYMOG_A4, wynik, powod)
    naruszenia = []
    for p in problemy:
        dane = p if isinstance(p, dict) else p.to_dict()
        if dane.get("zrodlo") == "axe" and dane.get("status") == "blad":
            naruszenia.append(dane)
    dopisek = f" ({zrodlo})" if zrodlo else ""
    if not naruszenia:
        return Sprawdzenie("A4", "A", WYMOG_A4, OK, f"Bez naruszeń axe-core{dopisek}.")
    reguly = sorted({d.get("regula", "?") for d in naruszenia})
    lista = ", ".join(reguly[:8]) + (" …" if len(reguly) > 8 else "")
    return Sprawdzenie("A4", "A", WYMOG_A4, BLAD,
                       f"{len(naruszenia)} naruszeń axe-core{dopisek}; reguły: {lista}. Deklaracja musi być "
                       "dostępna nawet wtedy, gdy sama strona nie jest.")


def dopisz_a4(dane: dict[str, Any], sprawdzenie: Sprawdzenie) -> dict[str, Any]:
    """Dopisuje A4 do `dane["walidacja"]` (wynik `sprawdz_deklaracje`), gdy walidacja była wykonana."""
    if potrzebuje_a4(dane):
        dane["walidacja"] = dopisz_sprawdzenie(dane["walidacja"], sprawdzenie)
    return dane


def potrzebuje_a4(dane: dict[str, Any]) -> bool:
    """A4 ma sens dla zwalidowanej strony HTML (nie dla dokumentu PDF, braku deklaracji ani sklepu)."""
    walidacja = dane.get("walidacja")
    return (isinstance(walidacja, dict) and "sprawdzenia" in walidacja and "sprawdzono" in walidacja
            and walidacja.get("struktura") not in (None, STRUKTURA_DOKUMENT) and bool(dane.get("declaration_url")))
