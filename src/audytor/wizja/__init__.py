"""Model wizyjny (osoba 4): opis obrazu dla oceny altu (F9), w kolejnych sprintach tekst na obrazach (F13).

Publiczne API:
    opisz_obraz(obraz, klient) -> OpisObrazu | None   – opis + teksty z obrazu; .do_promptu() -> obraz_opis
    sprawdz_zgodnosc(jpeg, alt, klient) -> Zgodnosc    – czy alt pasuje do obrazu
    Opisywacz(klient, limit, cache)                    – oba pytania w skanie: cache, limit, bezpiecznik, pomiar
    KlientOpenAIWizja()                                – Ollama / API zgodne z OpenAI (AUDYTOR_WIZJA_*)
    zrzut_elementu(page, selektor) -> bytes | None     – wycinek obrazu z żywej strony
"""

from .opis import (
    KlientOpenAIWizja,
    KlientWizji,
    OpisObrazu,
    UstawieniaWizji,
    Zgodnosc,
    opisz_obraz,
    parsuj_opis,
    przygotuj_obraz,
    sprawdz_zgodnosc,
    zrzut_elementu,
)
from .opisywacz import Opisywacz, Pomiar

__all__ = [
    "KlientOpenAIWizja",
    "KlientWizji",
    "OpisObrazu",
    "Opisywacz",
    "Pomiar",
    "UstawieniaWizji",
    "Zgodnosc",
    "opisz_obraz",
    "parsuj_opis",
    "przygotuj_obraz",
    "sprawdz_zgodnosc",
    "zrzut_elementu",
]
