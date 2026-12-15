"""Walidator deklaracji dostępności v2 (F18): sekcje A, B, C i D checklisty (docs/deklaracja-checklista.md).

    from audytor.deklaracja.walidacja import waliduj_deklaracje

    wynik = waliduj_deklaracje(html_deklaracji, url="https://gmina.pl/deklaracja-dostepnosci",
                               adres_witryny="https://gmina.pl/")
    wynik.ocena            # "zgodna" | "z_uwagami" | "niezgodna"
    wynik.to_dict()        # gotowe do JSON i do pola `walidacja` w tabeli wynik_deklaracji

Co sprawdza (bez sieci, tylko HTML strony deklaracji):

- **A3** – deklaracja jest stroną HTML, a nie plikiem PDF/DOC; **A6** (v2) – deklaracja dotyczy sprawdzanej
  strony (adres w `a11y-url`, np. deklaracja BIP podpięta pod stronę główną gminy),
- **B** (v1) – identyfikatory `a11y-*` z warunków technicznych 2.0: obecność obowiązkowych i warunkowych (B1),
  unikalność (B2), element `<section>` przy procedurze, aplikacjach, architekturze i komunikacji (B3),
  identyfikatory ze starszej wersji warunków (B4), polskie znaki w identyfikatorach (B5), nieznane
  identyfikatory (B6 – tylko informacja),
- **C** (v1) – wymagane śródtytuły odwzorowane wiernie (C1–C12) i zachowana hierarchia nagłówków (C13),
- **D** (v2) – treść: formuły wstępu i stanu zgodności (D1, D2), lista niezgodności (D3), daty w `<time>`
  i ich kolejność (D4), coroczny przegląd do 31 marca (D5), sposób przygotowania (D6), kontakt (D7),
  procedura i link do RPO (D8), opis dostępności architektonicznej i komunikacyjnej (D9, D10), aplikacje (D11).

A4 (dostępność samej strony deklaracji – axe-core) dopisuje krok skanu (`worker/kroki/deklaracja.py`)
przez `dopisz_sprawdzenie`. Porównania z wynikami skanu (F19) walidator nie robi.
Każde sprawdzenie ma wynik: `ok`, `blad` (wymóg niespełniony), `ostrzezenie` (prawdopodobny problem albo
treść opisowa do weryfikacji przez człowieka), `nie_dotyczy` albo `info`.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from audytor.crawler.links import site_host

from .wymagania import (
    FORMULA_WSTEPU,
    FORMULY_STATUSU,
    IDENTYFIKATORY,
    IDENTYFIKATORY_PRZESTARZALE,
    NAGLOWKI,
    OBOWIAZKOWY,
    OPCJONALNY,
    WERSJA_WARUNKOW,
    WSZYSTKIE_ZNANE_ID,
)
from .wyszukiwanie import is_document, normalize_text

WERSJA_WALIDATORA = "2"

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

# Stan zgodności do opisów dla ludzi (wartości pola stan_zgodnosci są bez polskich znaków).
NAZWY_STANOW = {"zgodna": "w pełni zgodna", "czesciowo_zgodna": "częściowo zgodna", "niezgodna": "niezgodna"}

_MIESIACE = {m: i for i, m in enumerate(
    ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "wrzesnia",
     "pazdziernika", "listopada", "grudnia"], start=1)}


@dataclass
class Sprawdzenie:
    kod: str            # np. "B1 a11y-wstep", "C4", "D4 a11y-data-publikacja"
    sekcja: str         # "A" | "B" | "C" | "D"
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
    rodzaj_podmiotu: str | None = None  # publiczny | prywatny | nieznany – dopisuje przebieg skanu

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

    @classmethod
    def z_dict(cls, data: dict) -> WynikWalidacji:
        """Odtworzenie z `to_dict()` (np. z bazy) – pola wyliczane są pomijane."""
        return cls(
            url=data.get("url"), sprawdzono=data["sprawdzono"], struktura=data["struktura"],
            stan_zgodnosci=data.get("stan_zgodnosci"),
            sprawdzenia=[Sprawdzenie(**s) for s in data.get("sprawdzenia", [])],
            wersja_walidatora=data.get("wersja_walidatora", WERSJA_WALIDATORA),
            wersja_warunkow=data.get("wersja_warunkow", WERSJA_WARUNKOW),
            rodzaj_podmiotu=data.get("rodzaj_podmiotu"),
        )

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
    linki: list[str] = field(default_factory=list)   # href linków wewnątrz elementu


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
        self.linki: list[list[str]] = [[]]        # linki[i + 1] = href linków pod nagłówkiem i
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
        if tag == "a" and a.get("href", "").strip() and not self._pomijaj:
            href = a["href"].strip()
            self.linki[-1].append(href)
            for _, otwarty, _ in self._stos:
                if otwarty is not None:
                    otwarty.linki.append(href)
            if element is not None:
                element.linki.append(href)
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
        self.linki.append([])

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
def data_z_tekstu(tekst: str) -> date | None:
    """Data z tekstu: rrrr-mm-dd, dd.mm.rrrr albo „5 lutego 2020 r.” (None – brak albo niepoprawna)."""
    if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", tekst):
        r, mies, d = (int(x) for x in m.groups())
    elif m := re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", tekst):
        d, mies, r = (int(x) for x in m.groups())
    elif m := re.search(r"\b(\d{1,2})\s+([a-z]+)\s+(\d{4})\b", normalize_text(tekst)):
        if m.group(2) not in _MIESIACE:
            return None
        d, mies, r = int(m.group(1)), _MIESIACE[m.group(2)], int(m.group(3))
    else:
        return None
    try:
        return date(r, mies, d)
    except ValueError:
        return None


def _data(element: _Element | None) -> date | None:
    """Data z atrybutu datetime albo z tekstu elementu."""
    if element is None:
        return None
    return data_z_tekstu(element.attrs.get("datetime", "")) or data_z_tekstu(element.tekst)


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
    """A3: deklaracja w PDF/DOC zamiast strony HTML (rozszerzenie adresu albo początek pliku)."""
    return is_document(url or "", html)


# --- walidacja ------------------------------------------------------------------------------
def waliduj_deklaracje(html: str, url: str | None = None, dzis: date | None = None, *,
                       adres_witryny: str | None = None, dokument: bool = False) -> WynikWalidacji:
    """Sprawdza stronę deklaracji według checklisty (A3, A6, B, C, D). Nie używa sieci.

    `adres_witryny` – strona, której deklaracja ma dotyczyć (A6; bez niego A6 nie jest sprawdzane).
    `dokument` – pod adresem był plik PDF/DOC (wyszukiwanie wie to z odpowiedzi serwera).
    """
    dzis = dzis or date.today()
    if dokument or jest_dokumentem(url, html):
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
    if adres_witryny:
        sprawdzenia.append(_dotyczy_strony(elementy, url, adres_witryny))
    sprawdzenia += _sekcja_d(elementy, zakres, stan, dzis)
    return WynikWalidacji(url, dzis.isoformat(), struktura, stan, sprawdzenia)


def dopisz_sprawdzenie(walidacja: dict, sprawdzenie: Sprawdzenie) -> dict:
    """Dopisuje sprawdzenie do wyniku z `to_dict()` i przelicza ocenę oraz podsumowanie (np. A4 w kroku skanu)."""
    wynik = WynikWalidacji.z_dict(walidacja)
    wynik.sprawdzenia = [s for s in wynik.sprawdzenia if s.kod != sprawdzenie.kod] + [sprawdzenie]
    return wynik.to_dict()


class _Zakres:
    """Nagłówki i tekst samej deklaracji: od tytułu do ostatniego rozpoznanego śródtytułu.

    Menu i stopka strony (z własnymi nagłówkami) zostają poza zakresem. Gdy tytułu nie ma,
    zakresem jest cała strona.
    """

    def __init__(self, parser: _Struktura) -> None:
        self._parser = parser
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
        # Podsekcje ostatniego rozpoznanego śródtytułu też należą do deklaracji (np. h3 pod „Dostępność
        # architektoniczna”); stopka strony zaczyna się nagłówkiem tego samego albo wyższego poziomu.
        if naglowki and koniec > start:
            poziom_konca = naglowki[koniec].poziom
            while koniec + 1 < len(naglowki) and naglowki[koniec + 1].poziom > poziom_konca:
                koniec += 1
        self.naglowki = naglowki[start:koniec + 1] if naglowki else []
        # tekst i linki pod nagłówkami z zakresu; dla strony bez nagłówków – cała strona
        kawalki = parser.teksty[start + 1:koniec + 2] if naglowki else parser.teksty
        self.tekst = " ".join(" ".join(k) for k in kawalki)
        linki = parser.linki[start + 1:koniec + 2] if naglowki else parser.linki
        self.linki = [href for k in linki for href in k]

    def znajdz(self, wzorzec: str) -> _Naglowek | None:
        return next((n for n in self.naglowki if _pasuje(n.tekst, wzorzec)), None)

    def sekcja(self, naglowek: _Naglowek) -> tuple[str, str, list[str]]:
        """Tekst, podtytuły i linki pod nagłówkiem – z podsekcjami, do następnego nagłówka tego samego poziomu."""
        wszystkie = self._parser.naglowki
        i = next(k for k, n in enumerate(wszystkie) if n is naglowek)
        j = next((k for k in range(i + 1, len(wszystkie)) if wszystkie[k].poziom <= naglowek.poziom),
                 len(wszystkie))
        tekst = " ".join(" ".join(self._parser.teksty[k + 1]) for k in range(i, j))
        podtytuly = " ".join(wszystkie[k].oryginal for k in range(i + 1, j))
        linki = [href for k in range(i, j) for href in self._parser.linki[k + 1]]
        return tekst, podtytuly, linki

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
            return BLAD, f"Brak śródtytułu, a stan zgodności to „{NAZWY_STANOW[stan]}”."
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


# --- A6: deklaracja dotyczy sprawdzanej strony ------------------------------------------------
_DOMENA = re.compile(r"\b((?:[a-z0-9-]+\.)+[a-z]{2,})\b")


def _host_z_elementu(element: _Element, url: str | None) -> str:
    """Host strony z a11y-url: z href linku (względny – wobec adresu deklaracji), adresu albo domeny w tekście."""
    for href in [element.attrs.get("href", ""), *element.linki]:
        href = href.strip()
        if href.lower().startswith(("http://", "https://")):
            return site_host(href)
        if href and url and not href.lower().startswith(("mailto:", "tel:", "javascript:", "#")):
            return site_host(urljoin(url, href))
    tekst = element.tekst.strip().lower()
    if m := re.search(r"https?://\S+", tekst):
        return site_host(m.group(0))
    if m := _DOMENA.search(tekst):
        return site_host("https://" + m.group(1))
    return ""


def _dotyczy_strony(elementy: dict[str, list[_Element]], url: str | None, adres_witryny: str) -> Sprawdzenie:
    wymog = "Deklaracja dotyczy sprawdzanej strony (adres w a11y-url)"
    witryna = site_host(adres_witryny)
    if "a11y-url" not in elementy:
        return Sprawdzenie("A6", "A", wymog, NIE_DOTYCZY, "Brak a11y-url – zob. B1.")
    host = _host_z_elementu(elementy["a11y-url"][0], url)
    if not host:
        return Sprawdzenie("A6", "A", wymog, OSTRZEZENIE, "Nie udało się odczytać adresu strony z a11y-url.")
    inna_domena = url is not None and site_host(url) != witryna
    if host == witryna:
        uwaga = f"Deklaracja opublikowana na innej domenie ({site_host(url or '')})." if inna_domena else ""
        return Sprawdzenie("A6", "A", wymog, OK, uwaga)
    szczegoly = f"Deklaracja dotyczy strony {host}, a sprawdzana jest {witryna}."
    if "bip" in host.split("."):
        szczegoly += " To deklaracja BIP – strona główna potrzebuje własnej deklaracji (art. 10)."
    return Sprawdzenie("A6", "A", wymog, BLAD, szczegoly)


# --- D: treść deklaracji ----------------------------------------------------------------------
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_EMAIL_UKRYTY = re.compile(r"[(\[]\s*at\s*[)\]]|\bmalpa\b|\bkropka\b|\[dot\]|\(dot\)")
_ZAKRESY = {"strony internetowej", "strona internetowa", "aplikacji mobilnej", "aplikacja mobilna"}
_TEMATY_ARCHITEKTURY: tuple[tuple[str, str], ...] = (
    ("wejście do budynku", r"wejsc|wejsci"),
    ("schody, winda albo pochylnia", r"wind|schod|pochyl|podjazd|platform"),
    ("pętla indukcyjna", r"petl\w*\s+indukcyjn"),
    ("miejsca parkingowe", r"parking|miejsc\w*\s+postojow|miejsc\w*\s+parkingow|koperty?\b"),
    ("pies asystujący", r"\bps\w*\s+asystuj|\bpies\s+asystuj"),
    ("tłumacz PJM", r"migow|\bpjm\b|tlumacz"),
)
_PJM = re.compile(r"migow|\bpjm\b|tlumacz")
_NAGLOWEK_ELEMENTU = re.compile(r"^h[1-6]$")


def _element(elementy: dict[str, list[_Element]], ident: str) -> _Element | None:
    return (elementy.get(ident) or [None])[0]


def _tresc_sekcji(elementy: dict[str, list[_Element]], zakres: _Zakres, ident: str,
                  naglowek: str) -> tuple[str, list[str]] | None:
    """Tekst (znormalizowany) i linki sekcji: element `ident`, a gdy go nie ma – sekcja pod śródtytułem.

    Stary wzór kładzie identyfikator na samym nagłówku (<h2 id="a11y-architektura">) – wtedy bierzemy
    tekst pod tym nagłówkiem.
    """
    e = _element(elementy, ident)
    if e is not None and not _NAGLOWEK_ELEMENTU.match(e.tag):
        return normalize_text(e.tekst), e.linki
    n = None
    if e is not None:
        tekst_e = _norm_naglowek(e.tekst)
        n = next((x for x in zakres.naglowki if x.tekst == tekst_e), None)
    n = n or zakres.znajdz(naglowek)
    if n is None:
        return None
    tekst, podtytuly, linki = zakres.sekcja(n)
    return normalize_text(f"{podtytuly} {tekst}"), linki


def _sekcja_d(elementy: dict[str, list[_Element]], zakres: _Zakres, stan: str | None,
              dzis: date) -> list[Sprawdzenie]:
    wyniki: list[Sprawdzenie] = []
    wyniki += _wstep(elementy, zakres)
    wyniki.append(_formula_stanu(elementy, zakres))
    wyniki.append(_lista_niezgodnosci(zakres, stan))
    wyniki += _daty(elementy, dzis)
    wyniki.append(_przeglad(elementy, dzis))
    wyniki.append(_sposob_przygotowania(zakres))
    wyniki += _kontakt(elementy)
    wyniki += _procedura(elementy, zakres)
    wyniki.append(_architektura(elementy, zakres))
    wyniki.append(_komunikacja(elementy, zakres))
    wyniki.append(_aplikacje(elementy, zakres))
    return wyniki


def _wstep(elementy: dict[str, list[_Element]], zakres: _Zakres) -> list[Sprawdzenie]:
    """D1: formuła wstępu ze wzoru i rodzaj rozwiązania w a11y-zakres."""
    e = _element(elementy, "a11y-wstep")
    tekst = normalize_text(e.tekst if e is not None else zakres.tekst)
    braki = []
    if normalize_text(FORMULA_WSTEPU) not in tekst:
        braki.append(f"„{FORMULA_WSTEPU}”")
    if "4 kwietnia 2019" not in tekst:
        braki.append("odwołania do ustawy z dnia 4 kwietnia 2019 r.")
    wymog = "Oświadczenie wstępne według wzoru (podmiot zobowiązuje się zapewnić dostępność… zgodnie z ustawą)"
    wyniki = [Sprawdzenie("D1", "D", wymog, BLAD if braki else OK,
                          ("Brak " + " i ".join(braki) + ".") if braki else "")]
    zakres_el = _element(elementy, "a11y-zakres")
    if zakres_el is not None:
        wartosc = normalize_text(zakres_el.tekst)
        wyniki.append(Sprawdzenie(
            "D1 a11y-zakres", "D", "a11y-zakres to „strona internetowa” albo „aplikacja mobilna”",
            OK if wartosc in _ZAKRESY else OSTRZEZENIE,
            "" if wartosc in _ZAKRESY else f"Jest „{zakres_el.tekst.strip()[:60]}”.",
        ))
    return wyniki


def _formula_stanu(elementy: dict[str, list[_Element]], zakres: _Zakres) -> Sprawdzenie:
    """D2: dokładnie jedna z trzech formuł stanu zgodności."""
    e = _element(elementy, "a11y-status")
    zrodlo = e.tekst if e is not None and e.tekst.strip() else zakres.tekst
    tekst = normalize_text(zrodlo)
    formuly = [stan for stan, f in FORMULY_STATUSU.items() if normalize_text(f) in tekst]
    wymog = "Stan zgodności jedną z formuł: „jest w pełni zgodna / częściowo zgodna / niezgodna z załącznikiem…”"
    if len(formuly) == 1:
        return Sprawdzenie("D2", "D", wymog, OK)
    if formuly:
        return Sprawdzenie("D2", "D", wymog, BLAD, "Kilka różnych formuł stanu: " + ", ".join(formuly) + ".")
    rozpoznany = stan_zgodnosci(zrodlo)
    szczegoly = "Brak formuły ze wzoru."
    if rozpoznany:
        szczegoly += f" Stan podany inaczej (rozpoznano: {NAZWY_STANOW[rozpoznany]})."
    return Sprawdzenie("D2", "D", wymog, BLAD, szczegoly)


def _lista_niezgodnosci(zakres: _Zakres, stan: str | None) -> Sprawdzenie:
    """D3: przy stanie „częściowo zgodna” / „niezgodna” – wymienione niezgodności i wyłączenia."""
    wymog = "Przy stanie częściowo zgodna / niezgodna: lista niezgodności i wyłączeń"
    if stan not in ("czesciowo_zgodna", "niezgodna"):
        powod = "Strona deklaruje pełną zgodność." if stan == "zgodna" else "Nie ustalono stanu zgodności."
        return Sprawdzenie("D3", "D", wymog, NIE_DOTYCZY, powod)
    n = zakres.znajdz(_NIEDOSTEPNE)
    if n is None:
        return Sprawdzenie("D3", "D", wymog, NIE_DOTYCZY, "Brak śródtytułu „Niedostępne treści” – zob. C3.")
    tekst, _, _ = zakres.sekcja(n)
    if len(tekst.split()) < 3:
        return Sprawdzenie("D3", "D", wymog, BLAD, "Sekcja „Niedostępne treści” jest pusta.")
    return Sprawdzenie("D3", "D", wymog, OK)


def _daty(elementy: dict[str, list[_Element]], dzis: date) -> list[Sprawdzenie]:
    """D4: daty w <time datetime="rrrr-mm-dd">, zgodne z tekstem, nie z przyszłości; kolejność dat."""
    wyniki = []
    for ident in ID_DAT:
        e = _element(elementy, ident)
        if e is None:
            continue                      # brak identyfikatora zgłasza B1
        kod, wymog = f"D4 {ident}", f"{ident}: element <time datetime=\"rrrr-mm-dd\">, data poprawna"
        if e.tag != "time":
            odczytana = _data(e)
            dopisek = f" (odczytano {odczytana.isoformat()})" if odczytana else ""
            wyniki.append(Sprawdzenie(kod, "D", wymog, BLAD, f"Data na elemencie <{e.tag}> zamiast <time>{dopisek}."))
            continue
        atrybut = e.attrs.get("datetime", "").strip()
        z_atrybutu = data_z_tekstu(atrybut) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", atrybut) else None
        if z_atrybutu is None:
            wyniki.append(Sprawdzenie(kod, "D", wymog, BLAD, f"datetime=„{atrybut}” to nie data rrrr-mm-dd."))
            continue
        z_tekstu = data_z_tekstu(e.tekst)
        if z_tekstu is not None and z_tekstu != z_atrybutu:
            wyniki.append(Sprawdzenie(kod, "D", wymog, BLAD,
                                      f"Tekst ({z_tekstu.isoformat()}) i datetime ({atrybut}) to różne daty."))
        elif z_atrybutu > dzis:
            wyniki.append(Sprawdzenie(kod, "D", wymog, BLAD, f"Data z przyszłości: {atrybut}."))
        else:
            wyniki.append(Sprawdzenie(kod, "D", wymog, OK))

    pary = [("a11y-data-publikacja", "a11y-data-aktualizacja", "aktualizacja przed publikacją"),
            ("a11y-data-sporzadzenie", "a11y-data-przeglad", "przegląd przed sporządzeniem")]
    bledy, sprawdzone = [], 0
    for wczesniej, pozniej, opis in pary:
        a, b = _data(_element(elementy, wczesniej)), _data(_element(elementy, pozniej))
        if a is None or b is None:
            continue
        sprawdzone += 1
        if b < a:
            bledy.append(f"{opis} ({b.isoformat()} < {a.isoformat()})")
    wymog = "Kolejność dat: aktualizacja nie przed publikacją, przegląd nie przed sporządzeniem"
    if not sprawdzone:
        wyniki.append(Sprawdzenie("D4 kolejnosc", "D", wymog, NIE_DOTYCZY, "Brak par dat do porównania."))
    else:
        wyniki.append(Sprawdzenie("D4 kolejnosc", "D", wymog, BLAD if bledy else OK,
                                  ("Niepoprawna kolejność: " + "; ".join(bledy) + ".") if bledy else ""))
    return wyniki


def termin_przegladu(dzis: date) -> tuple[date, date]:
    """Okno ostatniego wymaganego przeglądu (art. 11: co roku do 31 marca): (od, do) według daty `dzis`.

    Np. 29.11.2026 -> (2025-04-01, 2026-03-31): przegląd z tego okna albo późniejszy jest aktualny.
    """
    rok = dzis.year if dzis > date(dzis.year, 3, 31) else dzis.year - 1
    return date(rok - 1, 4, 1), date(rok, 3, 31)


def _przeglad(elementy: dict[str, list[_Element]], dzis: date) -> Sprawdzenie:
    """D5: deklaracja przejrzana w ostatnim rocznym cyklu (sporządzona w nim też się liczy)."""
    wymog = "Coroczny przegląd deklaracji do 31 marca (art. 11) – data przeglądu aktualna"
    daty = [d for d in (_data(_element(elementy, "a11y-data-przeglad")),
                        _data(_element(elementy, "a11y-data-sporzadzenie"))) if d is not None]
    if not daty:
        return Sprawdzenie("D5", "D", wymog, OSTRZEZENIE, "Nie udało się odczytać daty sporządzenia ani przeglądu.")
    ostatnia = max(daty)
    od, do = termin_przegladu(dzis)
    if ostatnia >= od:
        nastepny = date(do.year + 1, 3, 31)
        return Sprawdzenie("D5", "D", wymog, OK,
                           f"Ostatnia data: {ostatnia.isoformat()}; kolejny przegląd do {nastepny.isoformat()}.")
    return Sprawdzenie("D5", "D", wymog, BLAD,
                       f"Ostatni przegląd (albo sporządzenie): {ostatnia.isoformat()} – wymagany przegląd "
                       f"między {od.isoformat()} a {do.isoformat()}.")


def _sposob_przygotowania(zakres: _Zakres) -> Sprawdzenie:
    """D6: samoocena albo badanie podmiotu zewnętrznego (treść opisowa – tylko ostrzeżenie)."""
    wymog = "Sposób przygotowania deklaracji: samoocena albo badanie podmiotu zewnętrznego"
    n = zakres.znajdz(_PRZYGOTOWANIE)
    tekst = normalize_text(" ".join(zakres.sekcja(n)[:2]) if n is not None else zakres.tekst)
    if "samoocen" in tekst:
        return Sprawdzenie("D6", "D", wymog, OK, "Samoocena.")
    if re.search(r"badani|audyt|podmiot\w*\s+zewnetrzn|firm[aeyę]?\b", tekst):
        return Sprawdzenie("D6", "D", wymog, OK, "Badanie zewnętrzne.")
    return Sprawdzenie("D6", "D", wymog, OSTRZEZENIE,
                       "Do weryfikacji – nie podano, czy to samoocena, czy badanie podmiotu zewnętrznego.")


def _kontakt(elementy: dict[str, list[_Element]]) -> list[Sprawdzenie]:
    """D7: osoba lub komórka, poprawny e-mail (link mailto:), numer telefonu."""
    wyniki = []
    kontakt = _element(elementy, "a11y-kontakt")
    if kontakt is not None:
        pusty = len(kontakt.tekst.strip()) < 3
        wyniki.append(Sprawdzenie("D7 a11y-kontakt", "D", "Kontakt: osoba albo komórka",
                                  BLAD if pusty else OK, "Pusty element." if pusty else ""))
    email = _element(elementy, "a11y-email")
    if email is not None:
        linki = [email.attrs.get("href", "")] + email.linki
        adresy = _EMAIL.findall(email.tekst + " " + " ".join(linki))
        wymog = "Kontakt: poprawny adres e-mail"
        if not adresy and _EMAIL_UKRYTY.search(normalize_text(email.tekst + " " + " ".join(linki))):
            wyniki.append(Sprawdzenie("D7 a11y-email", "D", wymog, OSTRZEZENIE,
                                      "Do weryfikacji – adres zapisany w formie chronionej przed spamem "
                                      f"(„{email.tekst.strip()[-50:]}”), nieczytelnej dla programów."))
        elif not adresy:
            wyniki.append(Sprawdzenie("D7 a11y-email", "D", wymog, BLAD, "Brak poprawnego adresu e-mail."))
        elif email.tag == "a" and not email.attrs.get("href", "").lower().startswith("mailto:"):
            wyniki.append(Sprawdzenie("D7 a11y-email", "D", wymog, OSTRZEZENIE, "Link e-mail bez „mailto:”."))
        else:
            wyniki.append(Sprawdzenie("D7 a11y-email", "D", wymog, OK))
    telefon = _element(elementy, "a11y-telefon")
    if telefon is not None:
        cyfry = re.sub(r"\D", "", telefon.tekst + " " + telefon.attrs.get("href", ""))
        za_malo = len(cyfry) < 9
        wyniki.append(Sprawdzenie("D7 a11y-telefon", "D", "Kontakt: numer telefonu (co najmniej 9 cyfr)",
                                  BLAD if za_malo else OK,
                                  f"Jest „{telefon.tekst.strip()[:40]}”." if za_malo else ""))
    return wyniki


def _procedura(elementy: dict[str, list[_Element]], zakres: _Zakres) -> list[Sprawdzenie]:
    """D8: procedura z art. 18 – prawo do żądania i skargi, terminy 7 dni / 2 miesiące, link do RPO."""
    zrodlo = _tresc_sekcji(elementy, zakres, "a11y-procedura", "Obsługa wniosków i skarg związanych z dostępnością")
    if zrodlo is None:
        return [Sprawdzenie("D8", "D", "Procedura wniosków i skarg (art. 18)", NIE_DOTYCZY,
                            "Brak sekcji procedury – zob. B1 a11y-procedura i C8.")]
    tekst, linki = zrodlo
    cala = normalize_text(zakres.tekst)       # część deklaracji wpisuje terminy w „Informacje zwrotne…”
    poza = " (poza sekcją procedury)"
    wyniki = []

    def rpo(hrefs: list[str]) -> bool:
        return any((urlsplit(h).hostname or "").lower().endswith("rpo.gov.pl") for h in hrefs)

    wymog = "Procedura: link do Rzecznika Praw Obywatelskich"
    if rpo(linki):
        wyniki.append(Sprawdzenie("D8 rpo", "D", wymog, OK))
    elif rpo(zakres.linki):
        wyniki.append(Sprawdzenie("D8 rpo", "D", wymog, OK, "Link do RPO" + poza + "."))
    elif "rzecznik" in tekst or "rzecznik" in cala:
        wyniki.append(Sprawdzenie("D8 rpo", "D", wymog, BLAD, "Jest wzmianka o RPO, ale bez linku do rpo.gov.pl."))
    else:
        wyniki.append(Sprawdzenie("D8 rpo", "D", wymog, BLAD, "Brak informacji o RPO i linku do rpo.gov.pl."))

    wyniki.append(_wzmianki(
        "D8 terminy", "Procedura: terminy 7 dni i najpóźniej 2 miesiące", tekst, cala,
        (("termin 7 dni", r"\b(7|siedmiu)\s+dni"), ("wydłużenie do 2 miesięcy", r"\b(2|dwoch|dwa)\s+miesi"))))
    wyniki.append(_wzmianki(
        "D8 prawa", "Procedura: prawo do żądania dostępności i do skargi", tekst, cala,
        (("prawo do żądania dostępności", r"zada[nc]|zazada"), ("prawo do skargi", r"skarg"))))
    return wyniki


def _wzmianki(kod: str, wymog: str, tekst: str, cala: str, wzorce: tuple[tuple[str, str], ...]) -> Sprawdzenie:
    """Słowa kluczowe najpierw w sekcji, potem w całej deklaracji – brak to ostrzeżenie (treść do weryfikacji)."""
    braki = [opis for opis, wzor in wzorce if not re.search(wzor, tekst) and not re.search(wzor, cala)]
    if braki:
        return Sprawdzenie(kod, "D", wymog, OSTRZEZENIE, "Do weryfikacji – brak wzmianki: " + ", ".join(braki) + ".")
    poza = [opis for opis, wzor in wzorce if not re.search(wzor, tekst)]
    return Sprawdzenie(kod, "D", wymog, OK, ("Poza sekcją procedury: " + ", ".join(poza) + ".") if poza else "")


def _architektura(elementy: dict[str, list[_Element]], zakres: _Zakres) -> Sprawdzenie:
    """D9: opis dostępności architektonicznej (albo link a11y-architektura-url) – treść do weryfikacji."""
    wymog = "Dostępność architektoniczna: wejście, bariery, pętla, parking, pies asystujący, PJM"
    if "a11y-architektura-url" in elementy:
        return Sprawdzenie("D9", "D", wymog, OK, "Opis na osobnej stronie (a11y-architektura-url).")
    zrodlo = _tresc_sekcji(elementy, zakres, "a11y-architektura", "Dostępność architektoniczna")
    if zrodlo is None:
        return Sprawdzenie("D9", "D", wymog, NIE_DOTYCZY, "Brak sekcji – zob. B1 i C11.")
    braki = [temat for temat, wzor in _TEMATY_ARCHITEKTURY if not re.search(wzor, zrodlo[0])]
    if len(braki) >= 2:
        return Sprawdzenie("D9", "D", wymog, OSTRZEZENIE, "Do weryfikacji – brak wzmianki o: " + ", ".join(braki) + ".")
    return Sprawdzenie("D9", "D", wymog, OK, ("Bez wzmianki o: " + braki[0] + ".") if braki else "")


def _komunikacja(elementy: dict[str, list[_Element]], zakres: _Zakres) -> Sprawdzenie:
    """D10: informacja o tłumaczu polskiego języka migowego."""
    wymog = "Dostępność komunikacyjno-informacyjna: tłumacz polskiego języka migowego"
    zrodlo = _tresc_sekcji(elementy, zakres, "a11y-komunikacja", "Dostępność komunikacyjno-informacyjna")
    if zrodlo is None:
        return Sprawdzenie("D10", "D", wymog, NIE_DOTYCZY, "Brak sekcji – zob. B1 i C12.")
    if _PJM.search(zrodlo[0]):
        return Sprawdzenie("D10", "D", wymog, OK)
    return Sprawdzenie("D10", "D", wymog, OSTRZEZENIE, "Do weryfikacji – brak informacji o tłumaczu PJM.")


def _aplikacje(elementy: dict[str, list[_Element]], zakres: _Zakres) -> Sprawdzenie:
    """D11: przy sekcji aplikacji – linki do deklaracji aplikacji (albo informacja, że ich nie ma)."""
    wymog = "Aplikacje mobilne: linki do ich deklaracji dostępności"
    zrodlo = _tresc_sekcji(elementy, zakres, "a11y-aplikacje", "Aplikacje mobilne")
    if zrodlo is None:
        return Sprawdzenie("D11", "D", wymog, NIE_DOTYCZY, "Deklaracja nie wymienia aplikacji mobilnych.")
    tekst, linki = zrodlo
    if re.search(r"\bnie\s+(posiada|udostepnia|ma)\b|brak\s+aplikacji", tekst):
        return Sprawdzenie("D11", "D", wymog, OK, "Podmiot nie ma aplikacji mobilnych.")
    if linki:
        return Sprawdzenie("D11", "D", wymog, OK)
    return Sprawdzenie("D11", "D", wymog, OSTRZEZENIE, "Do weryfikacji – sekcja aplikacji bez linków.")
