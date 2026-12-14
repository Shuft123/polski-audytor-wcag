"""Pytania do modelu wizyjnego w skanie (F9, sprint 3): cache, limit, bezpiecznik i pomiar kosztu.

Dwa pytania o obraz (opis.py): `opisz` – co na nim widać (wejście dla oceny altu modelem tekstowym)
i `pasuje` – czy podany alt do niego pasuje. Skan podstrony potrzebuje jeszcze:

- **cache** – o ten sam plik obrazu (logo, baner) pytamy raz. Klucz to skrót pliku wysyłanego do modelu,
  nazwa modelu, wersja promptu i alt (przy `pasuje`), więc adres obrazu nie ma znaczenia, a podmieniony
  plik daje nowy opis.
  Stały opis jest też warunkiem działania cache ocen altu (F15): opis wchodzi do promptu Bielika, więc inny
  opis przy drugim skanie oznaczałby nową ocenę;
- **limitu** obrazów – liczą się tylko te, o które trzeba było zapytać model; odpowiedzi z cache są darmowe;
- **bezpiecznika** – po `MAX_BLEDOW` błędach z rzędu (serwer wyłączony) model nie jest więcej pytany.
  Bez tego 10 obrazów × 60 s limitu czasu zjadłoby cały budżet skanu;
- **pomiaru** – czas i tokeny na podstronę (`Pomiar`), potrzebne do oceny kosztu.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from celery.exceptions import SoftTimeLimitExceeded
from PIL import Image

from .opis import (
    POLECENIE,
    POLECENIE_ZGODNOSCI,
    SYSTEM,
    SYSTEM_ZGODNOSCI,
    KlientWizji,
    OpisObrazu,
    Zgodnosc,
    opisz_jpeg,
    przygotuj_obraz,
    sprawdz_zgodnosc,
)

log = logging.getLogger(__name__)

MAX_BLEDOW = 2
# Skrót promptu w kluczu – zmiana treści promptu sama unieważnia stare opisy.
WERSJA_PROMPTU = hashlib.sha256((SYSTEM + POLECENIE).encode("utf-8")).hexdigest()[:12]
WERSJA_ZGODNOSCI = hashlib.sha256((SYSTEM_ZGODNOSCI + POLECENIE_ZGODNOSCI).encode("utf-8")).hexdigest()[:12]


class Cache(Protocol):
    """Zgodne z `audytor.ai.cache.CacheOcen` (jeden plik cache dla wszystkich ocen AI)."""

    def pobierz(self, k: str) -> dict[str, Any] | None: ...

    def zapisz(self, k: str, wynik: dict[str, Any]) -> None: ...


@dataclass
class Pomiar:
    """Koszt modelu wizyjnego na jednej podstronie."""

    zapytania: int = 0          # zapytania do modelu (także nieudane)
    z_cache: int = 0
    bledy: int = 0
    czas_s: float = 0.0         # łączny czas odpowiedzi modelu
    tokeny_wejscie: int = 0     # tekst i obraz; 0, gdy serwer nie podaje zużycia
    tokeny_wyjscie: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "czas_s": round(self.czas_s, 2)}


def _skrot(dane: bytes) -> str:
    return hashlib.sha256(dane).hexdigest()


class Opisywacz:
    """Pytania o obrazy jednej podstrony. `moge_pytac()` – np. czy zostało dość czasu skanu."""

    def __init__(self, klient: KlientWizji, limit: int, cache: Cache | None = None,
                 moge_pytac: Callable[[], bool] = lambda: True) -> None:
        self.klient, self.limit, self.cache, self._moge_pytac = klient, limit, cache, moge_pytac
        self.pomiar = Pomiar()
        self.powod: str | None = None            # dlaczego model przestał być pytany (bezpiecznik)
        self._obrazy: set[str] = set()           # obrazy, o które pytaliśmy model (do limitu)
        self._bez_odpowiedzi: set[str] = set()
        self._bledy_z_rzedu = 0

    @property
    def wylaczony(self) -> bool:
        return self._bledy_z_rzedu >= MAX_BLEDOW

    @property
    def pominiete(self) -> int:
        """Obrazy bez odpowiedzi: limit, brak czasu, błąd modelu albo bezpiecznik."""
        return len(self._bez_odpowiedzi)

    def opisz(self, obraz: Image.Image | bytes) -> OpisObrazu | None:
        """Co widać na obrazie. None: obraz za mały, limit, brak czasu albo błąd modelu."""
        jpeg = przygotuj_obraz(obraz)
        if jpeg is None:
            return None
        klucz = f"opis:{_skrot(jpeg)}:{self.klient.nazwa_modelu}:{WERSJA_PROMPTU}"
        return self._zapytaj(_skrot(jpeg), klucz, OpisObrazu, lambda: opisz_jpeg(jpeg, self.klient))

    def pasuje(self, obraz: Image.Image | bytes, alt: str) -> Zgodnosc | None:
        """Czy alt pasuje do obrazu. None jak w `opisz`."""
        jpeg = przygotuj_obraz(obraz)
        if jpeg is None:
            return None
        klucz = f"zgodnosc:{_skrot(jpeg)}:{_skrot(alt.encode('utf-8'))}:{self.klient.nazwa_modelu}:{WERSJA_ZGODNOSCI}"
        return self._zapytaj(_skrot(jpeg), klucz, Zgodnosc, lambda: sprawdz_zgodnosc(jpeg, alt, self.klient))

    def _zapytaj(self, obraz: str, klucz: str, typ: Callable[..., Any], pytanie: Callable[[], Any]) -> Any:
        """Odpowiedź z cache albo z modelu (w granicach limitu, czasu i bezpiecznika)."""
        if self.cache is not None and (zapisana := self.cache.pobierz(klucz)) is not None:
            self.pomiar.z_cache += 1
            return typ(**zapisana)
        ponad_limit = obraz not in self._obrazy and len(self._obrazy) >= self.limit
        if self.wylaczony or ponad_limit or not self._moge_pytac():
            self._bez_odpowiedzi.add(obraz)
            return None

        self._obrazy.add(obraz)
        self.pomiar.zapytania += 1
        start = time.monotonic()
        try:
            odpowiedz = pytanie()
        except SoftTimeLimitExceeded:   # limit czasu zadania Celery to nie awaria modelu
            raise
        except Exception as exc:   # noqa: BLE001 – sieć, limit czasu, zły JSON
            self._bez_odpowiedzi.add(obraz)
            self.pomiar.bledy += 1
            self._bledy_z_rzedu += 1
            log.warning("Model wizyjny (%s) nie odpowiedział: %s", self.klient.nazwa_modelu, exc)
            if self.wylaczony:
                self.powod = f"model wizyjny nie odpowiada ({type(exc).__name__}: {exc})"[:200]
            return None
        finally:
            self.pomiar.czas_s += time.monotonic() - start
            uzycie = getattr(self.klient, "ostatnie_uzycie", None) or {}
            self.pomiar.tokeny_wejscie += int(uzycie.get("prompt_tokens") or 0)
            self.pomiar.tokeny_wyjscie += int(uzycie.get("completion_tokens") or 0)
        self._bledy_z_rzedu = 0
        if odpowiedz is not None and self.cache is not None:
            self.cache.zapisz(klucz, odpowiedz.to_dict())
        return odpowiedz
