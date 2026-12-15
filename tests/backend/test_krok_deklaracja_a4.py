"""Krok deklaracji – A4: dostępność samej strony deklaracji (F18 v2, sprint 3), bez bazy i bez przeglądarki."""

from contextlib import contextmanager
from datetime import date
from pathlib import Path

from audytor.ustawienia import Ustawienia
from audytor.wyniki import Problem, WynikStrony
from audytor.worker.kroki import KontekstSkanu
from audytor.worker.kroki import deklaracja as krok

START = "https://gmina-testowa.pl/"
DEKLARACJA = START + "deklaracja-dostepnosci"


def _walidacja():
    from audytor.deklaracja.walidacja import waliduj_deklaracje

    html = (Path(__file__).resolve().parents[1] / "data" / "deklaracje" / "wzorcowa-2-0.html").read_text(
        encoding="utf-8").replace('href="https://gmina-przykladowa.example.pl/"', f'href="{START}"')
    return waliduj_deklaracje(html, DEKLARACJA, date(2026, 12, 15), adres_witryny=START).to_dict()


def _problem(url, regula, status="blad", zrodlo="axe"):
    return Problem(url_podstrony=url, zrodlo=zrodlo, regula=regula, kryteria_wcag=["1.4.3"], status=status,
                   selektor=f"#{regula}")


def _ctx(monkeypatch, podstrony, otworz=None, pozostalo=300.0):
    wynik = {"site_url": START, "found": True, "declaration_url": DEKLARACJA, "method": "link", "confidence": 0.95,
             "verified": True, "a11y_ids": [], "missing_required_ids": [], "candidates": [], "warnings": [],
             "status": "zweryfikowana", "walidacja": _walidacja()}
    monkeypatch.setattr(krok, "sprawdz_deklaracje", lambda url, **kw: dict(wynik))

    def brak_przegladarki(url):
        raise AssertionError("nie powinno otwierać przeglądarki")

    return KontekstSkanu(
        skan_id=1, url_startowy=START, podstrony=podstrony, folder_skanu=Path("/nie-istnieje"),
        ustawienia=Ustawienia(opoznienie_s=0), parametry={}, otworz=otworz or brak_przegladarki,
        pozostalo_s=lambda: pozostalo,
    )


def _a4(ctx):
    return next(s for s in ctx.deklaracja["walidacja"]["sprawdzenia"] if s["kod"] == "A4")


def test_a4_uses_axe_result_of_scanned_declaration_page(monkeypatch):
    strona = WynikStrony(url=DEKLARACJA, requested_url=DEKLARACJA, sprawdzono="2026-12-15T10:00:00+00:00",
                         problemy=[_problem(DEKLARACJA, "color-contrast"), _problem(DEKLARACJA, "link-name"),
                                   _problem(DEKLARACJA, "region", status="do_weryfikacji")])
    ctx = _ctx(monkeypatch, [strona])
    krok.sprawdz_deklaracje_witryny(ctx)
    a4 = _a4(ctx)
    assert a4["wynik"] == "blad" and "2 naruszeń" in a4["szczegoly"] and "wynik tej podstrony" in a4["szczegoly"]
    assert ctx.deklaracja["walidacja"]["ocena"] == "niezgodna"


def test_a4_clean_page_keeps_compliant(monkeypatch):
    strona = WynikStrony(url=DEKLARACJA, requested_url=DEKLARACJA, sprawdzono="2026-12-15T10:00:00+00:00")
    ctx = _ctx(monkeypatch, [strona])
    krok.sprawdz_deklaracje_witryny(ctx)
    assert _a4(ctx)["wynik"] == "ok"
    assert ctx.deklaracja["walidacja"]["ocena"] == "zgodna"


def test_a4_separate_audit_when_page_not_scanned(monkeypatch):
    otwarte = []

    class _Strona:
        final_url = DEKLARACJA
        page = object()

    @contextmanager
    def otworz(url):
        otwarte.append(url)
        yield _Strona()

    import audytor.axe.uruchom as uruchom

    monkeypatch.setattr(uruchom, "uruchom_axe", lambda page: {"violations": [], "incomplete": []})
    ctx = _ctx(monkeypatch, [], otworz=otworz)
    krok.sprawdz_deklaracje_witryny(ctx)
    assert otwarte == [DEKLARACJA]
    a4 = _a4(ctx)
    assert a4["wynik"] == "ok" and "osobny audyt" in a4["szczegoly"]


def test_a4_skipped_without_time(monkeypatch):
    ctx = _ctx(monkeypatch, [], pozostalo=krok.ZAPAS_DEKLARACJI_S + 1)   # na deklarację wystarczy, na A4 – nie
    monkeypatch.setattr(krok, "ZAPAS_A4_S", krok.ZAPAS_DEKLARACJI_S + 10)
    krok.sprawdz_deklaracje_witryny(ctx)
    assert _a4(ctx)["wynik"] == "nie_dotyczy"


def test_a4_browser_error_is_warning_not_failure(monkeypatch):
    @contextmanager
    def otworz(url):
        raise RuntimeError("Timeout 30000 ms")
        yield

    ctx = _ctx(monkeypatch, [], otworz=otworz)
    krok.sprawdz_deklaracje_witryny(ctx)
    a4 = _a4(ctx)
    assert a4["wynik"] == "ostrzezenie" and "Timeout" in a4["szczegoly"]
    assert ctx.deklaracja["status"] == "zweryfikowana"


def test_no_a4_for_pdf_declaration(monkeypatch):
    from audytor.deklaracja.walidacja import waliduj_deklaracje

    ctx = _ctx(monkeypatch, [])
    pdf = {"site_url": START, "found": True, "declaration_url": START + "d.pdf", "method": "link", "confidence": 0.7,
           "verified": False, "a11y_ids": [], "missing_required_ids": [], "candidates": [], "warnings": [],
           "status": "dokument",
           "walidacja": waliduj_deklaracje("", START + "d.pdf", dokument=True).to_dict()}
    monkeypatch.setattr(krok, "sprawdz_deklaracje", lambda url, **kw: pdf)
    krok.sprawdz_deklaracje_witryny(ctx)
    assert [s["kod"] for s in ctx.deklaracja["walidacja"]["sprawdzenia"]] == ["A3"]
