"""Deklaracja dostępności w przebiegu skanu (F17 + F18 v1/v2, sprint 2–3) – krok `worker/kroki/deklaracja.py`,
worker bez brokera i bez sieci."""

from datetime import date, datetime, timezone
from pathlib import Path

from audytor.db import Skan, StatusSkanu, wynik_deklaracji_dict
from audytor.deklaracja import RendererFetcher
from audytor.deklaracja.przebieg import STATUS_ERROR

START = "https://gmina-testowa.pl/"


def _skan(sesje, parametry=None) -> int:
    with sesje() as sesja:
        skan = Skan(url_startowy=START, status=StatusSkanu.OCZEKUJE, utworzono=datetime.now(timezone.utc),
                    parametry=parametry or {})
        sesja.add(skan)
        sesja.commit()
        return skan.id


def _wykonaj(sesje, ustawienia, udawany_skan, skan_id, **kw):
    from audytor.worker.zadania import wykonaj_skan

    return wykonaj_skan(sesje, skan_id, ustawienia, renderer=udawany_skan["renderer"], spij=lambda _s: None, **kw)


def _deklaracja(sesje, skan_id):
    with sesje() as sesja:
        return wynik_deklaracji_dict(sesja.get(Skan, skan_id))


def test_declaration_result_saved_with_validation(sesje, ustawienia, udawany_skan, udawana_deklaracja):
    skan_id = _skan(sesje)
    assert _wykonaj(sesje, ustawienia, udawany_skan, skan_id) == StatusSkanu.ZAKONCZONY

    wynik = _deklaracja(sesje, skan_id)
    assert wynik["znaleziono"] is True and wynik["status"] == "zweryfikowana"
    assert wynik["url_deklaracji"] == START + "deklaracja-dostepnosci"
    assert wynik["walidacja"]["ocena"] == "zgodna"
    url, kw = udawana_deklaracja["wywolania"][0]
    assert url == START
    assert kw["delay"] == ustawienia.opoznienie_s
    assert isinstance(kw["browser"], RendererFetcher)      # przeglądarka skanu jako zapasowe pobieranie


def test_home_page_dom_from_snapshot_passed_to_search(sesje, ustawienia, udawany_skan, udawana_deklaracja,
                                                      monkeypatch, wynik_strony, tmp_path):
    from audytor.worker import zadania

    folder = tmp_path / "migawka"
    folder.mkdir()
    (folder / "dom.html").write_text("<html>strona główna</html>", encoding="utf-8")
    monkeypatch.setattr(zadania, "skanuj_strone", lambda r, url, out, name=None: (wynik_strony, folder))

    _wykonaj(sesje, ustawienia, udawany_skan, _skan(sesje))
    assert udawana_deklaracja["wywolania"][0][1]["html"] == "<html>strona główna</html>"


def test_missing_snapshot_dom_lets_search_fetch_page(sesje, ustawienia, udawany_skan, udawana_deklaracja):
    _wykonaj(sesje, ustawienia, udawany_skan, _skan(sesje))      # udawany skan zwraca nieistniejący folder
    assert udawana_deklaracja["wywolania"][0][1]["html"] is None


def test_declaration_error_does_not_fail_scan(sesje, ustawienia, udawany_skan, udawana_deklaracja):
    udawana_deklaracja["wyjatek"] = RuntimeError("robots.txt nieosiągalny")
    skan_id = _skan(sesje)
    assert _wykonaj(sesje, ustawienia, udawany_skan, skan_id) == StatusSkanu.ZAKONCZONY

    wynik = _deklaracja(sesje, skan_id)
    assert wynik["status"] == STATUS_ERROR and wynik["znaleziono"] is False
    assert "robots.txt nieosiągalny" in wynik["ostrzezenia"][0]
    with sesje() as sesja:
        assert len(sesja.get(Skan, skan_id).podstrony) == 1       # podstrona zapisana mimo błędu deklaracji


def test_soft_time_limit_during_declaration_still_finishes_scan(sesje, ustawienia, udawany_skan,
                                                                udawana_deklaracja):
    from celery.exceptions import SoftTimeLimitExceeded

    udawana_deklaracja["wyjatek"] = SoftTimeLimitExceeded()
    skan_id = _skan(sesje)
    assert _wykonaj(sesje, ustawienia, udawany_skan, skan_id) == StatusSkanu.ZAKONCZONY
    assert "limit czasu" in _deklaracja(sesje, skan_id)["ostrzezenia"][0]


def test_declaration_skipped_when_scan_time_runs_out(sesje, ustawienia, udawany_skan, udawana_deklaracja):
    from audytor.worker.kroki.deklaracja import ZAPAS_DEKLARACJI_S

    skan_id = _skan(sesje)
    _wykonaj(sesje, ustawienia, udawany_skan, skan_id, budzet_s=ZAPAS_DEKLARACJI_S - 1)
    assert udawana_deklaracja["wywolania"] == []
    wynik = _deklaracja(sesje, skan_id)
    assert wynik["status"] == STATUS_ERROR and "pominięto" in wynik["ostrzezenia"][0]


def test_declaration_can_be_disabled(sesje, ustawienia, udawany_skan, udawana_deklaracja):
    for parametry in ({"deklaracja": False}, {"pomin_kroki": ["deklaracja"]}):
        skan_id = _skan(sesje, parametry)
        assert _wykonaj(sesje, ustawienia, udawany_skan, skan_id) == StatusSkanu.ZAKONCZONY
        assert udawana_deklaracja["wywolania"] == []
        assert _deklaracja(sesje, skan_id) is None


def test_no_declaration_check_when_no_page_was_scanned(sesje, ustawienia, udawany_skan, udawana_deklaracja):
    from audytor.crawler.render import RenderError

    udawany_skan["wyjatek"] = RenderError("Strona nie odpowiada")
    skan_id = _skan(sesje)
    assert _wykonaj(sesje, ustawienia, udawany_skan, skan_id) == StatusSkanu.BLAD
    assert udawana_deklaracja["wywolania"] == []
    assert _deklaracja(sesje, skan_id) is None


def test_real_validation_of_saved_result_roundtrip(sesje, ustawienia, udawany_skan, monkeypatch):
    """Prawdziwy walidator (bez sieci) – wynik przechodzi przez JSON w bazie bez zmian."""
    from audytor.deklaracja import sprawdz_deklaracje
    from audytor.worker.kroki import deklaracja as krok_deklaracji

    wzorcowa = (Path(__file__).resolve().parents[1] / "data" / "deklaracje" / "wzorcowa-2-0.html").read_text(
        encoding="utf-8").replace('href="https://gmina-przykladowa.example.pl/"', f'href="{START}"')   # A6: ta witryna
    strony = {START + "deklaracja-dostepnosci": wzorcowa}
    home = "".join(f'<a href="/s{i}">S{i}</a>' for i in range(6)) + \
        '<footer><a href="/deklaracja-dostepnosci">Deklaracja dostępności</a></footer>'

    def sprawdz(url, **kw):
        return sprawdz_deklaracje(url, html=home, respect_robots=False, delay=0, dzis=date(2026, 12, 15),
                                  fetch=lambda u: (200, u, strony[u]) if u in strony else (404, u, ""))

    monkeypatch.setattr(krok_deklaracji, "sprawdz_deklaracje", sprawdz)
    skan_id = _skan(sesje)
    _wykonaj(sesje, ustawienia, udawany_skan, skan_id)
    wynik = _deklaracja(sesje, skan_id)
    walidacja = wynik["walidacja"]
    assert walidacja["wersja_walidatora"] == "2"
    for sekcja in ("B", "C", "D"):
        assert walidacja["podsumowanie"][sekcja]["blad"] == 0, sekcja
    wyniki = {s["kod"]: s["wynik"] for s in walidacja["sprawdzenia"]}
    assert wyniki["A6"] == "ok"
    # A4: strony deklaracji nie było w skanie, a udawany renderer nie ma przeglądarki – audyt się nie udał,
    # więc ostrzeżenie (do sprawdzenia ręcznie), a nie błąd i nie przerwany skan.
    assert wyniki["A4"] == "ostrzezenie"
    assert walidacja["ocena"] == "z_uwagami"
    assert not any("html" in k for k in wynik["kandydaci"])
