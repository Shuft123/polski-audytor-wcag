"""Cache ocen modelu (F15) – ten sam obraz albo link nie jest oceniany drugi raz.

Na stronach urzędów te same obrazy i linki powtarzają się na każdej podstronie (logo, stopka, menu, „Więcej”
pod aktualnościami). Bez cache skan 20 podstron pytałby model 20 razy o to samo logo (~8 s każde).

Klucz to skrót SHA-256 z wszystkiego, co wpływa na odpowiedź: rodzaj oceny (alt / link), wersja promptu,
nazwa modelu, pełny prompt użytkownika (alt, kontekst, opis obrazu…) i liczba potwierdzeń. Zmiana promptu
albo modelu = nowy klucz, więc stare wpisy nigdy nie wracają po strojeniu promptu.

Dwa poziomy:
- pamięć procesu (słownik, `MAX_W_PAMIECI` ostatnich wpisów) – zawsze, dla jednego skanu i kolejnych skanów
  w tym samym procesie workera;
- plik SQLite (`AUDYTOR_AI_CACHE`, np. `wyniki/ai-cache.sqlite`) – opcjonalnie, przeżywa restart workera
  i jest wspólny dla procesów na tej samej maszynie. Pusta zmienna = tylko pamięć.

Cache trzyma tylko oceny modelu. Reguły są tanie, a błędy modelu (timeout, brak połączenia) nie są
zapisywane – następny skan spróbuje jeszcze raz.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MAX_W_PAMIECI = 5000


def klucz(*czesci: Any) -> str:
    """Stabilny klucz z dowolnych części (stringi, liczby, None)."""
    surowe = json.dumps(czesci, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(surowe.encode("utf-8")).hexdigest()


class CacheOcen:
    """Słownik klucz -> wynik oceny (dict) z opcjonalnym zapisem w SQLite. Bezpieczny dla wątków."""

    def __init__(self, sciezka: str | Path | None = None, max_w_pamieci: int = MAX_W_PAMIECI) -> None:
        self._pamiec: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._max = max_w_pamieci
        self._blokada = threading.Lock()
        self._baza: sqlite3.Connection | None = None
        self.trafienia = 0
        self.chybienia = 0
        if sciezka:
            try:
                Path(sciezka).parent.mkdir(parents=True, exist_ok=True)
                self._baza = sqlite3.connect(str(sciezka), check_same_thread=False, timeout=10)
                self._baza.execute("CREATE TABLE IF NOT EXISTS ocena (klucz TEXT PRIMARY KEY, wynik TEXT NOT NULL, "
                                   "zapisano TEXT DEFAULT CURRENT_TIMESTAMP)")
                self._baza.commit()
            except (OSError, sqlite3.Error) as exc:   # plik tylko do odczytu, zły katalog – działamy w pamięci
                log.warning("Cache AI w pliku %s niedostępny (%s) – tylko pamięć", sciezka, exc)
                self._baza = None

    @classmethod
    def ze_srodowiska(cls) -> CacheOcen:
        return cls(os.environ.get("AUDYTOR_AI_CACHE") or None)

    def pobierz(self, k: str) -> dict[str, Any] | None:
        with self._blokada:
            if k in self._pamiec:
                self._pamiec.move_to_end(k)
                self.trafienia += 1
                return dict(self._pamiec[k])
            if self._baza is not None:
                try:
                    wiersz = self._baza.execute("SELECT wynik FROM ocena WHERE klucz = ?", (k,)).fetchone()
                except sqlite3.Error as exc:
                    log.warning("Odczyt cache AI nie powiódł się: %s", exc)
                    wiersz = None
                if wiersz is not None:
                    wynik = json.loads(wiersz[0])
                    self._do_pamieci(k, wynik)
                    self.trafienia += 1
                    return dict(wynik)
            self.chybienia += 1
            return None

    def zapisz(self, k: str, wynik: dict[str, Any]) -> None:
        with self._blokada:
            self._do_pamieci(k, dict(wynik))
            if self._baza is not None:
                try:
                    self._baza.execute("INSERT OR REPLACE INTO ocena (klucz, wynik) VALUES (?, ?)",
                                       (k, json.dumps(wynik, ensure_ascii=False)))
                    self._baza.commit()
                except sqlite3.Error as exc:
                    log.warning("Zapis cache AI nie powiódł się: %s", exc)

    def _do_pamieci(self, k: str, wynik: dict[str, Any]) -> None:
        self._pamiec[k] = wynik
        self._pamiec.move_to_end(k)
        while len(self._pamiec) > self._max:
            self._pamiec.popitem(last=False)

    def __len__(self) -> int:
        return len(self._pamiec)
