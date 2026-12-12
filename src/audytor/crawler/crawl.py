"""Crawling wielu podstron jednej witryny (F1 v1, F2 – sprint 2).

Od strony startowej przechodzimy wszerz (BFS) po linkach wewnętrznych:
- tylko ta sama witryna (`www.` bez znaczenia, poddomeny to inne witryny – jak w links.is_internal),
- limit głębokości (`max_depth`: 0 = tylko strona startowa, 1 = + linki ze startowej, …),
- limit liczby stron (`max_pages`, łącznie ze startową) i opcjonalnie limit czasu,
- deduplikacja: bez #, parametrów śledzących (utm_*/fbclid…), schematu (http/https) i `www.`, a po wczytaniu
  także adres końcowy – dwa linki przekierowujące w to samo miejsce dają jedną stronę,
- strona startowa przekierowująca na inną witrynę (np. gmina.pl -> bip.gmina.pl) – crawlujemy witrynę docelową,
- robots.txt dla KAŻDEJ podstrony (sprawdza Renderer.open; zablokowane linki nawet nie trafiają do kolejki),
- limit tempa na witrynę: pauza `delay_s` albo Crawl-delay z robots.txt, jeśli większy (F2),
- opcjonalnie mapa witryny (`use_sitemap`, sprint 3): adresy z sitemap.xml trafiają do kolejki po linkach ze
  strony startowej, z głębokością 1 i `found_on = "sitemap.xml"` (sitemap.py).

Szybkie odkrywanie podstron (tryb „witryna”, sprint 3): `save_snapshots=False` + Renderer z
`render.discovery_options()` – bez migawek, obrazków, czcionek i przewijania; zostaje lista adresów w crawl.json.

Użycie:

    with Renderer() as renderer:
        wynik = SiteCrawler(renderer, CrawlOptions(max_depth=2, max_pages=20)).crawl(
            "https://www.wasilkow.pl/", out_dir=Path("wyniki/wasilkow-pl"))
    wynik.page_urls()        # sprawdzone podstrony – np. parametry["podstrony"] skanu
    wynik.save(folder)       # crawl.json (format: docs/kontrakt-danych.md, sekcja 1.7)

Hak `on_page(opened, strona)` dostaje otwartą stronę w tej samej sesji przeglądarki – inne moduły
(axe, fokus) mogą działać podczas crawlowania, bez ponownego renderowania.
"""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .links import is_internal, normalize_url, strip_tracking
from .render import OpenedPage, PageLinks, Renderer, RenderError, RobotsDisallowedError
from .sitemap import DEFAULT_MAX_URLS as SITEMAP_DEFAULT_MAX_URLS
from .sitemap import SITEMAP_SOURCE, Fetch, SitemapResult, http_fetch, read_sitemaps
from .snapshot import save_snapshot, slug_for_url
from .tempo import RateLimiter, crawl_delay_from_renderer  # noqa: F401 – RateLimiter: dawny import stąd

CRAWL_FILE = "crawl.json"
CRAWL_SCHEMA_VERSION = "1.1"   # 1.1 (sprint 3): pole "sitemap", "z_sitemap" w podsumowaniu
MAX_PAGES_LIMIT = 500          # twardy limit – większe witryny to zadanie kolejki (F4, sprint 3)
MAX_DEPTH_LIMIT = 10

# Status strony w wyniku crawlowania
OK = "ok"                      # wczytana (także z kodem HTTP >= 400 – wtedy jej linków nie śledzimy)
BLAD = "blad"                  # nie udało się wczytać (timeout, brak połączenia, plik zamiast strony…)
POMINIETA = "pominieta"        # świadomie pominięta (robots.txt, przekierowanie poza witrynę, duplikat)

# Dlaczego crawlowanie się skończyło
KONIEC_KOLEJKI = "kolejka_pusta"
KONIEC_LIMIT_STRON = "limit_stron"
KONIEC_LIMIT_CZASU = "limit_czasu"
KONIEC_START = "strona_startowa_niedostepna"
KONIEC_DOSC_ADRESOW = "dosc_adresow"       # enough_urls: znaleziono dość adresów, dalej nie wczytujemy


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def crawl_key(url: str) -> str:
    """Klucz deduplikacji: bez schematu (http/https), bez `www.`, bez `#` i parametrów śledzących.

    http://, https://, z www. i bez – to ta sama strona; bez tego każdy wariant linku byłby wczytywany
    osobno i zjadał limit stron.
    """
    parts = urlsplit(strip_tracking(normalize_url(url) or url))
    host = (parts.hostname or "").removeprefix("www.")
    netloc = f"{host}:{parts.port}" if parts.port else host
    return netloc + (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


@dataclass
class CrawlOptions:
    max_depth: int = 2
    max_pages: int = 20
    delay_s: float = 1.0                  # pauza między stronami tej samej witryny
    time_budget_s: float | None = None    # None = bez limitu czasu
    save_snapshots: bool = True           # False = tylko odkrywanie adresów (bez zrzutów, szybciej)
    follow_error_pages: bool = False      # czy śledzić linki ze stron z kodem HTTP >= 400
    use_sitemap: bool = False             # dołóż adresy z sitemap.xml (gdy max_depth >= 1)
    sitemap_max_urls: int = SITEMAP_DEFAULT_MAX_URLS   # ile adresów najwyżej wziąć z map witryny
    # Odkrywanie podstron do skanu (sprint 3): przestań wczytywać strony, gdy wczytane (HTTP < 400) + czekające
    # w kolejce dają już tyle adresów. Reszta zostaje w `not_visited` – to też gotowe adresy do skanu.
    # None = wczytuj do limitu stron / głębokości / czasu (zwykły crawl).
    enough_urls: int | None = None

    def __post_init__(self) -> None:
        if not 0 <= self.max_depth <= MAX_DEPTH_LIMIT:
            raise ValueError(f"max_depth musi być w zakresie 0–{MAX_DEPTH_LIMIT}")
        if not 1 <= self.max_pages <= MAX_PAGES_LIMIT:
            raise ValueError(f"max_pages musi być w zakresie 1–{MAX_PAGES_LIMIT}")
        if self.delay_s < 0:
            raise ValueError("delay_s nie może być ujemne")
        if not 0 <= self.sitemap_max_urls <= 50_000:
            raise ValueError("sitemap_max_urls musi być w zakresie 0–50000")
        if self.enough_urls is not None and self.enough_urls < 1:
            raise ValueError("enough_urls musi być co najmniej 1 (albo None)")


@dataclass
class CrawledPage:
    """Jedna odwiedzona (albo świadomie pominięta) strona."""

    url: str                          # adres z kolejki (znormalizowany)
    depth: int
    found_on: str | None              # strona, na której znaleziono link (None = startowa)
    status: str                       # ok | blad | pominieta
    final_url: str | None = None      # adres po przekierowaniach
    http_status: int | None = None
    title: str | None = None
    snapshot: str | None = None       # nazwa folderu migawki (gdy save_snapshots)
    new_links: int = 0                # ile nowych adresów ta strona dodała do kolejki
    render_ms: int | None = None
    reason: str | None = None         # powód błędu / pominięcia
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CrawlResult:
    start_url: str
    options: CrawlOptions
    started_at: str
    site_url: str | None = None       # witryna crawlowana; inna niż start_url, gdy startowa przekierowuje
    finished_at: str | None = None
    stop_reason: str | None = None
    pages: list[CrawledPage] = field(default_factory=list)
    not_visited: list[dict] = field(default_factory=list)       # {url, depth, found_on, reason} – ponad limit
    blocked_by_robots: list[str] = field(default_factory=list)  # linki wewnętrzne zablokowane w robots.txt
    documents: list[str] = field(default_factory=list)          # linki do PDF/DOCX… z całej witryny
    sitemap: dict | None = None       # odczyt map witryny (use_sitemap); None = nie czytano

    def page_urls(self) -> list[str]:
        """Adresy końcowe sprawdzonych stron (status ok, HTTP < 400), w kolejności odwiedzin."""
        return [p.final_url for p in self.pages
                if p.status == OK and p.final_url and (p.http_status or 200) < 400]

    def summary(self) -> dict:
        def ile(status: str) -> int:
            return sum(1 for p in self.pages if p.status == status)

        return {
            "ok": ile(OK),
            "blad": ile(BLAD),
            "pominieta": ile(POMINIETA),
            "nie_odwiedzone": len(self.not_visited),
            "zablokowane_robots": len(self.blocked_by_robots),
            "dokumenty": len(self.documents),
            "max_glebokosc": max((p.depth for p in self.pages if p.status == OK), default=0),
            "z_sitemap": sum(1 for p in self.pages if p.status == OK and p.found_on == SITEMAP_SOURCE),
        }

    def to_dict(self) -> dict:
        return {
            "schema_version": CRAWL_SCHEMA_VERSION,
            "start_url": self.start_url,
            "site_url": self.site_url or self.start_url,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "stop_reason": self.stop_reason,
            "options": asdict(self.options),
            "summary": self.summary(),
            "pages": [p.to_dict() for p in self.pages],
            "not_visited": self.not_visited,
            "blocked_by_robots": self.blocked_by_robots,
            "documents": self.documents,
            "sitemap": self.sitemap,
        }

    def save(self, folder: str | Path) -> Path:
        path = Path(folder) / CRAWL_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path


def load_crawl(folder: str | Path) -> dict:
    """Wczytuje crawl.json (pomocnicze dla innych modułów)."""
    return json.loads((Path(folder) / CRAWL_FILE).read_text(encoding="utf-8"))


class SiteCrawler:
    """Przechodzi witrynę od strony startowej (BFS) z limitami głębokości, liczby stron i tempa."""

    def __init__(
        self,
        renderer: Renderer,
        options: CrawlOptions | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        limiter: RateLimiter | None = None,
        sitemap_fetch: Fetch | None = None,
    ):
        """`limiter` – wspólny limit tempa ze skanem (np. odkrywanie podstron w zadaniu kolejki, które
        potem zapisuje czas ostatniego zapytania przy skanie). Domyślnie crawler tworzy własny.
        `sitemap_fetch(url) -> bytes` – pobieranie pliku mapy (testy); domyślnie HTTP z User-Agentem crawlera."""
        self.renderer = renderer
        self.options = options or CrawlOptions()
        self._clock = clock
        self._sitemap_fetch = sitemap_fetch
        self.limiter = limiter or RateLimiter(
            self.options.delay_s,
            crawl_delay=crawl_delay_from_renderer(renderer),
            clock=clock,
            sleep=sleep,
        )

    def crawl(
        self,
        start_url: str,
        out_dir: str | Path | None = None,
        on_page: Callable[[OpenedPage, CrawledPage], None] | None = None,
        on_result: Callable[[CrawledPage], None] | None = None,
    ) -> CrawlResult:
        """Crawluje witrynę. `out_dir` – folder na migawki i crawl.json (wymagany przy save_snapshots).

        `on_page(opened, strona)` – wywoływany dla każdej wczytanej strony, gdy jest jeszcze otwarta;
        błąd w haku jest zapisywany w `warnings` strony i nie przerywa crawlowania.
        `on_result(strona)` – wywoływany po każdej stronie (np. do wypisywania postępu).
        """
        opts = self.options
        start = normalize_url(start_url)
        if start is None:
            raise ValueError(f"Nieprawidłowy adres (wymagany http/https): {start_url!r}")
        start = strip_tracking(start)
        if opts.save_snapshots and out_dir is None:
            raise ValueError("save_snapshots wymaga out_dir")
        out = Path(out_dir) if out_dir is not None else None

        result = CrawlResult(start_url=start, options=opts, started_at=_now_iso(), site_url=start)
        site = start                         # zmienia się tylko, gdy strona startowa przekierowuje na inną witrynę
        queue: deque[tuple[str, int, str | None]] = deque([(start, 0, None)])
        seen = {crawl_key(start)}            # adresy już w kolejce albo odwiedzone
        blocked: dict[str, None] = {}        # zbiór z zachowaniem kolejności
        documents: dict[str, None] = {}
        used_names: set[str] = set()
        visited_finals: set[str] = set()     # adresy końcowe stron już zapisanych jako „ok”
        began = self._clock()
        visited = 0

        def finish(page: CrawledPage) -> None:
            result.pages.append(page)
            if on_result is not None:
                on_result(page)

        def found_urls() -> int:
            return sum(1 for p in result.pages if p.status == OK and (p.http_status or 200) < 400) + len(queue)

        while queue:
            if visited >= opts.max_pages:
                result.stop_reason = KONIEC_LIMIT_STRON
                break
            if opts.enough_urls is not None and visited > 0 and found_urls() >= opts.enough_urls:
                result.stop_reason = KONIEC_DOSC_ADRESOW
                break
            # strona startowa zawsze – bez niej nie ma czego zwrócić; limit czasu liczy się od następnej
            if opts.time_budget_s is not None and visited > 0 and self._clock() - began > opts.time_budget_s:
                result.stop_reason = KONIEC_LIMIT_CZASU
                break

            url, depth, parent = queue.popleft()
            page = CrawledPage(url=url, depth=depth, found_on=parent, status=BLAD)

            # robots.txt sprawdzamy przed pauzą – do zablokowanej strony nie wysyłamy zapytania.
            if self.renderer.robots is not None and not self.renderer.robots.can_fetch(url):
                policy = self.renderer.robots.policy_for(url)
                page.status = POMINIETA
                page.reason = ("robots.txt nieosiągalny" if policy.status == "unreachable"
                               else "zablokowane w robots.txt")
                finish(page)
                if depth == 0:
                    result.stop_reason = KONIEC_START
                    break
                continue

            self.limiter.wait(url)
            visited += 1
            try:
                with self.renderer.open(url) as opened:
                    links, site = self._handle_page(opened, page, site, out, used_names, visited_finals, on_page)
                    result.site_url = site
                    if links is not None:
                        for u in links.blocked_by_robots:
                            blocked.setdefault(u, None)
                        for u in links.documents:
                            documents.setdefault(u, None)
                        follow = (page.http_status or 200) < 400 or opts.follow_error_pages
                        if follow and depth < opts.max_depth:
                            for link in links.internal:
                                link = strip_tracking(link)
                                key = crawl_key(link)
                                if key in seen or not is_internal(link, site):
                                    continue
                                seen.add(key)
                                queue.append((link, depth + 1, page.final_url))
                                page.new_links += 1
                        # adres końcowy też jest „widziany” – link do niego nie wróci do kolejki
                        if page.final_url:
                            seen.add(crawl_key(page.final_url))
            except RobotsDisallowedError as exc:     # np. przekierowanie na adres zablokowany w robots.txt
                page.status = POMINIETA
                page.reason = str(exc)
            except RenderError as exc:
                page.status = BLAD
                page.reason = str(exc)
            except Exception as exc:  # noqa: BLE001 – jedna zepsuta strona nie przerywa crawlowania
                page.status = BLAD
                page.reason = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
            finally:
                self.limiter.visited(url)

            finish(page)
            if depth == 0 and page.status != OK:
                result.stop_reason = KONIEC_START
                break
            if depth == 0 and opts.use_sitemap and opts.max_depth >= 1:
                # Po stronie startowej: znamy już witrynę (także po przekierowaniu), linki z menu są w kolejce
                # przed adresami z mapy – mapa uzupełnia to, do czego nie prowadzi żaden link.
                result.sitemap = self._add_sitemap(site, queue, seen, documents)
        else:
            result.stop_reason = KONIEC_KOLEJKI

        if result.stop_reason in (KONIEC_LIMIT_STRON, KONIEC_LIMIT_CZASU, KONIEC_DOSC_ADRESOW):
            reason = {KONIEC_LIMIT_STRON: "limit stron", KONIEC_LIMIT_CZASU: "limit czasu",
                      KONIEC_DOSC_ADRESOW: "dość adresów"}[result.stop_reason]
            result.not_visited = [{"url": u, "depth": d, "found_on": parent, "reason": reason}
                                  for u, d, parent in queue]

        visited_ok = {crawl_key(p.final_url) for p in result.pages if p.status == OK and p.final_url}
        result.blocked_by_robots = list(blocked)
        result.documents = list(documents)
        # link zablokowany w robots.txt nie może jednocześnie być stroną odwiedzoną
        result.blocked_by_robots = [u for u in result.blocked_by_robots if crawl_key(u) not in visited_ok]
        result.finished_at = _now_iso()
        if out is not None:
            result.save(out)
        return result

    # --- pomocnicze ---------------------------------------------------------------------------
    def _add_sitemap(self, site: str, queue: deque, seen: set[str], documents: dict[str, None]) -> dict:
        """Dokłada do kolejki adresy z map witryny. Mapa to tylko dodatek: żaden jej błąd – także nieprzewidziany –
        nie przerywa crawlowania; trafia do `sitemap.warnings` w crawl.json."""
        fetch = self._sitemap_fetch or http_fetch(getattr(self.renderer, "user_agent", "") or "PolskiAudytorWCAG")
        try:
            sm = read_sitemaps(site, fetch, robots=self.renderer.robots, limiter=self.limiter,
                               max_urls=self.options.sitemap_max_urls)
        except Exception as exc:  # noqa: BLE001
            sm = SitemapResult(warnings=[f"Nie udało się odczytać mapy witryny: {type(exc).__name__}: {exc}"])
        added = 0
        for url in sm.urls:
            key = crawl_key(url)
            if key in seen or not is_internal(url, site):
                continue
            seen.add(key)
            queue.append((url, 1, SITEMAP_SOURCE))
            added += 1
        for url in sm.documents:
            documents.setdefault(url, None)
        info = sm.to_dict()
        info["dodane_do_kolejki"] = added      # nowe adresy – reszta była już w linkach strony startowej
        return info

    def _handle_page(self, opened: OpenedPage, page: CrawledPage, site: str, out: Path | None,
                     used_names: set[str], visited_finals: set[str],
                     on_page) -> tuple[PageLinks | None, str]:
        """Uzupełnia `page`; zwraca (linki strony albo None, gdy pominięta; witrynę crawlowaną)."""
        final = strip_tracking(normalize_url(opened.final_url) or opened.final_url)
        page.final_url = final
        page.http_status = opened.http_status
        page.render_ms = opened.render_ms
        page.warnings = list(opened.warnings)

        if not is_internal(final, site):
            if page.depth == 0:
                # strona startowa przekierowuje na inną witrynę (np. nowa domena urzędu) – crawlujemy tamtą
                page.warnings.append(f"Strona startowa przekierowuje na inną witrynę – crawlujemy {final}")
                site = final
            else:
                page.status = POMINIETA
                page.reason = f"przekierowanie poza witrynę: {final}"
                return None, site
        if crawl_key(final) in visited_finals:   # np. /stary-kontakt -> /kontakt, już odwiedzony
            page.status = POMINIETA
            page.reason = f"ta sama strona co {final} (przekierowanie)"
            return None, site
        visited_finals.add(crawl_key(final))

        page.status = OK
        try:
            page.title = opened.page.title()
        except Exception:  # noqa: BLE001 – tytuł nie jest konieczny
            page.title = None

        if self.options.save_snapshots and out is not None:
            snapshot = self.renderer.capture(opened)
            name = _unique_name(slug_for_url(final), used_names)
            save_snapshot(snapshot, out, name=name)
            page.snapshot = name
            # ostrzeżenia migawki zawierają już te z renderowania; dopisujemy własne (np. o przekierowaniu)
            page.warnings = list(snapshot.warnings) + [w for w in page.warnings if w not in snapshot.warnings]
            links = PageLinks(snapshot.links_internal, snapshot.links_blocked_by_robots,
                              snapshot.documents, snapshot.links_external_count)
        else:
            links = self.renderer.page_links(opened)

        if on_page is not None:
            try:
                on_page(opened, page)
            except Exception as exc:  # noqa: BLE001 – błąd w haku innego modułu nie przerywa crawlowania
                page.warnings.append(f"on_page: {type(exc).__name__}: {exc}")
        return links, site


def _unique_name(base: str, used: set[str]) -> str:
    name, n = base, 2
    while name in used:
        name = f"{base[:56]}-{n}"
        n += 1
    used.add(name)
    return name
