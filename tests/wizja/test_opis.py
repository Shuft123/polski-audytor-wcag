"""Opis obrazu dla oceny altu – bez modelu (atrapa klienta)."""

import io

import pytest
from PIL import Image

from audytor.wizja import OpisObrazu, opisz_obraz, parsuj_opis, przygotuj_obraz


class _Atrapa:
    nazwa_modelu = "atrapa"

    def __init__(self, odpowiedz: str | Exception):
        self._odpowiedz = odpowiedz
        self.obrazy: list[bytes] = []

    def odpowiedz(self, obraz_jpeg, system, polecenie):
        self.obrazy.append(obraz_jpeg)
        if isinstance(self._odpowiedz, Exception):
            raise self._odpowiedz
        return self._odpowiedz


def _obraz(w=200, h=100, tryb="RGB"):
    return Image.new(tryb, (w, h), (10, 120, 200, 255) if tryb == "RGBA" else (10, 120, 200))


def test_prompt_text_with_and_without_text_on_image():
    assert OpisObrazu("Zdjęcie dzieci sadzących drzewa.", ["Sprzątanie świata 2026"]).do_promptu() == (
        "Zdjęcie dzieci sadzących drzewa. Tekst na obrazie: „Sprzątanie świata 2026”.")
    assert OpisObrazu("Ikona lupy", []).do_promptu() == "Ikona lupy. Na obrazie nie ma tekstu."


@pytest.mark.parametrize(
    ("odpowiedz", "opis", "teksty"),
    [
        ('{"opis": "Herb gminy.", "teksty": []}', "Herb gminy.", []),
        ('```json\n{"opis": "Plakat", "teksty": ["Dożynki", "Dożynki", " 2026 "]}\n```', "Plakat", ["Dożynki", "2026"]),
        ('Oto opis: {"opis": "Baner", "teksty": "Rekrutacja"}', "Baner", ["Rekrutacja"]),
    ],
)
def test_parse_model_answer(odpowiedz, opis, teksty):
    assert parsuj_opis(odpowiedz) == (opis, teksty)


def test_describe_image_returns_description():
    klient = _Atrapa('{"opis": "Ikona koperty", "teksty": []}')
    wynik = opisz_obraz(_obraz(), klient)
    assert wynik.opis == "Ikona koperty" and wynik.teksty == [] and wynik.model == "atrapa"
    assert Image.open(io.BytesIO(klient.obrazy[0])).format == "JPEG"


def test_large_and_transparent_images_are_prepared():
    jpeg = przygotuj_obraz(_obraz(3000, 1500, "RGBA"))
    obraz = Image.open(io.BytesIO(jpeg))
    assert obraz.mode == "RGB" and max(obraz.size) == 896


def test_tiny_images_are_not_sent_to_model():
    klient = _Atrapa('{"opis": "x"}')
    assert opisz_obraz(_obraz(1, 1), klient) is None and klient.obrazy == []


@pytest.mark.parametrize("odpowiedz", [ConnectionError("brak sieci"), "to nie JSON", '{"opis": "", "teksty": []}'])
def test_model_failure_gives_no_description(odpowiedz):
    assert opisz_obraz(_obraz(), _Atrapa(odpowiedz)) is None
