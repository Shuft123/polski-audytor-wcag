"""Opis obrazu modelem wizyjnym – wejście `obraz_opis` dla oceny tekstu alternatywnego (F9, osoba 3).

Format uzgodniony między osobami 3 i 4 (docs/ai-wizja-fokus.md, sekcja „Format opisu obrazu”):

    OpisObrazu(opis="Zdjęcie dzieci sadzących drzewa przed szkołą.", teksty=["Sprzątanie świata 2026"])
    .do_promptu() -> 'Zdjęcie dzieci sadzących drzewa przed szkołą. Tekst na obrazie: „Sprzątanie świata 2026”.'

- `opis` – 1–2 zdania po polsku: co obraz przedstawia; dla ikony – co jest na niej narysowane;
- `teksty` – napisy widoczne na obrazie, dosłownie (ważne dla obrazów tekstu i banerów);
- nazwy własne w opisie są niepewne (test sprintu 1: „Wiszków” zamiast „Wasilków”) – ocena altu
  porównuje treść, nie nazwy.

Model: domyślnie Gemma 3 4B przez Ollamę (wybór ze sprintu 1). Backend zmienia się zmiennymi środowiskowymi:

| Zmienna                 | Domyślnie                 | Znaczenie                          |
|-------------------------|---------------------------|------------------------------------|
| AUDYTOR_WIZJA_URL       | http://localhost:11434/v1 | API zgodne z OpenAI (Ollama)       |
| AUDYTOR_WIZJA_MODEL     | gemma3:4b                 | model wizyjny                      |
| AUDYTOR_WIZJA_KLUCZ     | (puste)                   | klucz API (Ollama go nie wymaga)   |
| AUDYTOR_WIZJA_TIMEOUT_S | 60                        | limit jednej odpowiedzi            |

Bez dodatkowych bibliotek (urllib z biblioteki standardowej) – testy w CI używają atrapy klienta.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from PIL import Image

log = logging.getLogger(__name__)

# Gemma 3 przyjmuje obraz 896x896 – większy i tak jest zmniejszany, a mniejszy plik to szybsze zapytanie.
MAX_BOK_PX = 896
MIN_BOK_PX = 16          # mniejsze obrazy (piksele śledzące, odstępy) nie mają czego opisywać
MAX_TEKSTOW = 10
MAX_DLUGOSC_OPISU = 400

# Bez przykładowych odpowiedzi w treści: mały model je przepisuje (wniosek ze sprintu 1).
SYSTEM = (
    "Opisujesz obrazy z polskich stron internetowych na potrzeby oceny tekstu alternatywnego (WCAG 1.1.1). "
    "Odpowiadasz wyłącznie obiektem JSON, bez komentarzy."
)
POLECENIE = (
    "Opisz ten obraz.\n"
    "- \"opis\": jedno lub dwa krótkie zdania po polsku – co obraz przedstawia. Jeśli to ikona lub symbol, "
    "nazwij narysowany przedmiot. Nie zgaduj nazw miejsc, osób ani instytucji, których nie widać na obrazie "
    "jako tekst.\n"
    "- \"teksty\": lista napisów widocznych na obrazie, przepisanych dosłownie; pusta lista, gdy ich nie ma.\n"
    'Zwróć JSON z kluczami "opis" i "teksty".'
)

# Pytanie wprost „czy ten alt pasuje do obrazu” (sprint 3). Na zestawie 26 altów bez fałszywych alarmów;
# ostrzejsza wersja („znajdź sprzeczność”) wykrywała więcej, ale odrzucała też poprawne alty (docs, sekcja 7).
SYSTEM_ZGODNOSCI = (
    "Sprawdzasz, czy tekst alternatywny (alt) pasuje do obrazu ze strony internetowej. "
    "Odpowiadasz wyłącznie obiektem JSON."
)
POLECENIE_ZGODNOSCI = (
    'Alt: "{alt}"\n'
    "Czy ten alt opisuje to, co widać na obrazie? Alt nie musi wymieniać wszystkiego. "
    "Nazw miejsc i instytucji nie oceniaj.\n"
    'Zwróć JSON: "na_obrazie" (jedno zdanie: co widać), "pasuje" (true albo false), "powod" (jedno zdanie).'
)


@dataclass
class OpisObrazu:
    opis: str
    teksty: list[str] = field(default_factory=list)
    model: str | None = None
    czas_s: float | None = None

    def do_promptu(self) -> str:
        """Tekst dla parametru `obraz_opis` w `audytor.ai.ocen_alt` (prompt oceny altu)."""
        opis = self.opis.strip().rstrip(".")
        czesci = [f"{opis}." if opis else "Brak opisu."]
        if self.teksty:
            czesci.append("Tekst na obrazie: " + ", ".join(f"„{t}”" for t in self.teksty) + ".")
        else:
            czesci.append("Na obrazie nie ma tekstu.")
        return " ".join(czesci)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Zgodnosc:
    """Odpowiedź modelu wizyjnego na pytanie, czy alt pasuje do obrazu."""

    pasuje: bool
    na_obrazie: str = ""
    powod: str = ""
    model: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class KlientWizji(Protocol):
    """Cokolwiek, co na (obraz JPEG, polecenie) zwraca tekst odpowiedzi modelu. W testach – atrapa."""

    nazwa_modelu: str

    def odpowiedz(self, obraz_jpeg: bytes, system: str, polecenie: str) -> str: ...


@dataclass(frozen=True)
class UstawieniaWizji:
    url: str = "http://localhost:11434/v1"
    model: str = "gemma3:4b"
    klucz: str = ""
    timeout_s: float = 60.0

    @classmethod
    def ze_srodowiska(cls) -> UstawieniaWizji:
        env = os.environ
        return cls(
            url=env.get("AUDYTOR_WIZJA_URL") or cls.url,
            model=env.get("AUDYTOR_WIZJA_MODEL") or cls.model,
            klucz=env.get("AUDYTOR_WIZJA_KLUCZ") or cls.klucz,
            timeout_s=float(env.get("AUDYTOR_WIZJA_TIMEOUT_S") or cls.timeout_s),
        )


class KlientOpenAIWizja:
    """Model wizyjny przez API zgodne z OpenAI (Ollama, vLLM, model komercyjny)."""

    def __init__(self, ustawienia: UstawieniaWizji | None = None) -> None:
        self.ustawienia = ustawienia or UstawieniaWizji.ze_srodowiska()
        self.nazwa_modelu = self.ustawienia.model
        self.ostatnie_uzycie: dict[str, int] = {}    # tokeny ostatniego zapytania (pole `usage` z API)

    def odpowiedz(self, obraz_jpeg: bytes, system: str, polecenie: str) -> str:
        obraz_url = "data:image/jpeg;base64," + base64.b64encode(obraz_jpeg).decode()
        tresc = {
            "model": self.ustawienia.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": [
                    {"type": "text", "text": polecenie},
                    {"type": "image_url", "image_url": {"url": obraz_url}},
                ]},
            ],
        }
        naglowki = {"Content-Type": "application/json"}
        if self.ustawienia.klucz:
            naglowki["Authorization"] = f"Bearer {self.ustawienia.klucz}"
        zadanie = urllib.request.Request(self.ustawienia.url.rstrip("/") + "/chat/completions",
                                         data=json.dumps(tresc).encode(), headers=naglowki)
        self.ostatnie_uzycie = {}
        with urllib.request.urlopen(zadanie, timeout=self.ustawienia.timeout_s) as odp:
            dane = json.load(odp)
        self.ostatnie_uzycie = dane.get("usage") or {}
        return dane["choices"][0]["message"]["content"] or ""


def przygotuj_obraz(obraz: Image.Image | bytes) -> bytes | None:
    """Obraz -> JPEG gotowy dla modelu (zmniejszony do `MAX_BOK_PX`). None = obraz za mały do opisu."""
    if isinstance(obraz, bytes):
        obraz = Image.open(io.BytesIO(obraz))
    if min(obraz.size) < MIN_BOK_PX:
        return None
    if obraz.mode in ("RGBA", "LA", "P"):
        # Przezroczyste tło (ikony PNG/SVG) na biało – tak wygląda na większości stron.
        tlo = Image.new("RGB", obraz.size, (255, 255, 255))
        rgba = obraz.convert("RGBA")
        tlo.paste(rgba, mask=rgba.getchannel("A"))
        obraz = tlo
    obraz = obraz.convert("RGB")
    obraz.thumbnail((MAX_BOK_PX, MAX_BOK_PX))
    bufor = io.BytesIO()
    obraz.save(bufor, format="JPEG", quality=85)
    return bufor.getvalue()


def _json(tekst: str) -> dict[str, Any]:
    """Obiekt JSON z odpowiedzi modelu; toleruje blok ```json i komentarz wokół."""
    m = re.search(r"\{.*\}", tekst, re.S)
    dane = json.loads(m.group(0) if m else tekst)
    if not isinstance(dane, dict):
        raise ValueError("Odpowiedź modelu nie jest obiektem JSON")
    return dane


def _zdanie(wartosc: Any) -> str:
    return re.sub(r"\s+", " ", str(wartosc or "")).strip()[:MAX_DLUGOSC_OPISU]


def parsuj_opis(tekst: str) -> tuple[str, list[str]]:
    """Wyciąga (opis, teksty) z odpowiedzi modelu."""
    dane = _json(tekst)
    opis = _zdanie(dane.get("opis"))
    surowe = dane.get("teksty") or []
    if isinstance(surowe, str):
        surowe = [surowe]
    teksty: list[str] = []
    for t in surowe:
        t = re.sub(r"\s+", " ", str(t)).strip()
        if t and t not in teksty:
            teksty.append(t)
    return opis, teksty[:MAX_TEKSTOW]


def opisz_jpeg(jpeg: bytes, klient: KlientWizji) -> OpisObrazu | None:
    """Opis przygotowanego obrazu (`przygotuj_obraz`). Błąd modelu (sieć, zły JSON) = wyjątek.
    None = model odpowiedział, ale bez treści."""
    start = time.monotonic()
    opis, teksty = parsuj_opis(klient.odpowiedz(jpeg, SYSTEM, POLECENIE))
    if not opis and not teksty:
        return None
    return OpisObrazu(opis=opis, teksty=teksty, model=klient.nazwa_modelu,
                      czas_s=round(time.monotonic() - start, 2))


def sprawdz_zgodnosc(jpeg: bytes, alt: str, klient: KlientWizji) -> Zgodnosc:
    """Czy alt pasuje do obrazu. Błąd modelu albo odpowiedź bez true/false = wyjątek."""
    dane = _json(klient.odpowiedz(jpeg, SYSTEM_ZGODNOSCI, POLECENIE_ZGODNOSCI.replace("{alt}", alt)))
    if not isinstance(dane.get("pasuje"), bool):
        raise ValueError(f"Model nie odpowiedział, czy alt pasuje: {dane.get('pasuje')!r}")
    return Zgodnosc(dane["pasuje"], _zdanie(dane.get("na_obrazie")), _zdanie(dane.get("powod")), klient.nazwa_modelu)


def opisz_obraz(obraz: Image.Image | bytes, klient: KlientWizji) -> OpisObrazu | None:
    """Opis jednego obrazu. None, gdy obraz jest za mały albo model zawiódł (ocena altu idzie dalej
    bez opisu – tak jak w sprincie 1). Wiele obrazów w skanie: `Opisywacz` (opisywacz.py)."""
    jpeg = przygotuj_obraz(obraz)
    if jpeg is None:
        return None
    try:
        return opisz_jpeg(jpeg, klient)
    except Exception as exc:   # noqa: BLE001 – sieć, timeout, zły JSON: bez opisu, ale bez przerywania skanu
        log.warning("Opis obrazu nie powiódł się (%s): %s", klient.nazwa_modelu, exc)
        return None


def _plik_obrazu(page: Any, element: Any) -> bytes | None:
    """Oryginalny plik obrazu (`currentSrc`) pobrany w sesji przeglądarki. None, gdy się nie da albo
    PIL go nie otworzy (np. SVG)."""
    src = element.evaluate("e => e.currentSrc || e.src || ''")
    if not src or src.startswith("data:image/svg"):
        return None
    odp = page.request.get(src, timeout=10_000)
    if not odp.ok:
        return None
    dane = odp.body()
    Image.open(io.BytesIO(dane)).verify()      # wyjątek = format nieobsługiwany (SVG, uszkodzony plik)
    return dane


def zrzut_elementu(page: Any, selektor: str) -> bytes | None:
    """Obraz elementu z żywej strony Playwrighta (np. `<img>` do opisu). None, gdy go nie ma albo jest niewidoczny.

    Najpierw oryginalny plik obrazu – zrzut ekranu złapałby też to, co strona nakłada na obraz (menu na
    zdjęciu w nagłówku, napisy HTML), a model wpisałby to do `teksty`. Zrzut ekranu elementu – gdy pliku nie da
    się pobrać albo odczytać (SVG, obraz z CSS).
    """
    try:
        element = page.query_selector(selektor)
        if element is None or not element.is_visible():
            return None
        try:
            if (plik := _plik_obrazu(page, element)) is not None:
                return plik
        except Exception as exc:   # noqa: BLE001 – sieć, SVG, uszkodzony plik: zostaje zrzut ekranu
            log.info("Nie udało się pobrać pliku obrazu %s: %s", selektor, exc)
        return element.screenshot(type="png", animations="disabled", timeout=5000)
    except Exception as exc:   # noqa: BLE001 – element zniknął, poza ekranem itd.
        log.info("Nie udało się zrobić zrzutu %s: %s", selektor, exc)
        return None
