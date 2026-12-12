"""Limit tempa zapytań na witrynę (F2) – wspólny dla crawlera i skanu (sprint 3).

Lekki moduł bez Playwrighta: importują go crawler (`crawl.SiteCrawler`), worker skanu i – pośrednio – API.

Między stronami tego samego hosta (`www.` bez znaczenia) czekamy `delay_s` albo Crawl-delay z robots.txt,
jeśli jest większy. Gdy skan jest podzielony na kilka zadań (odkrywanie, paczki – docs/kolejka.md), czas
ostatniego zapytania trzeba przenieść między nimi: `last_visit(url)` → zapis w bazie (`skan.ostatnie_zapytanie`)
→ w następnym zadaniu `visited(url, at=...)`. Wtedy limiter musi używać zegara ściennego (`time.time`),
a nie `time.monotonic`, bo ten drugi nie ma sensu między procesami.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import urlsplit


class RateLimiter:
    """Limit tempa zapytań na witrynę. Zegar i usypianie można podmienić w testach."""

    def __init__(
        self,
        delay_s: float,
        crawl_delay: Callable[[str], float | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.delay_s = max(delay_s, 0.0)
        self._crawl_delay = crawl_delay
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    @staticmethod
    def _host(url: str) -> str:
        return (urlsplit(url).hostname or "").removeprefix("www.")

    def wait_time(self, url: str) -> float:
        """Ile sekund trzeba jeszcze poczekać przed zapytaniem o `url` (0 = można od razu)."""
        last = self._last.get(self._host(url))
        if last is None:
            return 0.0
        delay = self.delay_s
        if self._crawl_delay is not None:
            delay = max(delay, self._crawl_delay(url) or 0.0)
        return max(delay - (self._clock() - last), 0.0)

    def wait(self, url: str) -> float:
        pause = self.wait_time(url)
        if pause > 0:
            self._sleep(pause)
        return pause

    def visited(self, url: str, at: float | None = None) -> None:
        """Zapamiętuje zapytanie do witryny `url` – teraz albo w chwili `at` (wg zegara limitera),
        np. odczytanej z bazy po poprzednim zadaniu tego samego skanu."""
        self._last[self._host(url)] = self._clock() if at is None else at

    def last_visit(self, url: str) -> float | None:
        """Chwila ostatniego zapytania do witryny `url` (wg zegara limitera) albo None."""
        return self._last.get(self._host(url))


def crawl_delay_from_renderer(renderer: object) -> Callable[[str], float | None] | None:
    """Crawl-delay z robots.txt, który wczytał już Renderer (None, gdy renderer go nie ma, np. w testach)."""
    robots = getattr(renderer, "robots", None)
    if robots is None:
        return None
    return lambda url: robots.policy_for(url).crawl_delay()
