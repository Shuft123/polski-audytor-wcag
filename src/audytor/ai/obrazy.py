"""Wyciąganie obrazów z migawki strony (`dom.html`) do oceny altu (F9) – bez przeglądarki.

Dla każdego `<img>` (oraz `<input type="image">`) zbiera to, czego potrzebuje ocena i wspólny format
wyniku: alt (z rozróżnieniem brak/pusty), selektor CSS, fragment HTML, czy obraz jest w linku/przycisku,
tekst tego linku bez obrazu i tekst wokół obrazu. Parser: `html.parser` z biblioteki standardowej.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from pathlib import Path

# Elementy bez znacznika zamykającego.
_PUSTE = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
          "track", "wbr"}
# Treść tych elementów nie jest tekstem strony.
_BEZ_TEKSTU = {"script", "style", "noscript", "template", "svg"}
# Elementy blokowe – granica „tekstu wokół obrazu”.
_BLOKOWE = {"p", "li", "td", "th", "figure", "section", "article", "header", "footer", "nav", "aside",
            "main", "div", "h1", "h2", "h3", "h4", "h5", "h6", "dd", "dt", "form", "blockquote"}
_INTERAKTYWNE = {"a", "button"}
_SPACJE = re.compile(r"\s+")
_ID_CSS = re.compile(r"^[A-Za-z_][\w-]*$")

MAX_KONTEKST = 300   # znaków tekstu wokół obrazu przekazywanych do modelu


@dataclass(eq=False)   # porównanie po tożsamości – węzły znają rodzica, głębokie == by się zapętliło
class Wezel:
    tag: str
    atrybuty: dict[str, str | None]
    rodzic: Wezel | None = None
    dzieci: list[Wezel | str] = field(default_factory=list)

    def tekst(self) -> str:
        if self.tag in _BEZ_TEKSTU:
            return ""
        czesci = [d if isinstance(d, str) else d.tekst() for d in self.dzieci]
        return _SPACJE.sub(" ", " ".join(czesci)).strip()

    def elementy(self) -> list[Wezel]:
        return [d for d in self.dzieci if isinstance(d, Wezel)]

    def przodkowie(self):
        w = self.rodzic
        while w is not None:
            yield w
            w = w.rodzic


class _Budowniczy(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.korzen = Wezel("#document", {})
        self._biezacy = self.korzen

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        wezel = Wezel(tag, dict(attrs), self._biezacy)
        self._biezacy.dzieci.append(wezel)
        if tag not in _PUSTE:
            self._biezacy = wezel

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._biezacy.dzieci.append(Wezel(tag, dict(attrs), self._biezacy))

    def handle_endtag(self, tag: str) -> None:
        # Zamykamy najbliższy otwarty element o tej nazwie (HTML bywa niedomknięty).
        w: Wezel | None = self._biezacy
        while w is not None and w.tag != tag:
            w = w.rodzic
        if w is not None and w.rodzic is not None:
            self._biezacy = w.rodzic

    def handle_data(self, data: str) -> None:
        self._biezacy.dzieci.append(data)


@dataclass
class ObrazNaStronie:
    """Jeden obraz z migawki z kontekstem potrzebnym do oceny."""

    selektor: str
    fragment_html: str
    alt: str | None             # None = brak atrybutu, "" = pusty alt
    src: str
    w_linku: bool               # obraz jest w <a href> albo <button> (albo sam jest <input type="image">)
    tekst_linku: str | None     # nazwa linku/przycisku bez obrazu (tekst, aria-label, title); None = nie w linku
    kontekst: str               # tekst wokół obrazu (podpis figure, tekst bloku)
    ukryty: bool = False        # aria-hidden="true" / role="presentation" – pomijany w ocenie


def _selektor(wezel: Wezel, unikalne_id: set[str]) -> str:
    """Selektor CSS: od najbliższego przodka z unikalnym id, dalej `tag:nth-of-type(n)`."""
    czesci: list[str] = []
    w: Wezel | None = wezel
    while w is not None and w.tag != "#document":
        ident = w.atrybuty.get("id")
        if ident in unikalne_id:
            czesci.append(f"#{ident}")
            break
        if w.rodzic is None:
            break
        rodzenstwo = [e for e in w.rodzic.elementy() if e.tag == w.tag]
        if len(rodzenstwo) > 1:
            czesci.append(f"{w.tag}:nth-of-type({rodzenstwo.index(w) + 1})")
        else:
            czesci.append(w.tag)
        w = w.rodzic
    return " > ".join(reversed(czesci))


def _html(wezel: Wezel) -> str:
    atr = "".join(f' {k}="{escape(v, quote=True)}"' if v is not None else f" {k}" for k, v in wezel.atrybuty.items())
    return f"<{wezel.tag}{atr}>"


def _tekst_bez(wezel: Wezel, pominiety: Wezel) -> str:
    if wezel is pominiety or wezel.tag in _BEZ_TEKSTU:
        return ""
    czesci = [d if isinstance(d, str) else _tekst_bez(d, pominiety) for d in wezel.dzieci]
    return _SPACJE.sub(" ", " ".join(czesci)).strip()


def _nazwa_interaktywnego(element: Wezel, obraz: Wezel) -> str:
    nazwa = element.atrybuty.get("aria-label") or ""
    nazwa = nazwa.strip() or _tekst_bez(element, obraz)
    if not nazwa:
        # Inne obrazy w tym samym linku też nadają mu nazwę.
        for potomek in _potomkowie(element):
            alt_innego = (potomek.atrybuty.get("alt") or "").strip()
            if potomek is not obraz and potomek.tag == "img" and alt_innego:
                nazwa = alt_innego
                break
    return nazwa or (element.atrybuty.get("title") or "").strip()


def _potomkowie(wezel: Wezel):
    for d in wezel.elementy():
        yield d
        yield from _potomkowie(d)


def _kontekst(obraz: Wezel) -> str:
    for przodek in obraz.przodkowie():
        if przodek.tag == "figure":
            podpis = next((e for e in _potomkowie(przodek) if e.tag == "figcaption"), None)
            if podpis is not None and podpis.tekst():
                return podpis.tekst()[:MAX_KONTEKST]
    for przodek in obraz.przodkowie():
        if przodek.tag in _BLOKOWE:
            tekst = przodek.tekst()
            if tekst:
                return tekst[:MAX_KONTEKST]
    return ""


def wyciagnij_obrazy(html: str) -> list[ObrazNaStronie]:
    """Wszystkie obrazy z dokumentu HTML w kolejności występowania."""
    b = _Budowniczy()
    b.feed(html)
    b.close()
    licznik_id = Counter(w.atrybuty.get("id") for w in _potomkowie(b.korzen))
    unikalne_id = {i for i, n in licznik_id.items() if i and n == 1 and _ID_CSS.match(i)}
    wynik: list[ObrazNaStronie] = []
    for w in _potomkowie(b.korzen):
        jest_input = w.tag == "input" and (w.atrybuty.get("type") or "").lower() == "image"
        if w.tag != "img" and not jest_input:
            continue
        if any(p.tag in _BEZ_TEKSTU for p in w.przodkowie()):
            continue
        interaktywny = None if not jest_input else w
        if interaktywny is None:
            interaktywny = next((p for p in w.przodkowie()
                                 if p.tag in _INTERAKTYWNE and (p.tag == "button" or "href" in p.atrybuty)), None)
        tekst_linku = None
        if interaktywny is not None:
            tekst_linku = "" if jest_input else _nazwa_interaktywnego(interaktywny, w)
        rola = (w.atrybuty.get("role") or "").lower()
        ukryty = (w.atrybuty.get("aria-hidden") or "").lower() == "true" or rola in {"presentation", "none"} or any(
            (p.atrybuty.get("aria-hidden") or "").lower() == "true" for p in w.przodkowie())
        wynik.append(ObrazNaStronie(
            selektor=_selektor(w, unikalne_id),
            fragment_html=_html(w),
            alt=w.atrybuty.get("alt") if "alt" in w.atrybuty else None,
            src=w.atrybuty.get("src") or w.atrybuty.get("data-src") or "",
            w_linku=interaktywny is not None,
            tekst_linku=tekst_linku,
            kontekst=_kontekst(w),
            ukryty=ukryty,
        ))
    return wynik


def obrazy_z_migawki(folder: str | Path) -> list[ObrazNaStronie]:
    """Obrazy z `<folder>/dom.html` migawki (format: docs/kontrakt-danych.md, sekcja 1)."""
    return wyciagnij_obrazy((Path(folder) / "dom.html").read_text(encoding="utf-8"))
