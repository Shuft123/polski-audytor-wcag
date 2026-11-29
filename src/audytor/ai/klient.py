"""Połączenie z modelem językowym przez API zgodne z OpenAI (Ollama, PLGrid, CloudFerro, model komercyjny).

Backend zmienia się zmiennymi środowiskowymi – bez zmian w kodzie (przyda się w F16):

| Zmienna                  | Domyślnie                                     | Znaczenie                               |
|--------------------------|-----------------------------------------------|-----------------------------------------|
| AUDYTOR_AI_URL           | http://localhost:11434/v1                     | adres API (Ollama lokalnie)             |
| AUDYTOR_AI_MODEL         | SpeakLeash/bielik-11b-v3.0-instruct:Q4_K_M    | nazwa modelu w backendzie               |
| AUDYTOR_AI_KLUCZ         | ollama                                        | klucz API (Ollama go ignoruje)          |
| AUDYTOR_AI_TEMPERATURA   | 0.1                                           | nisko = powtarzalne odpowiedzi          |
| AUDYTOR_AI_TIMEOUT_S     | 120                                           | limit jednej odpowiedzi w sekundach     |

Biblioteka `openai` jest w opcjonalnej grupie: `pip install -e ".[ai]"`. Testy i tryb „same reguły”
jej nie potrzebują.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol


class KlientLLM(Protocol):
    """Cokolwiek, co na (prompt systemowy, prompt użytkownika) zwraca tekst odpowiedzi modelu.
    W testach podstawiamy prostą atrapę zamiast prawdziwego modelu."""

    nazwa_modelu: str

    def odpowiedz(self, system: str, uzytkownik: str, temperatura: float | None = None) -> str: ...


@dataclass(frozen=True)
class UstawieniaAI:
    url: str = "http://localhost:11434/v1"
    model: str = "SpeakLeash/bielik-11b-v3.0-instruct:Q4_K_M"
    klucz: str = "ollama"
    temperatura: float = 0.1
    timeout_s: float = 120.0

    @classmethod
    def ze_srodowiska(cls) -> UstawieniaAI:
        env = os.environ
        return cls(
            url=env.get("AUDYTOR_AI_URL") or cls.url,
            model=env.get("AUDYTOR_AI_MODEL") or cls.model,
            klucz=env.get("AUDYTOR_AI_KLUCZ") or cls.klucz,
            temperatura=float(env.get("AUDYTOR_AI_TEMPERATURA") or cls.temperatura),
            timeout_s=float(env.get("AUDYTOR_AI_TIMEOUT_S") or cls.timeout_s),
        )


class KlientOpenAI:
    """Klient dowolnego backendu z API zgodnym z OpenAI (chat completions, odpowiedź w JSON)."""

    def __init__(self, ustawienia: UstawieniaAI | None = None) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover – zależy od środowiska
            raise RuntimeError('Brak biblioteki openai – zainstaluj: pip install -e ".[ai]"') from exc
        self.ustawienia = ustawienia or UstawieniaAI.ze_srodowiska()
        self.nazwa_modelu = self.ustawienia.model
        self._klient = OpenAI(base_url=self.ustawienia.url, api_key=self.ustawienia.klucz,
                              timeout=self.ustawienia.timeout_s)

    def odpowiedz(self, system: str, uzytkownik: str, temperatura: float | None = None) -> str:
        r = self._klient.chat.completions.create(
            model=self.ustawienia.model,
            temperature=self.ustawienia.temperatura if temperatura is None else temperatura,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": uzytkownik}],
        )
        return r.choices[0].message.content or ""
