"""Walidator deklaracji dostępności v1 (F18): sekcje B i C checklisty (docs/deklaracja-checklista.md).

    from audytor.deklaracja.walidacja import waliduj_deklaracje

    wynik = waliduj_deklaracje(html_deklaracji, url="https://gmina.pl/deklaracja-dostepnosci")
    wynik.ocena            # "zgodna" | "z_uwagami" | "niezgodna"
    wynik.to_dict()        # gotowe do JSON i do pola `walidacja` w tabeli wynik_deklaracji

Co sprawdza wersja 1 (bez sieci, tylko HTML strony deklaracji):

- **A3** – deklaracja jest stroną HTML, a nie plikiem PDF/DOC,
- **B** – identyfikatory `a11y-*` z warunków technicznych 2.0: obecność obowiązkowych i warunkowych (B1),
  unikalność (B2), element `<section>` przy procedurze, aplikacjach, architekturze i komunikacji (B3),
  identyfikatory ze starszej wersji warunków (B4), polskie znaki w identyfikatorach (B5), nieznane
  identyfikatory (B6 – tylko informacja),
- **C** – wymagane śródtytuły odwzorowane wiernie (C1–C12) i zachowana hierarchia nagłówków (C13).

Treści (sekcja D: formuły, daty, kontakt, procedura) i porównania z wynikami skanu (F19) wersja 1 nie ocenia.
Każde sprawdzenie ma wynik: `ok`, `blad` (wymóg niespełniony), `ostrzezenie` (prawdopodobny problem albo
nie da się tego stwierdzić automatycznie), `nie_dotyczy` albo `info`.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .wymagania import (
    FORMULY_STATUSU,
    IDENTYFIKATORY,
    IDENTYFIKATORY_PRZESTARZALE,
    NAGLOWKI,
    OBOWIAZKOWY,
    OPCJONALNY,
    WERSJA_WARUNKOW,
    WSZYSTKIE_ZNANE_ID,
)
from .wyszukiwanie import normalize_text

WERSJA_WALIDATORA = "1"

# --- wyniki pojedynczego sprawdzenia ------------------------------------------------------
OK = "ok"
BLAD = "blad"
OSTRZEZENIE = "ostrzezenie"
NIE_DOTYCZY = "nie_dotyczy"
INFO = "info"
WYNIKI = (OK, BLAD, OSTRZEZENIE, NIE_DOTYCZY, INFO)

# --- ocena całości --------------------------------------------------------------------------
OCENA_ZGODNA = "zgodna"           # żadnego błędu ani ostrzeżenia
OCENA_Z_UWAGAMI = "z_uwagami"     # tylko ostrzeżenia
OCENA_NIEZGODNA = "niezgodna"     # co najmniej jeden błąd

# --- struktura dokumentu -------------------------------------------------------------------
STRUKTURA_2_0 = "2.0"                          # identyfikatory wg warunków 2.0
STRUKTURA_PRZESTARZALA = "przestarzala"        # są identyfikatory z wersji 2019/2020
STRUKTURA_BEZ_ID = "bez_identyfikatorow"       # żadnego a11y-*
STRUKTURA_DOKUMENT = "dokument"                # PDF / DOC zamiast strony HTML

# Sekcje, które warunki techniczne każą oznaczyć elementem <section id="...">.
ID_SEKCJI: tuple[str, ...] = ("a11y-procedura", "a11y-aplikacje", "a11y-architektura", "a11y-komunikacja")
ID_DAT: tuple[str, ...] = ("a11y-data-publikacja", "a11y-data-aktualizacja", "a11y-data-sporzadzenie",
                           "a11y-data-przeglad")

_ROZSZERZENIA_DOKUMENTOW = (".pdf", ".doc", ".docx", ".odt", ".rtf")
_POPRAWNY_ID = re.compile(r"^a11y-[a-z0-9-]+$")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
         "track", "wbr"}
_POMIJANE = {"script", "style", "noscript", "template"}
_NAGLOWEK = re.compile(r"^h([1-6])$")

# Śródtytuły z wymagania.NAGLOWKI dostają kody C1–C12 w tej samej kolejności.
_KOD_NAGLOWKA = {tekst: f"C{nr}" for nr, (tekst, _, _) in enumerate(NAGLOWKI, start=1)}
# C10–C12 (aplikacje, architektura, komunikacja) to podsekcje „Pozostałych informacji” – poziom niżej.
_PODSEKCJE = {"Aplikacje mobilne", "Dostępność architektoniczna", "Dostępność komunikacyjno-informacyjna"}
_TYTUL = NAGLOWKI[0][0]
_NIEDOSTEPNE = "Niedostępne treści"
_PRZYGOTOWANIE = "Przygotowanie deklaracji dostępności"

_MIESIACE = {m: i for i, m in enumerate(
    ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "wrzesnia",
     "pazdziernika", "listopada", "grudnia"], start=1)}


@dataclass
class Sprawdzenie:
    kod: str            # np. "B1 a11y-wstep", "C4"
    sekcja: str         # "A" | "B" | "C"
    wymog: str
    wynik: str          # jedna z WYNIKI
    szczegoly: str = ""


@dataclass
class WynikWalidacji:
    url: str | None
    sprawdzono: str                     # data walidacji (rrrr-mm-dd) – od niej zależy wymóg przeglądu
    struktura: str
    stan_zgodnosci: str | None          # zgodna | czesciowo_zgodna | niezgodna | None (nie ustalono)
    sprawdzenia: list[Sprawdzenie] = field(default_factory=list)
    wersja_walidatora: str = WERSJA_WALIDATORA
    wersja_warunkow: str = WERSJA_WARUNKOW

    @property
    def bledy(self) -> list[Sprawdzenie]:
        return [s for s in self.sprawdzenia if s.wynik == BLAD]

    @property
    def ostrzezenia(self) -> list[Sprawdzenie]:
        return [s for s in self.sprawdzenia if s.wynik == OSTRZEZENIE]

    @property
    def ocena(self) -> str:
        if self.bledy:
            return OCENA_NIEZGODNA
        return OCENA_Z_UWAGAMI if self.ostrzezenia else OCENA_ZGODNA

    def podsumowanie(self) -> dict[str, dict[str, int]]:
        """Liczba sprawdzeń wg sekcji i wyniku, np. {"B": {"ok": 15, "blad": 2, ...}, "C": {...}}."""
        wynik: dict[str, dict[str, int]] = {}
        for s in self.sprawdzenia:
            sekcja = wynik.setdefault(s.sekcja, {w: 0 for w in WYNIKI})
            sekcja[s.wynik] += 1
        return wynik

    def to_dict(self) -> dict:
        data = asdict(self)
        data["ocena"] = self.ocena
        data["liczba_bledow"] = len(self.bledy)
        data["liczba_ostrzezen"] = len(self.ostrzezenia)
        data["podsumowanie"] = self.podsumowanie()
        return data


# --- parser HTML ----------------------------------------------------------------------------
@dataclass
class _Element:
    id: str             # tak jak w kodzie strony
    tag: str
    attrs: dict[str, str]
    tekst: str = ""


@dataclass
class _Naglowek:
    poziom: int
    tekst: str          # po normalize_text, bez końcowego dwukropka / kropki
    oryginal: str


class _Struktura(HTMLParser):
    """Zbiera elementy z id „a11y…”, nagłówki h1–h6 i tekst pod każdym nagłówkiem.

    Stos jest tolerancyjny jak w wyszukiwanie._LinkCollector: zamknięcie znacznika zdejmuje wszystko do
    pasującego otwarcia, zamknięcia bez otwarcia są pomijane.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elementy: list[_Element] = []
        self.naglowki: list[_Naglowek] = []
        self.teksty: list[list[str]] = [[]]       # teksty[i + 1] = tekst pod nagłówkiem i (teksty[0] – przed)
        self._stos: list[tuple[str, _Element | None, bool]] = []   # (tag, element a11y, czy nagłówek)
        self._pomijaj = 0
        self._naglowek: list[str] | None = None
        self._poziom = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        ident = a.get("id", "").strip()
        element = None
        if ident.lower().startswith("a11y"):
            element = _Element(ident, tag, a)
            self.elementy.append(element)
        if tag in _VOID:
            return
        if tag in _POMIJANE:
            self._pomijaj += 1
        naglowek = bool(_NAGLOWEK.match(tag)) and self._naglowek is None
        if naglowek:
            self._naglowek, self._poziom = [], int(tag[1])
        self._stos.append((tag, element, naglowek))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and self._stos and self._stos[-1][0] == tag:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or not any(t == tag for t, _, _ in self._stos):
            return
        while self._stos:
            zdjety, _, naglowek = self._stos.pop()
            if zdjety in _POMIJANE:
                self._pomijaj = max(0, self._pomijaj - 1)
            if naglowek:
                self._zakoncz_naglowek()
            if zdjety == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._pomijaj:
            return
        for _, element, _ in self._stos:
            if element is not None:
                element.tekst += data
        if self._naglowek is not None:
            self._naglowek.append(data)
        else:
            self.teksty[-1].append(data)

    def _zakoncz_naglowek(self) -> None:
        oryginal = " ".join("".join(self._naglowek or []).split())
        self._naglowek = None
        self.naglowki.append(_Naglowek(self._poziom, _norm_naglowek(oryginal), oryginal))
        self.teksty.append([])

    def close(self) -> None:
        super().close()
        if self._naglowek is not None:
            self._zakoncz_naglowek()


def _norm_naglowek(tekst: str) -> str:
    return normalize_text(tekst).rstrip(" :.").strip()


_NORM = {tekst: _norm_naglowek(tekst) for tekst, _, _ in NAGLOWKI}


def _pasuje(naglowek: str, wzorzec: str) -> bool:
    """Czy znormalizowany nagłówek odpowiada wymaganemu śródtytułowi."""
    oczekiwany = _NORM[wzorzec]
    if wzorzec in (_TYTUL, _PRZYGOTOWANIE):
        # „Deklaracja dostępności www.gmina.pl”, „Przygotowanie deklaracji dostępności i jej aktualizacja”
        return naglowek.startswith(oczekiwany)
    return naglowek == oczekiwany


# --- pomocnicze -----------------------------------------------------------------------------
def _data(element: _Element | None) -> date | None:
    """Data z atrybutu datetime albo z tekstu (rrrr-mm-dd, dd.mm.rrrr, „5 lutego 2020 r.”)."""
    if element is None:
        return None
    kandydaci = [element.attrs.get("datetime", ""), element.tekst]
    for tekst in kandydaci:
        if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", tekst):
            r, mies, d = (int(x) for x in m.groups())
        elif m := re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", tekst):
            d, mies, r = (int(x) for x in m.groups())
        elif m := re.search(r"\b(\d{1,2})\s+([a-z]+)\s+(\d{4})\b", normalize_text(tekst)):
            if m.group(2) not in _MIESIACE:
                continue
            d, mies, r = int(m.group(1)), _MIESIACE[m.group(2)], int(m.group(3))
        else:
            continue
        try:
            return date(r, mies, d)
        except ValueError:
            continue
    return None


def stan_zgodnosci(tekst: str) -> str | None:
    """Stan zgodności z tekstu akapitu a11y-status (albo całej deklaracji)."""
    t = normalize_text(tekst)
    for stan, formula in FORMULY_STATUSU.items():
        if normalize_text(formula) in t:
            return stan
    # Deklaracje niezgodne ze wzorem: „Status: częściowo zgodna”.
    if re.search(r"czesciowo\s+zgodn", t):
        return "czesciowo_zgodna"
    if re.search(r"w\s+pelni\s+zgodn", t):
        return "zgodna"
    if re.search(r"\bniezgodna\b", t):
        return "niezgodna"
    # wzór z 2019 r.: „Strona internetowa jest zgodna z ustawą…”
    if re.search(r"\bjest\s+zgodna\s+z\b", t):
        return "zgodna"
    return None


def jest_dokumentem(url: str | None, html: str) -> bool:
    """A3: deklaracja w PDF/DOC zamiast strony HTML."""
    sciezka = urlsplit(url or "").path.lower()
    return sciezka.endswith(_ROZSZERZENIA_DOKUMENTOW) or html.lstrip()[:5] == "%PDF-"


# --- walidacja ------------------------------------------------------------------------------
def waliduj_deklaracje(html: str, url: str | None = None, dzis: date | None = None) -> WynikWalidacji:
    """Sprawdza stronę deklaracji według sekcji B i C checklisty (i A3). Nie używa sieci."""
    dzis = dzis or date.today()
    if jest_dokumentem(url, html):
        return WynikWalidacji(url, dzis.isoformat(), STRUKTURA_DOKUMENT, None, [Sprawdzenie(
            "A3", "A", "Deklaracja jest stroną HTML, nie plikiem PDF/DOC", BLAD,
            "Deklaracja opublikowana jako dokument – warunki techniczne wymagają strony internetowej "
            "z identyfikatorami a11y-*. Struktury (B, C) nie da się sprawdzić.",
        )])

    parser = _Struktura()
    parser.feed(html)
    parser.close()

    elementy: dict[str, list[_Element]] = {}
    for e in parser.elementy:
        elementy.setdefault(e.id.lower(), []).append(e)
    znane = set(elementy) & WSZYSTKIE_ZNANE_ID

    zakres = _Zakres(parser)
    status_el = (elementy.get("a11y-status") or [None])[0]
    stan = stan_zgodnosci(status_el.tekst) if status_el and status_el.tekst.strip() else None
    stan = stan or stan_zgodnosci(zakres.tekst)

    if not znane:
        struktura = STRUKTURA_BEZ_ID
    elif znane & set(IDENTYFIKATORY_PRZESTARZALE):
        struktura = STRUKTURA_PRZESTARZALA
    else:
        struktura = STRUKTURA_2_0

    sprawdzenia = [Sprawdzenie("A3", "A", "Deklaracja jest stroną HTML, nie plikiem PDF/DOC", OK)]
    sprawdzenia += _sekcja_b(elementy, zakres, dzis)
    sprawdzenia += _sekcja_c(zakres, stan, elementy)
    return WynikWalidacji(url, dzis.isoformat(), struktura, stan, sprawdzenia)


class _Zakres:
    """Nagłówki i tekst samej deklaracji: od tytułu do ostatniego rozpoznanego śródtytułu.

    Menu i stopka strony (z własnymi nagłówkami) zostają poza zakresem. Gdy tytułu nie ma,
    zakresem jest cała strona.
    """

    def __init__(self, parser: _Struktura) -> None:
        naglowki = parser.naglowki
        tytul = next((i for i, n in enumerate(naglowki) if n.poziom <= 2 and _pasuje(n.tekst, _TYTUL)), None)
        if tytul is None:
            tytul = next((i for i, n in enumerate(naglowki) if _pasuje(n.tekst, _TYTUL)), None)
        self.tytul = naglowki[tytul] if tytul is not None else None
        start = tytul if tytul is not None else 0
        koniec = start
        for i in range(start + 1, len(naglowki)):
            if self.tytul is not None and naglowki[i].poziom <= self.tytul.poziom:
                break
            if any(_pasuje(naglowki[i].tekst, t) for t, _, _ in NAGLOWKI[1:]):
                koniec = i
        self.naglowki = naglowki[start:koniec + 1] if naglowki else []
        # tekst pod nagłówkami z zakresu; dla strony bez nagłówków – cały tekst
        kawalki = parser.teksty[start + 1:koniec + 2] if naglowki else parser.teksty
        self.tekst = " ".join(" ".join(k) for k in kawalki)

    def znajdz(self, wzorzec: str) -> _Naglowek | None:
        return next((n for n in self.naglowki if _pasuje(n.tekst, wzorzec)), None)

    def podobny(self, wzorzec: str) -> _Naglowek | None:
        """Nagłówek o podobnym brzmieniu (np. „Przygotowanie deklaracji”) – podpowiedź w opisie błędu.

        Pomija nagłówki, które już pasują do innego śródtytułu ze wzoru.
        """
        wolne = [n for n in self.naglowki if not any(_pasuje(n.tekst, t) for t, _, _ in NAGLOWKI)]
        teksty = [n.tekst for n in wolne]
        trafienia = difflib.get_close_matches(_NORM[wzorzec], teksty, n=1, cutoff=0.6)
        return wolne[teksty.index(trafienia[0])] if trafienia else None


def _sekcja_b(elementy: dict[str, list[_Element]], zakres: _Zakres, dzis: date) -> list[Sprawdzenie]:
    wyniki: list[Sprawdzenie] = []

    # B1 – obecność identyfikatorów
    for ident in IDENTYFIKATORY:
        kod, wymog = f"B1 {ident.id}", f"Identyfikator {ident.id} – {ident.tresc}"
        if ident.id in elementy:
            wyniki.append(Sprawdzenie(kod, "B", wymog, OK))
            continue
        if ident.status == OBOWIAZKOWY:
            szczegoly = "Brak obowiązkowego identyfikatora."
            if ident.id == "a11y-kontakt" and "a11y-osoba" in elementy:
                szczegoly += " Jest przestarzały a11y-osoba (warunki 2019/2020) – w wersji 2.0 to a11y-kontakt."
            wyniki.append(Sprawdzenie(kod, "B", wymog, BLAD, szczegoly))
        elif ident.status == OPCJONALNY:
            wyniki.append(Sprawdzenie(kod, "B", wymog, NIE_DOTYCZY, "Identyfikator opcjonalny."))
        else:
            wyniki.append(_warunkowy(ident.id, kod, wymog, elementy, zakres, dzis))

    # B2 – każdy identyfikator tylko raz
    powtorzone = sorted(i for i, lista in elementy.items() if len(lista) > 1)
    wyniki.append(Sprawdzenie(
        "B2", "B", "Każdy identyfikator a11y-* występuje tylko raz",
        BLAD if powtorzone else OK,
        ("Powtórzone: " + ", ".join(f"{i} ({len(elementy[i])}×)" for i in powtorzone)) if powtorzone else "",
    ))

    # B3 – sekcje oznaczone elementem <section>
    for ident in ID_SEKCJI:
        if ident not in elementy:
            continue          # brak identyfikatora zgłasza już B1
        tag = elementy[ident][0].tag
        wyniki.append(Sprawdzenie(
            f"B3 {ident}", "B", f"{ident} jest na elemencie <section>",
            OK if tag == "section" else BLAD,
            "" if tag == "section" else f"Identyfikator jest na elemencie <{tag}> – wymagany <section id=\"{ident}\">.",
        ))

    # B4 – identyfikatory z wersji 2019/2020
    stare = [i for i in IDENTYFIKATORY_PRZESTARZALE if i in elementy]
    wyniki.append(Sprawdzenie(
        "B4", "B", "Brak identyfikatorów ze starszej wersji warunków (2019/2020)",
        OSTRZEZENIE if stare else OK,
        f"Nieaktualna struktura deklaracji – przestarzałe: {', '.join(stare)}." if stare else "",
    ))

    # B5 – bez polskich znaków (i innych spoza a-z, 0-9, „-”)
    zle = sorted({e.id for lista in elementy.values() for e in lista if not _POPRAWNY_ID.match(e.id)})
    wyniki.append(Sprawdzenie(
        "B5", "B", "Identyfikatory bez polskich znaków i wielkich liter",
        BLAD if zle else OK, ("Niepoprawne: " + ", ".join(zle)) if zle else "",
    ))

    # B6 – identyfikatory spoza warunków (informacyjnie: część CMS-ów dodaje własne, np. a11y-procedura-email)
    nieznane = sorted(i for i in elementy if i not in WSZYSTKIE_ZNANE_ID and _POPRAWNY_ID.match(i))
    if nieznane:
        wyniki.append(Sprawdzenie("B6", "B", "Identyfikatory spoza warunków technicznych", INFO,
                                  ", ".join(nieznane)))
    return wyniki


def _warunkowy(ident: str, kod: str, wymog: str, elementy: dict[str, list[_Element]], zakres: _Zakres,
               dzis: date) -> Sprawdzenie:
    """B1 dla identyfikatora warunkowego, którego na stronie nie ma."""
    if ident == "a11y-ocena":
        if "nadmiern" in normalize_text(zakres.tekst):
            return Sprawdzenie(kod, "B", wymog, BLAD,
                               "Deklaracja powołuje się na nadmierne koszty, a nie ma oceny (a11y-ocena).")
        return Sprawdzenie(kod, "B", wymog, NIE_DOTYCZY, "Deklaracja nie powołuje się na nadmierne koszty.")

    if ident == "a11y-data-przeglad":
        sporzadzenie = _data((elementy.get("a11y-data-sporzadzenie") or [None])[0])
        if sporzadzenie is None:
            return Sprawdzenie(kod, "B", wymog, OSTRZEZENIE,
                               "Nie udało się odczytać daty sporządzenia – nie wiadomo, czy przegląd był już wymagany.")
        termin = date(sporzadzenie.year + 1, 3, 31)
        if dzis > termin:
            return Sprawdzenie(kod, "B", wymog, BLAD,
                               f"Deklaracja sporządzona {sporzadzenie.isoformat()} – pierwszy przegląd był wymagany "
                               f"do {termin.isoformat()} (art. 11), a brak daty przeglądu.")
        return Sprawdzenie(kod, "B", wymog, NIE_DOTYCZY,
                           f"Pierwszy przegląd wymagany do {termin.isoformat()}.")

    if ident == "a11y-aplikacje":
        if zakres.znajdz("Aplikacje mobilne") is not None:
            return Sprawdzenie(kod, "B", wymog, BLAD,
                               "Jest śródtytuł „Aplikacje mobilne”, ale bez section#a11y-aplikacje.")
        return Sprawdzenie(kod, "B", wymog, NIE_DOTYCZY,
                           "Deklaracja nie wymienia aplikacji mobilnych (nie da się sprawdzić, czy podmiot je ma).")

    return Sprawdzenie(kod, "B", wymog, NIE_DOTYCZY)


def _sekcja_c(zakres: _Zakres, stan: str | None, elementy: dict[str, list[_Element]]) -> list[Sprawdzenie]:
    wyniki: list[Sprawdzenie] = []
    tytul = zakres.tytul
    poziom_tytulu = tytul.poziom if tytul else 1

    for tekst, wymagany, uwaga in NAGLOWKI:
        kod = _KOD_NAGLOWKA[tekst]
        wymog = f"Śródtytuł „{tekst}”" + (f" ({uwaga})" if uwaga else "")
        naglowek = tytul if tekst == _TYTUL else zakres.znajdz(tekst)

        if naglowek is not None:
            if tekst == _TYTUL:
                ok = naglowek.poziom <= 2
                oczekiwany = "h1 albo h2"
            else:
                poziom = poziom_tytulu + (2 if tekst in _PODSEKCJE else 1)
                ok = naglowek.poziom == poziom
                oczekiwany = f"h{min(poziom, 6)}"
            wyniki.append(Sprawdzenie(
                kod, "C", wymog, OK if ok else OSTRZEZENIE,
                "" if ok else f"Nagłówek „{naglowek.oryginal}” to h{naglowek.poziom}, oczekiwany {oczekiwany}.",
            ))
            continue

        wynik, powod = _brak_naglowka(tekst, wymagany, stan, elementy)
        if wynik in (BLAD, OSTRZEZENIE) and (podobny := zakres.podobny(tekst)) is not None:
            powod += f" Podobny nagłówek: „{podobny.oryginal}” – warunki wymagają brzmienia ze wzoru."
        wyniki.append(Sprawdzenie(kod, "C", wymog, wynik, powod))

    wyniki.append(_hierarchia(zakres))
    return wyniki


def _brak_naglowka(tekst: str, wymagany: bool, stan: str | None,
                   elementy: dict[str, list[_Element]]) -> tuple[str, str]:
    if tekst == _NIEDOSTEPNE:
        if stan in ("czesciowo_zgodna", "niezgodna"):
            return BLAD, f"Brak śródtytułu, a stan zgodności to „{stan.replace('_', ' ')}”."
        if stan is None:
            return OSTRZEZENIE, "Brak śródtytułu; nie udało się ustalić stanu zgodności."
        return NIE_DOTYCZY, "Strona deklaruje pełną zgodność."
    if tekst == "Aplikacje mobilne" and "a11y-aplikacje" in elementy:
        return BLAD, "Jest section#a11y-aplikacje, ale bez śródtytułu „Aplikacje mobilne”."
    if wymagany:
        return BLAD, "Brak wymaganego śródtytułu."
    if tekst == "Skróty klawiszowe":
        return NIE_DOTYCZY, "Wymagany tylko przy niestandardowych skrótach – nie da się sprawdzić automatycznie."
    return NIE_DOTYCZY, "Śródtytuł nieobowiązkowy."


def _hierarchia(zakres: _Zakres) -> Sprawdzenie:
    """C13: nagłówki deklaracji niżej niż tytuł, bez przeskakiwania poziomów (h2 -> h4)."""
    wymog = "Hierarchia nagłówków zachowana (sekcje niżej niż tytuł, bez przeskoków poziomów)"
    if zakres.tytul is None:
        return Sprawdzenie("C13", "C", wymog, OSTRZEZENIE, "Brak tytułu „Deklaracja dostępności” – nie sprawdzono.")
    przeskoki = [
        f"h{a.poziom} „{a.oryginal[:40]}” → h{b.poziom} „{b.oryginal[:40]}”"
        for a, b in zip(zakres.naglowki, zakres.naglowki[1:]) if b.poziom > a.poziom + 1
    ]
    if przeskoki:
        return Sprawdzenie("C13", "C", wymog, BLAD, "Przeskoki poziomów: " + "; ".join(przeskoki[:3]))
    return Sprawdzenie("C13", "C", wymog, OK)
