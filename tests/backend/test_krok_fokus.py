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


def test_step_runs_only_on_start_page():
    assert krok_fokusu.KROK.nazwa == "fokus" and krok_fokusu.KROK.tylko_startowa
