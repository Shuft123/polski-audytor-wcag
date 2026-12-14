"""Krok fokusu w workerze (F8) – limit kroków i pomijanie, bez przeglądarki."""

import pytest

from audytor.worker.kroki import KontekstPodstrony
from audytor.worker.kroki import fokus as krok_fokusu
from audytor.wyniki import WynikStrony

START = "https://gmina-testowa.pl/"


@pytest.mark.parametrize(
    ("parametry", "pozostalo_s", "oczekiwany"),
    [
        ({}, 480, krok_fokusu.LIMIT_KROKOW),                       # domyślnie, czasu dużo
        ({"fokus_max_krokow": 100}, 480, 100),                     # z parametrów skanu
        ({"fokus_max_krokow": 10_000}, 480, krok_fokusu.MAX_LIMIT_KROKOW),  # górna granica
        ({"fokus_max_krokow": 0}, 480, 1),                         # co najmniej 1
        ({"fokus_max_krokow": "abc"}, 480, krok_fokusu.LIMIT_KROKOW),  # śmieci z API -> domyślnie
        ({}, 35, 15),                                              # przycięty do czasu: (35 - 20) / 1 s
        ({}, 22, 0),                                               # za mało czasu na MIN_KROKOW
        ({"fokus_max_krokow": 3}, 23, 3),                          # mały limit z API mieści się w czasie
    ],
)
def test_step_limit(parametry, pozostalo_s, oczekiwany):
    assert krok_fokusu.limit_krokow(parametry, pozostalo_s) == oczekiwany


def test_step_skipped_with_warning_when_time_is_short():
    wynik = WynikStrony(url=START, requested_url=START, sprawdzono="2026-11-28T12:00:00+00:00")

    def otworz(_url):
        raise AssertionError("strona nie powinna być otwierana")

    ctx = KontekstPodstrony(skan_id=1, wynik=wynik, folder=None, jest_startowa=True, ustawienia=None,
                            parametry={}, otworz=otworz, pozostalo_s=lambda: 10)

    krok_fokusu.KROK.funkcja(ctx)

    assert ctx.fokus is None
    assert wynik.ostrzezenia == ["Test fokusu pominięty – za mało czasu skanu"]


def test_subpage_is_not_opened_when_only_start_page_is_tested(tmp_path):
    """Lista podstron (bez trybu „witryna”) działa jak w sprincie 2: fokus tylko na stronie startowej."""
    def otworz(_url):
        raise AssertionError("strona nie powinna być otwierana")

    wynik = WynikStrony(url=START + "kontakt", requested_url=START + "kontakt", sprawdzono="2026-12-14T12:00:00+00:00")
    ctx = KontekstPodstrony(skan_id=1, wynik=wynik, folder=tmp_path, jest_startowa=False, ustawienia=None,
                            parametry={}, otworz=otworz, pozostalo_s=lambda: 400)
    krok_fokusu.KROK.funkcja(ctx)
    assert ctx.fokus is None and wynik.ostrzezenia == []


def test_error_page_is_not_a_template(tmp_path):
    def otworz(_url):
        raise AssertionError("strona nie powinna być otwierana")

    (tmp_path / "dom.html").write_text("<html><body></body></html>", encoding="utf-8")
    wynik = WynikStrony(url=START + "x", requested_url=START + "x", sprawdzono="2026-12-14T12:00:00+00:00",
                        http_status=500)
    ctx = KontekstPodstrony(skan_id=1, wynik=wynik, folder=tmp_path, jest_startowa=False, ustawienia=None,
                            parametry={"tryb": "witryna"}, otworz=otworz, pozostalo_s=lambda: 400)
    krok_fokusu.KROK.funkcja(ctx)
    assert ctx.fokus is None


@pytest.mark.parametrize(
    ("parametry", "oczekiwane"),
    [
        ({}, 1),
        ({"tryb": "lista"}, 1),
        ({"tryb": "witryna"}, krok_fokusu.FOKUS_PODSTRON_WITRYNA),
        ({"tryb": "witryna", "fokus_max_podstron": 1}, 1),         # parametr ma pierwszeństwo przed trybem
        ({"fokus_max_podstron": "6"}, 6),
        ({"fokus_max_podstron": 999}, krok_fokusu.MAX_FOKUS_PODSTRON),
        ({"fokus_max_podstron": "abc"}, 1),
    ],
)
def test_number_of_pages(parametry, oczekiwane):
    assert krok_fokusu.max_podstron(parametry) == oczekiwane
