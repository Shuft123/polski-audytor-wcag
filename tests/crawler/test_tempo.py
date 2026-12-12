"""Wspólny limit tempa crawlera i skanu (audytor.crawler.tempo, sprint 3) – bez przeglądarki."""

from audytor.crawler.tempo import RateLimiter

START = "https://www.gmina.pl/"


class _Zegar:
    def __init__(self, t: float = 1000.0):
        self.t = t
        self.pauzy: list[float] = []

    def __call__(self) -> float:
        return self.t

    def spij(self, s: float) -> None:
        self.pauzy.append(s)
        self.t += s


def test_old_import_path_still_works():
    from audytor.crawler.crawl import RateLimiter as Z_Crawl

    assert Z_Crawl is RateLimiter


def test_limiter_module_does_not_need_playwright():
    """Limiter jest lekki – można go użyć np. w API albo w zadaniu odkrywania bez ładowania przeglądarki."""
    import subprocess
    import sys

    kod = "import sys; import audytor.crawler.tempo; print('playwright' in sys.modules)"
    wynik = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, check=True)
    assert wynik.stdout.strip() == "False"


def test_same_site_without_www_waits_other_site_does_not():
    zegar = _Zegar()
    limiter = RateLimiter(2.0, clock=zegar, sleep=zegar.spij)
    limiter.visited(START)
    zegar.t += 0.5
    assert limiter.wait("https://example.com/") == 0
    assert limiter.wait("https://gmina.pl/a") == 1.5
    assert zegar.pauzy == [1.5]


def test_last_visit_carried_to_next_task():
    """Paczka kolejki kończy się, następna startuje w innym zadaniu: pauza musi być zachowana."""
    zegar = _Zegar()
    pierwsza = RateLimiter(5.0, clock=zegar, sleep=zegar.spij)
    pierwsza.visited(START + "a")
    zapisane = pierwsza.last_visit(START)              # → skan.ostatnie_zapytanie w bazie

    zegar.t += 2.0                                      # następne zadanie startuje 2 s później
    druga = RateLimiter(5.0, clock=zegar, sleep=zegar.spij)
    druga.visited(START, at=zapisane)
    assert druga.wait_time(START + "b") == 3.0
    assert RateLimiter(5.0, clock=zegar).wait_time(START + "b") == 0   # bez przeniesienia – brak pauzy


def test_crawl_delay_bigger_than_delay_wins():
    zegar = _Zegar()
    limiter = RateLimiter(1.0, crawl_delay=lambda url: 10.0, clock=zegar, sleep=zegar.spij)
    limiter.visited(START)
    assert limiter.wait_time(START) == 10.0
    assert limiter.last_visit("https://example.com/") is None
