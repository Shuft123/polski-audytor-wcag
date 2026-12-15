"""Deklaracja w przebiegu skanu: wyszukanie + walidacja (sprawdz_deklaracje) – na udawanej sieci."""

import json
from datetime import date
from pathlib import Path

from audytor.deklaracja import RendererFetcher, sprawdz_deklaracje
from audytor.deklaracja.przebieg import STATUS_ERROR, wynik_bledu
from audytor.deklaracja.wyszukiwanie import STATUS_NO_A11Y, STATUS_NONE, STATUS_VERIFIED

DEKLARACJE = Path(__file__).resolve().parents[1] / "data" / "deklaracje"
WZORCOWA = (DEKLARACJE / "wzorcowa-2-0.html").read_text(encoding="utf-8")
PAD = (DEKLARACJE / "informacja-pad-sklep.html").read_text(encoding="utf-8")
DZIS = date(2026, 11, 29)


def _home(link: str) -> str:
    linki = "".join(f'<a href="/strona{i}">Strona {i}</a>' for i in range(6))
    return f"<html><body>{linki}<footer>{link}</footer></body></html>"


class Siec:
    def __init__(self, strony):
        self.strony = strony
        self.zapytania = []

    def __call__(self, url):
        self.zapytania.append(url)
        if url in self.strony:
            return 200, url, self.strony[url]
        return 404, url, ""


def _sprawdz(siec, url="https://gmina-przykladowa.example.pl/", **kw):
    return sprawdz_deklaracje(url, fetch=siec, respect_robots=False, delay=0, dzis=DZIS, **kw)


def test_found_declaration_is_validated():
    siec = Siec({
        "https://gmina-przykladowa.example.pl/": _home('<a href="/deklaracja-dostepnosci">Deklaracja dostępności</a>'),
        "https://gmina-przykladowa.example.pl/deklaracja-dostepnosci": WZORCOWA,
    })
    wynik = _sprawdz(siec)
    assert wynik["status"] == STATUS_VERIFIED
    assert wynik["walidacja"]["ocena"] == "zgodna"
    assert wynik["walidacja"]["url"] == "https://gmina-przykladowa.example.pl/deklaracja-dostepnosci"
    assert wynik["walidacja"]["sprawdzono"] == "2026-11-29"
    # HTML strony nie trafia do wyniku (baza, JSON) – i całość da się zapisać jako JSON
    assert all("html" not in k for k in wynik["candidates"])
    json.dumps(wynik)


def test_home_page_dom_from_snapshot_is_used():
    siec = Siec({"https://gmina-przykladowa.example.pl/deklaracja-dostepnosci": WZORCOWA})
    dom = _home('<a href="/deklaracja-dostepnosci">Deklaracja dostępności</a>')
    wynik = _sprawdz(siec, html=dom)
    assert wynik["found"] and wynik["walidacja"]["ocena"] == "zgodna"
    assert siec.zapytania == ["https://gmina-przykladowa.example.pl/deklaracja-dostepnosci"]   # bez ponownego pobrania głównej


def test_shop_information_is_not_validated():
    siec = Siec({
        "https://sklep.example.pl/": _home('<a href="/dostepnosc-uslug">Deklaracja dostępności</a>'),
        "https://sklep.example.pl/dostepnosc-uslug": PAD,
    })
    wynik = _sprawdz(siec, url="https://sklep.example.pl/")
    assert wynik["status"] == STATUS_NO_A11Y
    assert wynik["walidacja"]["wykonano"] is False and "PAD" in wynik["walidacja"]["powod"]


def test_no_declaration():
    siec = Siec({"https://gmina-przykladowa.example.pl/": _home("")})
    wynik = _sprawdz(siec)
    assert wynik["status"] == STATUS_NONE and wynik["walidacja"]["wykonano"] is False


def test_error_result_has_database_shape():
    wynik = wynik_bledu("https://gmina-przykladowa.example.pl/", "timeout")
    assert wynik["status"] == STATUS_ERROR and not wynik["found"]
    assert "timeout" in wynik["warnings"][0]
    for klucz in ("found", "method", "status", "confidence", "verified"):    # pola wymagane przez zapis do bazy
        assert klucz in wynik


class _Otwarta:
    http_status, final_url = 200, "https://gmina-przykladowa.example.pl/deklaracja"

    class page:
        @staticmethod
        def content():
            return "<h1>Deklaracja dostępności</h1>"


class _Renderer:
    def __init__(self, wyjatek=None):
        self.wyjatek = wyjatek

    def open(self, url):
        from contextlib import contextmanager

        @contextmanager
        def _cm():
            if self.wyjatek:
                raise self.wyjatek
            yield _Otwarta()
        return _cm()


def test_renderer_fetcher():
    assert RendererFetcher(_Renderer())("https://gmina-przykladowa.example.pl/deklaracja") == (
        200, "https://gmina-przykladowa.example.pl/deklaracja", "<h1>Deklaracja dostępności</h1>")


def test_renderer_fetcher_errors_become_oserror():
    import pytest

    with pytest.raises(OSError, match="przeglądarka"):
        RendererFetcher(_Renderer(RuntimeError("Timeout 30000 ms")))("https://gmina-przykladowa.example.pl/x")


# --- sprint 3: PDF, BIP, podmiot publiczny bez a11y-* ----------------------------------------------
PDF = (DEKLARACJE / "deklaracja-pdf.pdf").read_text(encoding="utf-8")
BIP = (DEKLARACJE / "bip-deklaracja.html").read_text(encoding="utf-8")


def test_pdf_declaration_is_document_and_not_compliant():
    siec = Siec({
        "https://gmina-przykladowa.example.pl/": _home('<a href="/pliki/deklaracja.pdf">Deklaracja dostępności</a>'),
        "https://gmina-przykladowa.example.pl/pliki/deklaracja.pdf": PDF,
    })
    wynik = _sprawdz(siec)
    assert wynik["status"] == "dokument" and wynik["found"] is True
    assert wynik["candidates"][0]["document"] is True
    assert wynik["walidacja"]["ocena"] == "niezgodna"
    assert [s["kod"] for s in wynik["walidacja"]["sprawdzenia"]] == ["A3"]
    assert any("PDF" in w for w in wynik["warnings"])
    json.dumps(wynik)


def test_pdf_without_extension_recognised_by_content():
    siec = Siec({
        "https://gmina-przykladowa.example.pl/": _home('<a href="/pobierz?id=7">Deklaracja dostępności</a>'),
        "https://gmina-przykladowa.example.pl/pobierz?id=7": PDF,
    })
    assert _sprawdz(siec)["status"] == "dokument"


def test_html_declaration_wins_over_pdf():
    siec = Siec({
        "https://gmina-przykladowa.example.pl/": _home(
            '<a href="/pliki/deklaracja.pdf">Deklaracja dostępności (PDF)</a>'
            '<a href="/deklaracja-dostepnosci">Deklaracja dostępności</a>'),
        "https://gmina-przykladowa.example.pl/pliki/deklaracja.pdf": PDF,
        "https://gmina-przykladowa.example.pl/deklaracja-dostepnosci": WZORCOWA,
    })
    wynik = _sprawdz(siec)
    assert wynik["status"] == STATUS_VERIFIED
    assert wynik["declaration_url"].endswith("/deklaracja-dostepnosci")


def test_bip_declaration_on_other_domain():
    siec = Siec({
        "https://gmina-przykladowa.example.pl/": _home(
            '<a href="https://bip.gmina-przykladowa.example.pl/deklaracja-dostepnosci">Deklaracja dostępności</a>'),
        "https://bip.gmina-przykladowa.example.pl/deklaracja-dostepnosci": BIP,
    })
    wynik = _sprawdz(siec)
    assert wynik["status"] == STATUS_VERIFIED
    assert any("innej domenie" in w for w in wynik["warnings"])
    a6 = next(s for s in wynik["walidacja"]["sprawdzenia"] if s["kod"] == "A6")
    assert a6["wynik"] == "blad" and "BIP" in a6["szczegoly"]
    assert wynik["walidacja"]["rodzaj_podmiotu"] == "publiczny"


def test_public_entity_without_a11y_ids_is_validated():
    bez_id = WZORCOWA
    for ident in ("a11y-wstep", "a11y-podmiot", "a11y-zakres", "a11y-url", "a11y-status", "a11y-kontakt"):
        bez_id = bez_id.replace(f'id="{ident}"', "")
    bez_id = bez_id.replace("zobowiązuje się zapewnić", "chce zapewnić")   # bez formuły – nie przejdzie weryfikacji F17
    siec = Siec({
        "https://gmina-przykladowa.example.pl/": _home('<a href="/deklaracja-dostepnosci">Deklaracja dostępności</a>'),
        "https://gmina-przykladowa.example.pl/deklaracja-dostepnosci": bez_id.replace('id="a11y-', 'data-x="a11y-'),
    })
    wynik = _sprawdz(siec)
    assert wynik["status"] == STATUS_NO_A11Y
    assert wynik["walidacja"]["rodzaj_podmiotu"] == "publiczny"
    assert wynik["walidacja"]["ocena"] == "niezgodna"
    assert wynik["walidacja"]["struktura"] == "bez_identyfikatorow"


def test_shop_validation_skipped_with_entity_type():
    siec = Siec({
        "https://sklep.example.pl/": _home('<a href="/dostepnosc-uslug">Deklaracja dostępności</a>'),
        "https://sklep.example.pl/dostepnosc-uslug": PAD,
    })
    walidacja = _sprawdz(siec, url="https://sklep.example.pl/")["walidacja"]
    assert walidacja["wykonano"] is False and walidacja["rodzaj_podmiotu"] == "prywatny"
