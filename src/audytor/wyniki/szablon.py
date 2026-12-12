"""Grupowanie problemów z szablonu strony (F7, sprint 3, osoba 2) – podsumowanie witryny.

Ten sam błąd w nagłówku, menu albo stopce pojawia się na każdej podstronie. W raporcie z 20 podstron byłby to
20 razy ten sam wpis i zasłaniałby błędy właściwe dla treści. Tu łączymy takie powtórzenia w jedną **grupę
szablonu** („logo YouTube bez tekstu alternatywnego – na 18 z 20 podstron”), a resztę zostawiamy jako
problemy unikalne podstron.

Kiedy problem jest „z szablonu”: ta sama reguła (i źródło) na tym samym elemencie występuje na co najmniej
`udzial` (domyślnie 50%) sprawdzonych podstron, ale nie mniej niż na 2. Ten sam element rozpoznajemy po:
  1. selektorze CSS (axe zwykle buduje dla elementu szablonu ten sam selektor na każdej podstronie), albo
  2. kodzie HTML elementu – gdy selektor się różni (np. `nth-child` zależny od treści nad stopką); w kodzie
     pomijamy białe znaki i oznaczenie bieżącej pozycji menu (`aria-current`, klasy `active`, `current`…).

Działa na wynikach w formacie wspólnym (`WynikStrony`), więc obejmuje axe, AI i heurystyki. Nie zmienia
samych problemów – w bazie i w wynik.json każda podstrona ma dalej pełną listę.

    from audytor.wyniki.szablon import podsumuj_witryne
    podsumowanie = podsumuj_witryne(wyniki_podstron)     # list[WynikStrony]
    podsumowanie.to_dict()                                # API / raport PDF
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .format import KOLEJNOSC_WAG, Problem, Status, WynikStrony

DOMYSLNY_UDZIAL = 0.5
MIN_STRON = 2

# Klasy i atrybuty oznaczające bieżącą pozycję menu – różnią ten sam element szablonu między podstronami.
_KLASY_STANU = re.compile(r"^(active|current|selected|open|is-active|is-current|current-menu-item|active-trail)$")
_ATR_STANU = re.compile(r'\s(aria-current|aria-selected|aria-expanded)="[^"]*"')
_KLASA = re.compile(r'\sclass="([^"]*)"')
_BIALE = re.compile(r"\s+")


def normalizuj_html(fragment: str) -> str:
    """Kod elementu bez różnic, które nie zmieniają elementu: białe znaki, stan menu (aktywna pozycja)."""
    html = _BIALE.sub(" ", fragment).strip()
    html = _ATR_STANU.sub("", html)

    def klasy(m: re.Match) -> str:
        zostaja = [k for k in m.group(1).split() if not _KLASY_STANU.match(k)]
        return f' class="{" ".join(zostaja)}"' if zostaja else ""

    return _KLASA.sub(klasy, html)


def _klucz_selektora(p: Problem) -> tuple[str, str, str] | None:
    return (p.zrodlo, p.regula, p.selektor) if p.selektor else None


def _klucz_html(p: Problem) -> tuple[str, str, str] | None:
    html = normalizuj_html(p.fragment_html)
    return (p.zrodlo, p.regula, html) if html else None


_RANGA_WAGI = {w.value: i for i, w in enumerate(KOLEJNOSC_WAG)}


def _ranga(waga: str | None) -> int:
    return _RANGA_WAGI.get(waga or "", len(_RANGA_WAGI))


@dataclass
class GrupaSzablonu:
    """Jeden problem szablonu: ta sama reguła na tym samym elemencie na wielu podstronach."""

    zrodlo: str
    regula: str
    opis: str
    kryteria_wcag: list[str]
    poziom_wcag: str | None
    waga: str | None                 # najpoważniejsza z wystąpień
    status: str                      # "blad", jeśli choć raz był błędem; inaczej "do_weryfikacji"
    selektor: str                    # z pierwszego wystąpienia
    fragment_html: str
    link_pomocy: str | None
    strony: list[str] = field(default_factory=list)       # adresy podstron, w kolejności skanu
    klucze: list[str] = field(default_factory=list)       # `id` problemów z tej grupy (do raportu / bazy)

    @property
    def liczba_stron(self) -> int:
        return len(self.strony)

    def to_dict(self, liczba_podstron: int) -> dict[str, Any]:
        return {
            "zrodlo": self.zrodlo,
            "regula": self.regula,
            "opis": self.opis,
            "kryteria_wcag": self.kryteria_wcag,
            "poziom_wcag": self.poziom_wcag,
            "waga": self.waga,
            "status": self.status,
            "selektor": self.selektor,
            "fragment_html": self.fragment_html,
            "link_pomocy": self.link_pomocy,
            "liczba_stron": self.liczba_stron,
            "udzial": round(self.liczba_stron / liczba_podstron, 2) if liczba_podstron else 0.0,
            "strony": self.strony,
            "klucze": self.klucze,
        }


@dataclass
class PodsumowanieWitryny:
    liczba_podstron: int                 # sprawdzone bez błędu
    prog_stron: int                      # od ilu podstron problem uznajemy za szablon
    grupy: list[GrupaSzablonu]
    na_podstronach: list[dict[str, Any]]  # {url, problemy, z_szablonu, unikalne}

    def to_dict(self) -> dict[str, Any]:
        razem = sum(s["problemy"] for s in self.na_podstronach)
        z_szablonu = sum(s["z_szablonu"] for s in self.na_podstronach)
        return {
            "liczba_podstron": self.liczba_podstron,
            "prog_stron": self.prog_stron,
            "problemy": {
                "razem": razem,                              # wszystkie wystąpienia na wszystkich podstronach
                "z_szablonu": z_szablonu,                    # wystąpienia należące do grup szablonu
                "unikalne": razem - z_szablonu,              # właściwe dla treści konkretnych podstron
                "po_zgrupowaniu": len(self.grupy) + razem - z_szablonu,   # tyle pozycji ma raport
            },
            "szablon": [g.to_dict(self.liczba_podstron) for g in self.grupy],
            "podstrony": self.na_podstronach,
        }


def podsumuj_witryne(
    wyniki: list[WynikStrony],
    udzial: float = DOMYSLNY_UDZIAL,
    min_stron: int = MIN_STRON,
) -> PodsumowanieWitryny:
    """Łączy problemy powtarzające się na wielu podstronach (szablon) w grupy.

    Pomija podstrony niesprawdzone (`blad`) i problemy odrzucone przez audytora (`status == "odrzucony"`).
    """
    strony = [w for w in wyniki if w.blad is None]
    n = len(strony)
    prog = max(min_stron, math.ceil(udzial * n))

    problemy_stron = [[p for p in w.problemy if p.status != Status.ODRZUCONY] for w in strony]
    # Na ilu podstronach występuje dana reguła na danym elemencie – osobno wg selektora i wg kodu HTML.
    strony_selektora: dict[tuple, set[str]] = defaultdict(set)
    strony_html: dict[tuple, set[str]] = defaultdict(set)
    for w, problemy in zip(strony, problemy_stron):
        for p in problemy:
            if (ks := _klucz_selektora(p)) is not None:
                strony_selektora[ks].add(w.url)
            if (kh := _klucz_html(p)) is not None:
                strony_html[kh].add(w.url)

    def grupa_problemu(p: Problem) -> tuple | None:
        # najpierw selektor, potem kod HTML – pierwszy klucz, który występuje na dość wielu podstronach
        ks, kh = _klucz_selektora(p), _klucz_html(p)
        if ks is not None and len(strony_selektora[ks]) >= prog:
            return ("selektor", *ks)
        if kh is not None and len(strony_html[kh]) >= prog:
            return ("html", *kh)
        return None

    grupy: dict[tuple, GrupaSzablonu] = {}
    na_podstronach = []
    for w, problemy in zip(strony, problemy_stron):
        z_szablonu = 0
        for p in problemy:
            klucz = grupa_problemu(p)
            if klucz is None:
                continue
            z_szablonu += 1
            g = grupy.get(klucz)
            if g is None:
                g = grupy[klucz] = GrupaSzablonu(
                    zrodlo=p.zrodlo, regula=p.regula, opis=p.opis, kryteria_wcag=list(p.kryteria_wcag),
                    poziom_wcag=p.poziom_wcag, waga=p.waga, status=p.status, selektor=p.selektor,
                    fragment_html=p.fragment_html, link_pomocy=p.link_pomocy,
                )
            if _ranga(p.waga) < _ranga(g.waga):
                g.waga = p.waga
            if p.status == Status.BLAD:
                g.status = Status.BLAD.value
            if w.url not in g.strony:
                g.strony.append(w.url)
            g.klucze.append(p.id)
        na_podstronach.append({"url": w.url, "problemy": len(problemy), "z_szablonu": z_szablonu,
                               "unikalne": len(problemy) - z_szablonu})

    # Grupa musi naprawdę obejmować dość podstron (dwa różne klucze mogły rozbić element na dwie grupy).
    wynik = [g for g in grupy.values() if g.liczba_stron >= prog]
    if len(wynik) != len(grupy):
        return _bez_malych_grup(strony, problemy_stron, n, prog, wynik)
    wynik.sort(key=lambda g: (_ranga(g.waga), -g.liczba_stron, g.regula))
    return PodsumowanieWitryny(liczba_podstron=n, prog_stron=prog, grupy=wynik, na_podstronach=na_podstronach)


def _bez_malych_grup(strony, problemy_stron, n, prog, grupy: list[GrupaSzablonu]) -> PodsumowanieWitryny:
    """Przelicza liczniki podstron, gdy część grup odpadła (rzadkie – elementy rozbite na dwa klucze)."""
    w_grupach = {k for g in grupy for k in g.klucze}
    na_podstronach = []
    for w, problemy in zip(strony, problemy_stron):
        z_szablonu = sum(1 for p in problemy if p.id in w_grupach)
        na_podstronach.append({"url": w.url, "problemy": len(problemy), "z_szablonu": z_szablonu,
                               "unikalne": len(problemy) - z_szablonu})
    grupy.sort(key=lambda g: (_ranga(g.waga), -g.liczba_stron, g.regula))
    return PodsumowanieWitryny(liczba_podstron=n, prog_stron=prog, grupy=grupy, na_podstronach=na_podstronach)
