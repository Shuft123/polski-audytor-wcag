"""Ocena tekstu alternatywnego obrazu (F9, WCAG 1.1.1 „Treść nietekstowa”). Osoba 3.

Przeniesione z notebooka `notebooks/F9_ocena_alt_colab.ipynb` (prompt v3, sprint 1).
Najpierw tanie reguły, model dostaje tylko przypadki, których reguły nie rozstrzygają.
Model **klasyfikuje typ problemu**, a werdykt wylicza kod (`WERDYKT`) – zachowanie jest powtarzalne,
a mapowanie łatwo zmienić bez ruszania promptu. Wyniki i wnioski: docs/ai-ocena-alt.md.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

from .cache import CacheOcen, klucz
from .klient import KlientLLM

KRYTERIUM = "1.1.1"
WERSJA_PROMPTU = "v3"

WERDYKT = {  # kategoria -> werdykt (decyzja w kodzie, nie w modelu)
    "ok": "ok",
    "pusty_dekoracyjny": "ok",
    "pusty_informacyjny": "blad",
    "brak_atrybutu": "blad",
    "nazwa_pliku": "blad",
    "zbyt_ogolny": "blad",
    "powtorzenie_kontekstu": "do_weryfikacji",
    "niezgodny_z_obrazem": "blad",
    "wyglad_zamiast_funkcji": "blad",
    "niepewne": "do_weryfikacji",
}
# Werdykt, gdy reguły nie rozstrzygnęły, a modelu nie ma (tryb „same reguły”). Nie tworzy problemu.
NIEOCENIONE = "nieocenione"

# Poniżej tej pewności werdykt „blad” zamienia się w „do_weryfikacji”.
PROG_PEWNOSCI = 0.6
# Temperatura przy kilku próbach (liczba_prob > 1) – musi być > 0, inaczej próby są identyczne.
TEMPERATURA_PROB = 0.7


@dataclass
class WynikAlt:
    werdykt: str            # ok | blad | do_weryfikacji | nieocenione
    kategoria: str          # klucz z WERDYKT albo "nieocenione"
    pewnosc: float          # 0..1
    uzasadnienie: str
    zrodlo: str             # "regula" | "ai"
    kryterium: str = KRYTERIUM
    model: str | None = None  # nazwa modelu, gdy ocenił model
    blad_modelu: bool = False  # model nie odpowiedział (sieć, timeout, zły JSON) – ocena nie jest ostateczna
    nieudane_proby: int = 0    # zapytania bez odpowiedzi (np. serwer padł w trakcie potwierdzeń) – nie do cache
    z_cache: bool = False      # wynik wzięty z cache – nie zużywa limitu zapytań do modelu

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Nawiasy: kopie plików typu „zdjecie (1).jpeg” (znalezione w migawce wasilkow-pl).
RE_PLIK = re.compile(r"^\s*[\w\-. ()]+\.(jpe?g|png|gif|webp|svg|bmp|avif)\s*$", re.I)
RE_TECH = re.compile(r"^\s*(img|image|dsc|pic|photo|screenshot)[\s_\-]*\d+\s*$", re.I)
WYPELNIACZE = {"zdjęcie", "zdjecie", "obrazek", "obraz", "grafika", "foto", "fotografia",
               "ikona", "image", "img", "picture", "photo", "logo", "baner", "banner"}
# Słowa opisujące WYGLĄD ikony. Reguła tylko sygnalizuje (do_weryfikacji), bo obok może być
# widoczny tekst – ostateczną ocenę zostawiamy człowiekowi.
IKONY = {"lupa", "strzałka", "strzalka", "strzałka w prawo", "strzałka w lewo", "koperta",
         "domek", "dom", "drukarka", "telefon", "słuchawka", "kosz", "plus", "minus", "krzyżyk",
         "x", "hamburger", "trzy kreski", "zębatka", "kłódka", "ludzik", "serce", "gwiazdka"}


def reguly(alt: str | None, w_linku: bool = False, tekst_linku: str | None = None) -> WynikAlt | None:
    """Ocena bez modelu. Zwraca None, gdy reguły nie rozstrzygają (wtedy decyduje model).

    `tekst_linku` – dostępna nazwa linku/przycisku BEZ tego obrazu (tekst, aria-label, title);
    None = nie wiadomo (np. przykłady z zestawu testowego).
    """
    if alt is None:
        return WynikAlt("blad", "brak_atrybutu", 1.0, "Element <img> nie ma atrybutu alt.", "regula")
    a = alt.strip()
    if a and (RE_PLIK.match(a) or RE_TECH.match(a)):
        return WynikAlt("blad", "nazwa_pliku", 0.95, f"Alt wygląda jak nazwa pliku: „{a}”.", "regula")
    if a.lower().strip(".!") in WYPELNIACZE:
        return WynikAlt("blad", "zbyt_ogolny", 0.9, f"Alt „{a}” nie opisuje treści obrazu.", "regula")
    if w_linku and a.lower().strip(".!") in IKONY:
        return WynikAlt("do_weryfikacji", "wyglad_zamiast_funkcji", 0.7,
                        f"Alt „{a}” opisuje wygląd ikony, a nie funkcję linku/przycisku.", "regula")
    if not a and w_linku and tekst_linku is not None:
        if tekst_linku.strip():
            return WynikAlt("ok", "pusty_dekoracyjny", 0.9,
                            "Pusty alt w linku, który ma własny tekst – obraz jest pomijany przez czytnik.",
                            "regula")
        return WynikAlt("blad", "pusty_informacyjny", 0.95,
                        "Obraz z pustym altem jest jedyną treścią linku/przycisku – link nie ma nazwy.", "regula")
    return None


SYSTEM = """Jesteś audytorem dostępności cyfrowej (WCAG 2.1, kryterium 1.1.1 „Treść nietekstowa”).
Oceniasz tekst alternatywny (atrybut alt) obrazu na polskiej stronie internetowej.

Wybierz DOKŁADNIE JEDNĄ kategorię:
- ok – alt zwięźle przekazuje treść obrazu albo, gdy obraz jest w linku/przycisku, jego cel lub funkcję
- pusty_dekoracyjny – alt jest pusty, a obraz jest czysto dekoracyjny (to POPRAWNE)
- pusty_informacyjny – alt jest pusty, a obraz niesie informację lub jest jedyną treścią linku/przycisku
- zbyt_ogolny – alt nic nie mówi o treści (np. „zdjęcie”, „grafika artykułu”)
- powtorzenie_kontekstu – alt powtarza tekst stojący tuż obok obrazu
- niezgodny_z_obrazem – alt nie pasuje do opisu obrazu (tylko gdy podano opis obrazu)
- wyglad_zamiast_funkcji – obraz jest w linku/przycisku, a alt NAZYWA PRZEDMIOT LUB KSZTAŁT
  narysowany na ikonie (np. „lupa”, „strzałka”, „koperta”, „symbol drukarki”), zamiast celu lub funkcji
- niepewne – brak wystarczających informacji do oceny

Pytanie kontrolne przed wyborem wyglad_zamiast_funkcji:
Czy alt nazywa rzecz, którą WIDAĆ na obrazku? Jeśli NIE – to nie jest wyglad_zamiast_funkcji.
Alt nazywający miejsce docelowe lub akcję jest poprawny, także bez czasownika, np.:
„Strona główna”, „Następny slajd”, „Urząd Gminy X – strona główna”, „Szukaj”, „Napisz do nas”.
Przykład błędu: ikona w linku do formularza kontaktowego z alt „Ikona koperty” -> wyglad_zamiast_funkcji.

Nie zgaduj, co jest na obrazie, jeśli nie podano jego opisu.
Odpowiedz WYŁĄCZNIE obiektem JSON:
{"kategoria": "...", "pewnosc": liczba 0-1, "uzasadnienie": "jedno zdanie po polsku"}"""


def zbuduj_prompt(alt: str | None, kontekst: str = "", src: str = "", w_linku: bool = False,
                  obraz_opis: str | None = None) -> str:
    """Prompt użytkownika dla jednego obrazu (bez zmian względem notebooka v3)."""
    czesci = [f'Alt: "{alt}"' if alt else "Alt: (pusty)",
              f"Plik: {src}" if src else None,
              f"Obraz jest w linku/przycisku: {'tak' if w_linku else 'nie'}",
              f"Tekst wokół obrazu: {kontekst or '(brak)'}",
              f"Opis obrazu (model wizyjny): {obraz_opis}" if obraz_opis else None]
    return "\n".join(c for c in czesci if c)


def parsuj_odpowiedz(tekst: str) -> dict[str, Any]:
    """Wyciąga JSON z odpowiedzi modelu. Nieznana kategoria -> "niepewne", pewność przycięta do 0–1."""
    m = re.search(r"\{.*\}", tekst, re.S)  # na wypadek komentarza wokół JSON-a
    d = json.loads(m.group(0) if m else tekst)
    if not isinstance(d, dict):
        raise ValueError("Odpowiedź modelu nie jest obiektem JSON")
    if d.get("kategoria") not in WERDYKT:
        d["kategoria"] = "niepewne"
    try:
        d["pewnosc"] = min(max(float(d.get("pewnosc", 0.5)), 0.0), 1.0)
    except (TypeError, ValueError):
        d["pewnosc"] = 0.5
    d["uzasadnienie"] = str(d.get("uzasadnienie") or "")
    return d


def ocen_alt(alt: str | None, kontekst: str = "", src: str = "", w_linku: bool = False,
             obraz_opis: str | None = None, *, tekst_linku: str | None = None,
             klient: KlientLLM | None = None, liczba_prob: int = 1, potwierdzenia: int = 0,
             cache: CacheOcen | None = None, tylko_cache: bool = False) -> WynikAlt | None:
    """Ocena altu jednego obrazu.

    `alt=None` – brak atrybutu (zawsze błąd); `alt=""` – pusty alt (może być poprawny).
    `klient=None` – tryb „same reguły”: przypadki nierozstrzygnięte dostają werdykt "nieocenione".

    Pewność (F15) – liczba wpisana przez model jest nieskalibrowana (zawsze 1.0), więc liczymy ją ze zgodności:
    - `potwierdzenia=K` – gdy pierwsza odpowiedź (niska temperatura) zgłasza problem, model jest pytany jeszcze
      K razy z temperaturą TEMPERATURA_PROB; kategoria = większość, pewność = odsetek zgodnych odpowiedzi.
      Obrazy ocenione jako poprawne kosztują jedno zapytanie (i tak nie tworzą problemu);
    - `liczba_prob=N` (N > 1) – eksperyment ze sprintu 2: zawsze N zapytań z temperaturą TEMPERATURA_PROB.
    `cache` – wynik modelu dla tego samego promptu i modelu jest brany z cache (`audytor.ai.cache`).
    Do cache trafiają tylko pełne oceny: bez błędu modelu i bez nieudanych potwierdzeń (inaczej zaniżona
    pewność po chwilowej awarii serwera zostałaby na stałe).
    `tylko_cache=True` – bez pytania modelu: wynik z cache albo None (limit zapytań wyczerpany w kroku skanu).
    """
    if (w := reguly(alt, w_linku, tekst_linku)):
        return w
    if klient is None:
        return WynikAlt(NIEOCENIONE, NIEOCENIONE, 0.0, "Reguły nie rozstrzygają, a model jest wyłączony.", "regula")

    prompt = zbuduj_prompt(alt, kontekst, src, w_linku, obraz_opis)
    k = klucz("alt", WERSJA_PROMPTU, klient.nazwa_modelu, prompt, liczba_prob, potwierdzenia)
    if cache is not None and (zapisany := cache.pobierz(k)) is not None:
        return WynikAlt(**{**zapisany, "z_cache": True})
    if tylko_cache:
        return None

    wynik = _ocen_modelem(alt, prompt, klient, liczba_prob, potwierdzenia)
    if cache is not None and not wynik.blad_modelu and not wynik.nieudane_proby:
        cache.zapisz(k, wynik.to_dict())
    return wynik


def _zapytaj(klient: KlientLLM, prompt: str, temperatura: float | None, ile: int,
             odpowiedzi: list[dict[str, Any]]) -> Exception | None:
    """Pyta model `ile` razy, dopisuje poprawne odpowiedzi. Zwraca ostatni błąd (albo None)."""
    ostatni_blad: Exception | None = None
    for _ in range(max(0, ile)):
        try:
            odpowiedzi.append(parsuj_odpowiedz(klient.odpowiedz(SYSTEM, prompt, temperatura)))
        except SoftTimeLimitExceeded:   # limit czasu zadania Celery – kończymy skan, a nie tylko ten obraz
            raise
        except Exception as exc:  # noqa: BLE001 – błąd sieci, timeout, zły JSON: obraz idzie do człowieka
            ostatni_blad = exc
    return ostatni_blad


def _glosuj(odpowiedzi: list[dict[str, Any]], liczba_pytan: int) -> tuple[str, float, dict[str, Any]]:
    """Kategoria większości (remis – ta z pierwszej odpowiedzi) i pewność = zgodne / wszystkie pytania."""
    licznik = Counter(o["kategoria"] for o in odpowiedzi)
    najwiecej = max(licznik.values())
    kategoria = next(o["kategoria"] for o in odpowiedzi if licznik[o["kategoria"]] == najwiecej)
    pewnosc = round(licznik[kategoria] / max(1, liczba_pytan), 3)   # nieudane próby obniżają pewność
    return kategoria, pewnosc, next(o for o in odpowiedzi if o["kategoria"] == kategoria)


def _ocen_modelem(alt: str | None, prompt: str, klient: KlientLLM, liczba_prob: int,
                  potwierdzenia: int) -> WynikAlt:
    odpowiedzi: list[dict[str, Any]] = []
    if liczba_prob > 1:
        ostatni_blad = _zapytaj(klient, prompt, TEMPERATURA_PROB, liczba_prob, odpowiedzi)
        liczba_pytan = liczba_prob
    else:
        ostatni_blad = _zapytaj(klient, prompt, None, 1, odpowiedzi)
        liczba_pytan = 1
        if odpowiedzi and potwierdzenia > 0 and WERDYKT[odpowiedzi[0]["kategoria"]] != "ok":
            _zapytaj(klient, prompt, TEMPERATURA_PROB, potwierdzenia, odpowiedzi)
            liczba_pytan += potwierdzenia
    if not odpowiedzi:
        return WynikAlt("do_weryfikacji", "niepewne", 0.0, f"Błąd modelu: {ostatni_blad}", "ai",
                        model=klient.nazwa_modelu, blad_modelu=True)

    if liczba_pytan == 1:
        d = odpowiedzi[0]
        kategoria, pewnosc = d["kategoria"], d["pewnosc"]
    else:
        kategoria, pewnosc, d = _glosuj(odpowiedzi, liczba_pytan)

    uzasadnienie = d["uzasadnienie"]
    if kategoria.startswith("pusty_") and alt and alt.strip():
        # Model twierdzi, że alt jest pusty, a nie jest (migawka wasilkow-pl: logo UE) – odpowiedź niespójna
        # z danymi wejściowymi, więc nie ufamy kategorii i oddajemy obraz człowiekowi.
        uzasadnienie = f"Odpowiedź modelu niespójna (kategoria {kategoria} przy niepustym alcie): {uzasadnienie}"
        kategoria = "niepewne"
    werdykt = WERDYKT[kategoria]
    if werdykt != "ok" and pewnosc < PROG_PEWNOSCI:   # niska pewność -> do człowieka
        werdykt = "do_weryfikacji"
    return WynikAlt(werdykt, kategoria, pewnosc, uzasadnienie, "ai", model=klient.nazwa_modelu,
                    nieudane_proby=liczba_pytan - len(odpowiedzi))
