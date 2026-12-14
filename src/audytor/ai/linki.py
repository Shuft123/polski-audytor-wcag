"""Ocena celu linku (F10, WCAG 2.4.4 „Cel łącza (w kontekście)”, poziom A). Osoba 3, sprint 3.

Ta sama budowa co ocena altu (F9): najpierw tanie reguły, model (Bielik) dostaje tylko przypadki, których reguły
nie rozstrzygają – tu: **linki o ogólnej nazwie** („Więcej”, „Czytaj dalej”, „Zobacz wszystkie”, „0 komentarzy”),
które mają kontekst. Kryterium 2.4.4 (A) dopuszcza ogólną nazwę, jeśli cel wynika z kontekstu dostępnego
programowo: zdania, akapitu, elementu listy, komórki tabeli albo nagłówka sekcji. Czy kontekst wystarcza – to
ocenia model. Bez kontekstu ogólna nazwa jest błędem już na poziomie reguł.

Nazwa linku liczona jest jak nazwa dostępna (w uproszczeniu): `aria-label` → `aria-labelledby` → tekst linku
(z altami obrazów w środku) → `title`. Linki bez nazwy pomijamy – zgłasza je axe-core (`link-name`), a obrazy
jako jedyną treść linku – ocena altu (F9).

Kategorie (model **klasyfikuje**, werdykt wylicza kod – `WERDYKT_LINKU`):
- reguły: `ok`, `ogolny_bez_kontekstu` (błąd), `nazwa_pliku` (błąd), `adres_url` (do weryfikacji),
  `sam_symbol` (błąd: „»”, „>”, „…”);
- model: `ok_z_kontekstem` (OK), `niejasny` (błąd), `niepewne` (do weryfikacji).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

from audytor.wyniki import Problem, Status, Waga, Zrodlo

from .alt import PROG_PEWNOSCI, TEMPERATURA_PROB, _glosuj
from .cache import CacheOcen, klucz
from .klient import KlientLLM
from .obrazy import _BEZ_TEKSTU, _ID_CSS, _SPACJE, Wezel, _Budowniczy, _html, _potomkowie, _selektor

KRYTERIUM_LINKU = "2.4.4"
WERSJA_PROMPTU_LINKU = "linki-v1"
REGULA_LINKU = "ai-cel-linku"
LINK_POMOCY_LINKU = "https://www.w3.org/WAI/WCAG21/Understanding/link-purpose-in-context.html"
NIEOCENIONE = "nieocenione"
MAX_KONTEKST = 300
MAX_SZEROKI_KONTEKST = 600   # przodek z tak długim tekstem to już nie „kontekst linku”, tylko pół strony

WERDYKT_LINKU = {
    "ok": "ok",
    "ok_z_kontekstem": "ok",
    "ogolny_bez_kontekstu": "blad",
    "nazwa_pliku": "blad",
    "sam_symbol": "blad",
    "adres_url": "do_weryfikacji",
    "niejasny": "blad",
    "niepewne": "do_weryfikacji",
}

# Nazwy, które same nie mówią, dokąd prowadzi link (porównanie po normalizacji: małe litery, bez interpunkcji).
OGOLNE = {
    "tutaj", "tu", "kliknij", "kliknij tutaj", "kliknij tu", "link", "strona", "więcej", "wiecej", "czytaj więcej",
    "czytaj wiecej", "zobacz więcej", "dowiedz się więcej", "więcej informacji", "więcej o", "szczegóły",
    "zobacz szczegóły", "czytaj dalej", "dalej", "zobacz", "sprawdź", "pokaż", "pokaż więcej", "pokaż wszystkie",
    "zobacz wszystkie", "zobacz wszystko", "wszystkie", "wszystko", "przejdź", "wejdź", "otwórz", "pobierz",
    "rozwiń", "kup", "kup teraz", "zamów", "read more", "more", "click here", "here", "details", "see more",
    "see all", "show more", "learn more",
}
RE_KOMENTARZE = re.compile(r"^\d+\s+komentarz(y|e)?$")
RE_PLIK = re.compile(r"^[\w\-. ()]+\.(pdf|docx?|xlsx?|odt|ods|pptx?|zip|rar|jpe?g|png|txt|rtf)$", re.I)
RE_URL = re.compile(r"^(https?://|www\.)\S+$", re.I)
RE_SYMBOL = re.compile(r"^[\W_]+$")
_NAGLOWKI = {"h1", "h2", "h3", "h4", "h5", "h6"}


@dataclass
class LinkNaStronie:
    selektor: str
    fragment_html: str
    nazwa: str              # nazwa dostępna linku
    href: str
    kontekst: str           # tekst przodka bez tekstu linku (zdanie, akapit, element listy, komórka)
    naglowek: str           # najbliższy wcześniejszy nagłówek h1–h6 (kontekst sekcji)
    ukryty: bool = False
    nazwa_z_obrazu: bool = False  # nazwa pochodzi tylko z altu obrazu – ocenia ją F9 (bez dublowania problemów)


@dataclass
class WynikLinku:
    werdykt: str            # ok | blad | do_weryfikacji | nieocenione
    kategoria: str
    pewnosc: float
    uzasadnienie: str
    zrodlo: str             # "regula" | "ai"
    kryterium: str = KRYTERIUM_LINKU
    model: str | None = None
    blad_modelu: bool = False
    nieudane_proby: int = 0   # zapytania bez odpowiedzi – taki wynik nie trafia do cache
    z_cache: bool = False     # wynik z cache – nie zużywa limitu zapytań do modelu

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalizuj(nazwa: str) -> str:
    return _SPACJE.sub(" ", re.sub(r"[.,:;!?…»«›‹>→\-–—()\[\]\"„”']+", " ", nazwa.lower())).strip()


def jest_ogolna(nazwa: str) -> bool:
    n = normalizuj(nazwa)
    return n in OGOLNE or bool(RE_KOMENTARZE.match(n))


# --- wyciąganie linków z migawki ----------------------------------------------------------------

def _tekst_z_altami(wezel: Wezel) -> str:
    if wezel.tag in _BEZ_TEKSTU:
        return ""
    if wezel.tag == "img":
        return (wezel.atrybuty.get("alt") or "").strip()
    czesci = [d if isinstance(d, str) else _tekst_z_altami(d) for d in wezel.dzieci]
    return _SPACJE.sub(" ", " ".join(czesci)).strip()


def _nazwa_dostepna(link: Wezel, po_id: dict[str, Wezel]) -> str:
    if (etykieta := (link.atrybuty.get("aria-label") or "").strip()):
        return etykieta
    if (ids := (link.atrybuty.get("aria-labelledby") or "").split()):
        tekst = " ".join(po_id[i].tekst() for i in ids if i in po_id).strip()
        if tekst:
            return tekst
    return _tekst_z_altami(link) or (link.atrybuty.get("title") or "").strip()


def _kontekst(link: Wezel, tekst_linku: str) -> str:
    """Tekst najbliższego przodka, który ma coś poza samym linkiem – granica: element blokowy z krótkim tekstem."""
    for przodek in link.przodkowie():
        if przodek.tag in {"body", "html", "#document"}:
            break
        tekst = przodek.tekst()
        reszta = _SPACJE.sub(" ", tekst.replace(tekst_linku, " ", 1)).strip() if tekst_linku else tekst
        if len(reszta) >= 3:
            return "" if len(reszta) > MAX_SZEROKI_KONTEKST else reszta[:MAX_KONTEKST]
    return ""


def wyciagnij_linki(html: str) -> list[LinkNaStronie]:
    """Linki (`<a href>`) z dokumentu w kolejności występowania, z nazwą dostępną i kontekstem."""
    b = _Budowniczy()
    b.feed(html)
    b.close()
    wszystkie = list(_potomkowie(b.korzen))
    licznik: dict[str, int] = {}
    for w in wszystkie:
        if (i := w.atrybuty.get("id")):
            licznik[i] = licznik.get(i, 0) + 1
    unikalne_id = {i for i, n in licznik.items() if n == 1 and _ID_CSS.match(i)}
    po_id = {w.atrybuty["id"]: w for w in wszystkie if w.atrybuty.get("id") in unikalne_id}

    wynik: list[LinkNaStronie] = []
    naglowek = ""
    for w in wszystkie:
        if any(p.tag in _BEZ_TEKSTU for p in w.przodkowie()):
            continue
        if w.tag in _NAGLOWKI:
            naglowek = w.tekst()[:MAX_KONTEKST]
            continue
        if w.tag != "a" or "href" not in w.atrybuty:
            continue
        nazwa = _nazwa_dostepna(w, po_id)
        z_obrazu = bool(nazwa) and not w.tekst() and not (w.atrybuty.get("aria-label") or "").strip() and \
            not w.atrybuty.get("aria-labelledby") and nazwa != (w.atrybuty.get("title") or "").strip()
        ukryty = any((p.atrybuty.get("aria-hidden") or "").lower() == "true" for p in [w, *w.przodkowie()])
        wynik.append(LinkNaStronie(
            selektor=_selektor(w, unikalne_id),
            fragment_html=_html(w) + (w.tekst()[:80] if w.tekst() else "") + "</a>",
            nazwa=nazwa,
            href=w.atrybuty.get("href") or "",
            kontekst=_kontekst(w, w.tekst()),
            naglowek=naglowek,
            ukryty=ukryty,
            nazwa_z_obrazu=z_obrazu,
        ))
    return wynik


def linki_z_migawki(folder: str | Path) -> list[LinkNaStronie]:
    return wyciagnij_linki((Path(folder) / "dom.html").read_text(encoding="utf-8"))


# --- ocena -------------------------------------------------------------------------------------

def reguly_linku(nazwa: str, kontekst: str = "", naglowek: str = "") -> WynikLinku | None:
    """Ocena bez modelu. None = reguły nie rozstrzygają (ogólna nazwa z kontekstem – decyduje model)."""
    n = nazwa.strip()
    if RE_SYMBOL.match(n):
        return WynikLinku("blad", "sam_symbol", 0.95, f"Nazwa linku to sam symbol „{n}” – nie mówi, dokąd prowadzi.",
                          "regula")
    if RE_PLIK.match(n):
        return WynikLinku("blad", "nazwa_pliku", 0.9, f"Nazwa linku to nazwa pliku: „{n}”.", "regula")
    if RE_URL.match(n):
        return WynikLinku("do_weryfikacji", "adres_url", 0.7,
                          f"Nazwą linku jest adres „{n[:80]}” – czytnik ekranu przeczyta go znak po znaku.", "regula")
    if jest_ogolna(n):
        if not kontekst.strip() and not naglowek.strip():
            return WynikLinku("blad", "ogolny_bez_kontekstu", 0.9,
                              f"Ogólna nazwa „{n}” bez kontekstu – nie wiadomo, dokąd prowadzi link.", "regula")
        return None
    return WynikLinku("ok", "ok", 0.9, "Nazwa linku opisuje jego cel.", "regula")


SYSTEM_LINKU = """Jesteś audytorem dostępności cyfrowej (WCAG 2.1, kryterium 2.4.4 „Cel łącza (w kontekście)”).
Link ma OGÓLNĄ nazwę (np. „Więcej”, „Czytaj dalej”, „Zobacz wszystkie”). Kryterium jest spełnione, jeśli cel linku
da się zrozumieć z nazwy RAZEM z kontekstem, który czytnik ekranu udostępnia: zdanie lub akapit, element listy,
komórka tabeli albo nagłówek sekcji, w której jest link.

Wybierz DOKŁADNIE JEDNĄ kategorię:
- ok_z_kontekstem – kontekst jasno mówi, czego dotyczy link (np. „Więcej” w akapicie o konkretnym przetargu)
- niejasny – nawet z kontekstem nie wiadomo, dokąd prowadzi link albo kilka różnych rzeczy pasuje
- niepewne – podane informacje nie wystarczają do oceny

Adres docelowy (href) NIE jest kontekstem – czytnik ekranu go nie odczytuje; możesz go użyć tylko do sprawdzenia,
czy kontekst opisuje ten sam cel. Ogólny nagłówek (np. „Aktualności”) nad listą wielu wpisów nie wyjaśnia,
którego wpisu dotyczy link.
Odpowiedz WYŁĄCZNIE obiektem JSON: {"kategoria": "...", "uzasadnienie": "jedno zdanie po polsku"}"""


def zbuduj_prompt_linku(nazwa: str, kontekst: str, naglowek: str, href: str = "") -> str:
    return "\n".join([
        f'Nazwa linku: "{nazwa}"',
        f"Tekst wokół linku: {kontekst or '(brak)'}",
        f"Nagłówek sekcji: {naglowek or '(brak)'}",
        f"Adres docelowy: {href or '(brak)'}",
    ])


def parsuj_odpowiedz_linku(tekst: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", tekst, re.S)
    d = json.loads(m.group(0) if m else tekst)
    if not isinstance(d, dict):
        raise ValueError("Odpowiedź modelu nie jest obiektem JSON")
    if d.get("kategoria") not in {"ok_z_kontekstem", "niejasny", "niepewne"}:
        d["kategoria"] = "niepewne"
    d["uzasadnienie"] = str(d.get("uzasadnienie") or "")
    d["pewnosc"] = 1.0
    return d


def ocen_link(nazwa: str, kontekst: str = "", naglowek: str = "", href: str = "", *,
              klient: KlientLLM | None = None, potwierdzenia: int = 0,
              cache: CacheOcen | None = None, tylko_cache: bool = False) -> WynikLinku | None:
    """Ocena celu jednego linku. `klient=None` – same reguły (ogólne linki z kontekstem: „nieocenione”).

    Pewność jak w ocenie altu (F15): gdy pierwsza odpowiedź zgłasza problem, model jest pytany jeszcze
    `potwierdzenia` razy; pewność = odsetek zgodnych odpowiedzi. Pojedyncza odpowiedź „ok” ma pewność 1.0
    (i tak nie tworzy problemu), pojedyncza odpowiedź z problemem – 0.5 (niepotwierdzona).
    Do cache trafiają tylko pełne oceny (bez nieudanych zapytań). `tylko_cache=True` – wynik z cache albo None.
    """
    if (w := reguly_linku(nazwa, kontekst, naglowek)):
        return w
    if klient is None:
        return WynikLinku(NIEOCENIONE, NIEOCENIONE, 0.0, "Ogólna nazwa z kontekstem – potrzebny model.", "regula")

    prompt = zbuduj_prompt_linku(nazwa, kontekst, naglowek, href)
    k = klucz("link", WERSJA_PROMPTU_LINKU, klient.nazwa_modelu, prompt, potwierdzenia)
    if cache is not None and (zapisany := cache.pobierz(k)) is not None:
        return WynikLinku(**{**zapisany, "z_cache": True})
    if tylko_cache:
        return None

    odpowiedzi: list[dict[str, Any]] = []
    ostatni_blad: Exception | None = None

    def zapytaj(temperatura: float | None, ile: int) -> None:
        nonlocal ostatni_blad
        for _ in range(ile):
            try:
                odpowiedzi.append(parsuj_odpowiedz_linku(klient.odpowiedz(SYSTEM_LINKU, prompt, temperatura)))
            except SoftTimeLimitExceeded:   # limit czasu zadania Celery – kończymy skan
                raise
            except Exception as exc:  # noqa: BLE001 – sieć, timeout, zły JSON
                ostatni_blad = exc

    zapytaj(None, 1)
    if not odpowiedzi:
        return WynikLinku("do_weryfikacji", "niepewne", 0.0, f"Błąd modelu: {ostatni_blad}", "ai",
                          model=klient.nazwa_modelu, blad_modelu=True)
    liczba_pytan = 1
    if potwierdzenia > 0 and WERDYKT_LINKU[odpowiedzi[0]["kategoria"]] != "ok":
        zapytaj(TEMPERATURA_PROB, potwierdzenia)
        liczba_pytan += potwierdzenia
    if liczba_pytan == 1:
        d = odpowiedzi[0]
        kategoria = d["kategoria"]
        pewnosc = 1.0 if WERDYKT_LINKU[kategoria] == "ok" else 0.5
    else:
        kategoria, pewnosc, d = _glosuj(odpowiedzi, liczba_pytan)
    werdykt = WERDYKT_LINKU[kategoria]
    if werdykt == "blad" and pewnosc < PROG_PEWNOSCI:
        werdykt = "do_weryfikacji"
    wynik = WynikLinku(werdykt, kategoria, pewnosc, d["uzasadnienie"], "ai", model=klient.nazwa_modelu,
                       nieudane_proby=liczba_pytan - len(odpowiedzi))
    if cache is not None and not wynik.nieudane_proby:
        cache.zapisz(k, wynik.to_dict())
    return wynik


# --- wspólny format ----------------------------------------------------------------------------

OPISY_LINKU = {
    "ogolny_bez_kontekstu": ("Link ma ogólną nazwę i brak kontekstu, który wyjaśnia jego cel.",
                             "Zmień nazwę tak, by mówiła, dokąd prowadzi link (np. „Więcej o przetargu na drogi” "
                             "zamiast „Więcej”), albo dodaj aria-label z pełną nazwą."),
    "niejasny": ("Cel linku nie wynika z jego nazwy ani z kontekstu.",
                 "Dopisz w nazwie linku, czego dotyczy (lub aria-label / tekst ukryty wizualnie)."),
    "nazwa_pliku": ("Nazwą linku jest nazwa pliku.",
                    "Opisz zawartość dokumentu, np. „Regulamin konkursu (PDF, 120 kB)”."),
    "sam_symbol": ("Nazwą linku jest sam symbol.", "Dodaj tekstową nazwę linku albo aria-label opisujący cel."),
    "adres_url": ("Nazwą linku jest adres internetowy.",
                  "Zamiast adresu podaj nazwę strony docelowej; adres może zostać w tekście obok."),
    "niepewne": ("Nie udało się automatycznie ocenić celu linku.",
                 "Sprawdź ręcznie, czy z nazwy linku i jego otoczenia wiadomo, dokąd prowadzi."),
}


def link_na_problem(wynik: WynikLinku, url_podstrony: str, link: LinkNaStronie | None = None) -> Problem | None:
    """`WynikLinku` -> `Problem` (kontrakt 2.4) albo None, gdy link jest w porządku."""
    if wynik.werdykt in ("ok", NIEOCENIONE):
        return None
    opis, wskazowka = OPISY_LINKU.get(wynik.kategoria, OPISY_LINKU["niepewne"])
    return Problem(
        url_podstrony=url_podstrony,
        zrodlo=(Zrodlo.AI if wynik.zrodlo == "ai" else Zrodlo.HEURYSTYKA).value,
        regula=REGULA_LINKU,
        kryteria_wcag=[KRYTERIUM_LINKU],
        poziom_wcag="A",
        status=Status.DO_WERYFIKACJI.value,
        waga=(Waga.POWAZNA if wynik.werdykt == "blad" else Waga.UMIARKOWANA).value,
        selektor=link.selektor if link else "",
        fragment_html=link.fragment_html if link else "",
        opis=opis,
        szczegoly=wskazowka,
        link_pomocy=LINK_POMOCY_LINKU,
        poziom_pewnosci=wynik.pewnosc,
        uzasadnienie=wynik.uzasadnienie or None,
    )
