"""Test fokusu na wielu podstronach (F8, sprint 3): które podstrony i które elementy warto sprawdzić.

Tab po jednej stronie to ok. 1 s na element, a podstrony jednej witryny mają wspólne menu i stopkę. Na migawkach
wasilkow.pl podstrona wnosi tylko 5–30 nowych elementów na ok. 120. Dlatego:

- **podstrony** – badamy tylko takie, których szablon różni się od już zbadanych (`podpis_szablonu`, próg
  `PROG_PODOBIENSTWA`): artykuł, formularz, galeria, a nie dziesiąty artykuł z rzędu;
- **elementy** – na podstronie pomijamy te zbadane wcześniej (to samo menu) oraz kolejne sztuki tego samego
  rodzaju, gdy `ILE_TEGO_SAMEGO` takich dało już identyczny werdykt (np. trzydziesta miniatura galerii).

Stan (`StanWitryny`) jest zapisywany w folderze skanu, a nie w pamięci procesu: skan witryny dzieli się na
paczki (docs/kolejka.md) i kolejna paczka może trafić do innego procesu workera.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PLIK_STANU = "fokus-witryna.json"
# Migawki wasilkow.pl: dwa artykuły (deklaracja, galeria) 0,90; różne szablony najwyżej 0,62.
PROG_PODOBIENSTWA = 0.8
ILE_TEGO_SAMEGO = 3

_POMIJANE = {"script", "style", "meta", "link", "noscript", "template", "br", "path", "title", "head", "html", "base"}
_NUMER = re.compile(r"\d{2,}")       # klasy z numerem wpisu (post-1234) są inne na każdej podstronie


class _Podpis(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.cechy: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _POMIJANE:
            return
        atrybuty = dict(attrs)
        klasy = sorted(k for k in (atrybuty.get("class") or "").split() if not _NUMER.search(k))
        typ = f"[{atrybuty.get('type') or 'text'}]" if tag == "input" else ""
        self.cechy.add(tag + typ + "".join(f".{k}" for k in klasy))


def podpis_szablonu(html: str) -> set[str]:
    """Szablon strony jako zbiór rodzajów elementów (tag, typ pola, klasy) – bez treści i liczby wystąpień."""
    parser = _Podpis()
    parser.feed(html)
    return parser.cechy


def podobienstwo(a: set[str], b: set[str]) -> float:
    """Indeks Jaccarda: 1 = ten sam szablon, 0 = nic wspólnego."""
    return len(a & b) / len(a | b) if a or b else 1.0


def _skrot(*czesci: Any) -> str:
    return hashlib.sha1("\x1f".join(str(c or "") for c in czesci).encode("utf-8")).hexdigest()[:16]


def klucz_elementu(info: dict[str, Any]) -> str:
    """Ten sam element na różnych podstronach (np. pozycja menu) – nazwa, adres i wygląd, bez położenia."""
    return _skrot(info.get("tag"), info.get("id"), info.get("typ"), info.get("nazwa"), info.get("href"),
                  info.get("klasy"))


def rodzaj_elementu(info: dict[str, Any]) -> str:
    """Elementy o tym samym wyglądzie: tag i klasy elementu oraz dwóch przodków."""
    return _skrot(info.get("tag"), info.get("typ"), info.get("klasy"), info.get("klasy_przodkow"))


@dataclass
class StanWitryny:
    """Zbadane strony: {"url", "podpis": [...], "elementy": [[klucz, rodzaj, werdykt], ...]}."""

    strony: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._klucze: set[str] = set()
        self._rodzaje: dict[str, Counter[str]] = {}
        self._biezace: list[list[str]] = []          # elementy strony, która jest właśnie badana
        for strona in self.strony:
            for element in strona["elementy"]:
                self._zapamietaj(*element)

    def _zapamietaj(self, klucz: str, rodzaj: str, werdykt: str) -> None:
        self._klucze.add(klucz)
        self._rodzaje.setdefault(rodzaj, Counter())[werdykt] += 1

    def podobna(self, podpis: set[str]) -> tuple[str, float] | None:
        """Najbardziej podobna zbadana strona, jeśli ma ten sam szablon."""
        wyniki = [(s["url"], podobienstwo(podpis, set(s["podpis"]))) for s in self.strony]
        najlepsza = max(wyniki, key=lambda w: w[1], default=None)
        return najlepsza if najlepsza and najlepsza[1] >= PROG_PODOBIENSTWA else None

    def zna(self, klucz: str, rodzaj: str) -> bool:
        if klucz in self._klucze:
            return True
        werdykty = self._rodzaje.get(rodzaj, {})
        return len(werdykty) == 1 and sum(werdykty.values()) >= ILE_TEGO_SAMEGO

    def dodaj_element(self, klucz: str, rodzaj: str, werdykt: str) -> None:
        self._zapamietaj(klucz, rodzaj, werdykt)
        self._biezace.append([klucz, rodzaj, werdykt])

    def dodaj_strone(self, url: str, podpis: set[str]) -> None:
        """Zamyka badanie strony: od teraz jej szablon i elementy są znane."""
        self.strony.append({"url": url, "podpis": sorted(podpis), "elementy": self._biezace})
        self._biezace = []

    @classmethod
    def wczytaj(cls, folder_skanu: Path, bez_url: str | None = None) -> StanWitryny:
        """Stan z folderu skanu; brak albo uszkodzony plik = pusty stan.

        `bez_url` – strona badana teraz. Przy ponowionej paczce może już być w stanie, choć jej wynik nie trafił
        do bazy; bez tego uznałaby samą siebie za zbadaną.
        """
        try:
            dane = json.loads((folder_skanu / PLIK_STANU).read_text(encoding="utf-8"))
            return cls([s for s in dane["strony"] if s["url"] != bez_url])
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("Nie udało się odczytać %s: %s", folder_skanu / PLIK_STANU, exc)
            return cls()

    def zapisz(self, folder_skanu: Path) -> None:
        tresc = json.dumps({"strony": self.strony}, ensure_ascii=False, indent=1)
        (folder_skanu / PLIK_STANU).write_text(tresc, encoding="utf-8")
