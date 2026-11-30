"""Model wizyjny (osoba 4): opis obrazu dla oceny altu (F9), w kolejnych sprintach tekst na obrazach (F13).

Publiczne API:
    opisz_obraz(obraz, klient) -> OpisObrazu | None   – opis + teksty z obrazu; .do_promptu() -> obraz_opis
    KlientOpenAIWizja()                                – Ollama / API zgodne z OpenAI (AUDYTOR_WIZJA_*)
    zrzut_elementu(page, selektor) -> bytes | None     – wycinek obrazu z żywej strony
"""

from .opis import (
    KlientOpenAIWizja,
    KlientWizji,
    OpisObrazu,
    UstawieniaWizji,
    opisz_obraz,
    parsuj_opis,
    przygotuj_obraz,
    zrzut_elementu,
)

__all__ = [
    "KlientOpenAIWizja",
    "KlientWizji",
    "OpisObrazu",
    "UstawieniaWizji",
    "opisz_obraz",
    "parsuj_opis",
    "przygotuj_obraz",
    "zrzut_elementu",
]
