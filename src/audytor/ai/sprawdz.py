"""Sprawdzenie połączenia z modelem – przed demo albo po zmianie backendu (lokalna Ollama, Tailscale, PLGrid).

    python -m audytor.ai sprawdz                   # adres i model ze zmiennych AUDYTOR_AI_*
    python -m audytor.ai sprawdz --url http://100.101.102.103:11434/v1

Kroki: lista modeli w backendzie -> czy jest skonfigurowany model -> jedno krótkie zapytanie z pomiarem czasu
(pierwsze ładuje model do pamięci karty, więc działa też jako „rozgrzewka” przed pokazem).
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import replace

from .alt import SYSTEM, parsuj_odpowiedz, zbuduj_prompt
from .klient import KlientOpenAI, UstawieniaAI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m audytor.ai sprawdz",
                                     description="Sprawdza połączenie z backendem modelu.")
    parser.add_argument("--url", help="adres API (domyślnie AUDYTOR_AI_URL)")
    parser.add_argument("--model", help="nazwa modelu (domyślnie AUDYTOR_AI_MODEL)")
    args = parser.parse_args(argv)

    ust = UstawieniaAI.ze_srodowiska()
    ust = replace(ust, url=args.url or ust.url, model=args.model or ust.model)
    print(f"Backend: {ust.url}\nModel:   {ust.model}")
    klient = KlientOpenAI(ust)

    try:
        modele = sorted(m.id for m in klient._klient.models.list())
    except Exception as exc:  # noqa: BLE001
        print(f"\n[BŁĄD] Brak połączenia z {ust.url}: {exc}")
        print("Sprawdź: czy Ollama działa, czy Tailscale jest włączony na obu komputerach, czy adres kończy się /v1,"
              " czy na serwerze jest OLLAMA_HOST=0.0.0.0 i reguła zapory dla portu 11434.")
        return 1
    print(f"\n[OK] Połączenie działa. Modele w backendzie ({len(modele)}): {', '.join(modele) or '(brak)'}")
    if ust.model not in modele:
        print(f"[BŁĄD] Nie ma modelu {ust.model!r}. Na serwerze: ollama pull {ust.model}")
        return 1

    prompt = zbuduj_prompt("Wójt gminy wręcza nagrodę laureatce konkursu", "Rozstrzygnięcie konkursu plastycznego")
    start = time.time()
    try:
        d = parsuj_odpowiedz(klient.odpowiedz(SYSTEM, prompt))
    except Exception as exc:  # noqa: BLE001
        print(f"[BŁĄD] Model nie odpowiedział poprawnie: {exc}")
        return 1
    print(f"[OK] Odpowiedź w {time.time() - start:.1f} s: kategoria={d['kategoria']} – {d['uzasadnienie']}")
    print("Pierwsze zapytanie ładuje model do pamięci karty; kolejne powinny trwać kilka sekund.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
