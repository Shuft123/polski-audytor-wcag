"""Mapa witryny (sitemap.xml) i szybkie odkrywanie podstron (F1, sprint 3)."""

import dataclasses
import gzip
import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from audytor.crawler.robots import parse_robots, robots_url_for
from audytor.crawler.sitemap import (
    PLIK_BLAD,
    PLIK_BRAK,
    PLIK_LIMIT,
    PLIK_OK,
    PLIK_ROBOTS,
    SitemapFetchError,
    parse_sitemap,
    read_sitemaps,
)

SITE = "https://www.gmina.pl/"
NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def _urlset(*locs: str) -> bytes:
    items = "".join(f"<url><loc>{u}</loc><lastmod>2026-01-01</lastmod></url>" for u in locs)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset {NS}>{items}</urlset>'.encode()


def _index(*locs: str) -> bytes:
    items = "".join(f"<sitemap><loc>{u}</loc></sitemap>" for u in locs)
    return f'<?xml version="1.0" encoding="UTF-8"?><sitemapindex {NS}>{items}</sitemapindex>'.encode()


class FakeRobots:
    """Jak RobotsCache, ale z treści robots.txt podanej w teście (bez sieci)."""

    def __init__(self, text: str = ""):
        self.policy = parse_robots(text, robots_url_for(SITE))

    def policy_for(self, url):
        return self.policy

    def can_fetch(self, url):
        return self.policy.can_fetch(url)


class FakeLimiter:
    def __init__(self):
        self.calls = []

    def wait(self, url):
        self.calls.append(("wait", url))
        return 0.0

    def visited(self, url, at=None):
        self.calls.append(("visited", url))


def _fetch(files: dict):
    asked = []

    def fetch(url):
        asked.append(url)
        if url not in files:
            raise SitemapFetchError("HTTP 404", missing=True)
        value = files[url]
        if isinstance(value, Exception):
            raise value
        return value

    fetch.asked = asked
    return fetch


# --- format pliku ----------------------------------------------------------------------------


def test_parse_urlset_with_namespace():
    kind, locs = parse_sitemap(_urlset("https://www.gmina.pl/a", " https://www.gmina.pl/b \n"))
    assert kind == "urlset"
    assert locs == ["https://www.gmina.pl/a", "https://www.gmina.pl/b"]


def test_parse_index_text_and_bad_files():
    assert parse_sitemap(_index("https://www.gmina.pl/s1.xml")) == ("sitemapindex", ["https://www.gmina.pl/s1.xml"])
    assert parse_sitemap(b"https://gmina.pl/a\nhttps://gmina.pl/b\n") == ("text", ["https://gmina.pl/a",
                                                                                 "https://gmina.pl/b"])
    # wasilkow.pl: poprawna mapa owinięta w niestandardowy <xml> – czytamy ją mimo to
    owinieta = b'<?xml version="1.0"?>\n<xml version="1.0">' + _urlset("https://gmina.pl/a").split(b"?>", 1)[1] + b"</xml>"
    assert parse_sitemap(owinieta) == ("urlset", ["https://gmina.pl/a"])
    with pytest.raises(SitemapFetchError, match="nieprawidłowy XML"):
        parse_sitemap(b"<urlset><url><loc>x</url>")
    with pytest.raises(SitemapFetchError, match="nieznany format"):
        parse_sitemap(b"<rss><channel/></rss>")
    # CMS zwraca stronę główną zamiast mapy – to „brak mapy”, a nie błąd
    with pytest.raises(SitemapFetchError) as exc:
        parse_sitemap(b"<!DOCTYPE html><html><body>Start</body></html>")
    assert exc.value.missing


# --- odczyt map witryny ----------------------------------------------------------------------


def test_read_index_gzip_filters_and_documents():
    robots = FakeRobots(
        "User-agent: *\nDisallow: /prywatne/\n"
        "Sitemap: https://www.gmina.pl/sitemap_index.xml\n"
    )
    files = {
        "https://www.gmina.pl/sitemap_index.xml": _index("https://www.gmina.pl/strony.xml",
                                                         "https://www.gmina.pl/aktualnosci.xml.gz"),
        "https://www.gmina.pl/strony.xml": _urlset(
            "https://www.gmina.pl/",
            "https://gmina.pl/kontakt?utm_source=x",          # bez www. i z utm – ta sama witryna
            "http://www.gmina.pl/kontakt",                    # ten sam adres (http, www.) – duplikat
            "https://bip.gmina.pl/",                          # poddomena = inna witryna
            "https://www.gmina.pl/prywatne/panel",            # robots.txt
            "https://www.gmina.pl/pliki/budzet.pdf",          # dokument
            "https://www.gmina.pl/logo.png",                  # obrazek – pomijany
        ),
        "https://www.gmina.pl/aktualnosci.xml.gz": gzip.compress(_urlset("https://www.gmina.pl/aktualnosci/1")),
    }
    limiter = FakeLimiter()
    wynik = read_sitemaps(SITE, _fetch(files), robots=robots, limiter=limiter)

    assert wynik.urls == ["https://www.gmina.pl/", "https://gmina.pl/kontakt", "https://www.gmina.pl/aktualnosci/1"]
    assert wynik.documents == ["https://www.gmina.pl/pliki/budzet.pdf"]
    assert wynik.skipped == {"inna_witryna": 1, "robots": 1, "ponad_limit": 0, "nieprawidlowy_adres": 0}
    assert [f["status"] for f in wynik.files] == [PLIK_OK, PLIK_OK, PLIK_OK]
    assert wynik.warnings == []
    # każdy plik mapy to zapytanie do witryny – przez limit tempa
    assert [c for c in limiter.calls if c[0] == "wait"] == [("wait", f["url"]) for f in wynik.files]
    assert len(limiter.calls) == 6


def test_default_sitemap_missing_is_not_a_warning_but_declared_one_is():
    wynik = read_sitemaps(SITE, _fetch({}), robots=FakeRobots(""))
    assert wynik.files == [{"url": "https://www.gmina.pl/sitemap.xml", "status": PLIK_BRAK, "urls": 0,
                            "error": "HTTP 404"}]
    assert wynik.urls == [] and wynik.warnings == []

    zadeklarowana = FakeRobots("User-agent: *\nSitemap: https://www.gmina.pl/mapa.xml\n")
    wynik = read_sitemaps(SITE, _fetch({}), robots=zadeklarowana)
    assert wynik.files[0]["url"] == "https://www.gmina.pl/mapa.xml"      # tylko ta z robots.txt
    assert len(wynik.files) == 1
    assert "mapa.xml" in wynik.warnings[0]


def test_errors_and_limits_do_not_stop_reading():
    files = {
        "https://www.gmina.pl/sitemap.xml": _index(*[f"https://www.gmina.pl/m{i}.xml" for i in range(4)]),
        "https://www.gmina.pl/m0.xml": SitemapFetchError("HTTP 500"),
        "https://www.gmina.pl/m1.xml": _urlset(*[f"https://www.gmina.pl/s{i}" for i in range(5)]),
        "https://www.gmina.pl/m2.xml": _urlset("https://www.gmina.pl/x"),
    }
    wynik = read_sitemaps(SITE, _fetch(files), max_urls=3, max_files=3)
    statusy = {f["url"].rsplit("/", 1)[-1]: f["status"] for f in wynik.files}
    assert statusy == {"sitemap.xml": PLIK_OK, "m0.xml": PLIK_BLAD, "m1.xml": PLIK_OK,
                       "m2.xml": PLIK_LIMIT, "m3.xml": PLIK_LIMIT}
    assert wynik.urls == [f"https://www.gmina.pl/s{i}" for i in range(3)]
    assert wynik.skipped["ponad_limit"] == 2
    assert any("HTTP 500" in w for w in wynik.warnings)
    assert any("limit 3" in w for w in wynik.warnings)


@pytest.mark.parametrize("plik, ostrzezenie", [
    (b"<urlset></urlset>", "nie zawiera żadnych adresów"),
    (b"<sitemapindex/>", "nie zawiera żadnych adresów"),
    # adresy w niestandardowym znaczniku – formalnie mapa, ale nic z niej nie wynika
    (b"<urlset><url><link>https://www.gmina.pl/a</link></url><url><link>x</link></url></urlset>",
     "2 wpisów <url> bez adresu <loc>"),
    (_urlset("/wzgledny", "ftp://www.gmina.pl/plik", "https://www.gmina.pl/ok"), "2 nieprawidłowych adresów"),
    # mapa po zmianie domeny urzędu wciąż wskazuje starą domenę
    (_urlset("https://stara-gmina.pl/a", "https://stara-gmina.pl/b"),
     "wszystkie adresy (2) prowadzą do innej witryny, np. https://stara-gmina.pl/a"),
])
def test_map_that_gives_nothing_is_reported(plik, ostrzezenie):
    wynik = read_sitemaps(SITE, _fetch({"https://www.gmina.pl/sitemap.xml": plik}))
    assert any(ostrzezenie in w for w in wynik.warnings), wynik.warnings


def test_partial_problems_still_use_good_entries():
    plik = _urlset("https://www.gmina.pl/a", "nie-adres").replace(b"</urlset>", b"<url><x/></url></urlset>")
    wynik = read_sitemaps(SITE, _fetch({"https://www.gmina.pl/sitemap.xml": plik}))
    assert wynik.urls == ["https://www.gmina.pl/a"]
    assert wynik.skipped["nieprawidlowy_adres"] == 1
    assert len(wynik.warnings) == 2          # wpis bez <loc> + nieprawidłowy adres


def test_unexpected_error_in_one_file_does_not_stop_others():
    files = {
        "https://www.gmina.pl/sitemap.xml": _index("https://www.gmina.pl/zla.xml", "https://www.gmina.pl/dobra.xml"),
        "https://www.gmina.pl/zla.xml": RuntimeError("coś zupełnie nieprzewidzianego"),
        "https://www.gmina.pl/dobra.xml": _urlset("https://www.gmina.pl/a"),
    }
    limiter = FakeLimiter()
    wynik = read_sitemaps(SITE, _fetch(files), limiter=limiter)
    assert [f["status"] for f in wynik.files] == [PLIK_OK, PLIK_BLAD, PLIK_OK]
    assert "RuntimeError: coś zupełnie nieprzewidzianego" in wynik.files[1]["error"]
    assert any("nieoczekiwany błąd" in w for w in wynik.warnings)
    assert wynik.urls == ["https://www.gmina.pl/a"]
    assert ("visited", "https://www.gmina.pl/zla.xml") in limiter.calls      # pauza liczona także po błędzie


def test_sitemap_file_blocked_in_robots_is_not_fetched():
    robots = FakeRobots("User-agent: *\nDisallow: /sitemap.xml\n")
    fetch = _fetch({"https://www.gmina.pl/sitemap.xml": _urlset("https://www.gmina.pl/a")})
    wynik = read_sitemaps(SITE, fetch, robots=robots)
    assert wynik.files[0]["status"] == PLIK_ROBOTS
    assert fetch.asked == []


def test_nested_index_loop_is_fetched_once():
    files = {"https://www.gmina.pl/sitemap.xml": _index("https://www.gmina.pl/sitemap.xml",
                                                        "https://www.gmina.pl/a.xml"),
             "https://www.gmina.pl/a.xml": _index("https://www.gmina.pl/sitemap.xml")}
    fetch = _fetch(files)
    read_sitemaps(SITE, fetch)
    assert fetch.asked == ["https://www.gmina.pl/sitemap.xml", "https://www.gmina.pl/a.xml"]


# --- crawler z mapą witryny i szybkie odkrywanie (lokalna witryna, przeglądarka) --------------

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


def _html(title, links=(), img=False):
    a = "".join(f'<a href="{h}">{h}</a> ' for h in links)
    obraz = '<img src="/obraz.png" alt="">' if img else ""
    return (f"<!doctype html><html lang='pl'><head><meta charset='utf-8'><title>{title}</title></head>"
            f"<body><h1>{title}</h1>{obraz}{a}</body></html>")


class _Handler(http.server.BaseHTTPRequestHandler):
    requests: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        type(self).requests.append(path)
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        pages = {
            "/": _html("Start", ["/a.html"], img=True),
            "/a.html": _html("A", ["/"]),
            "/ukryta.html": _html("Ukryta", ["/glebiej.html"]),   # tylko w mapie, bez linku w menu
            "/glebiej.html": _html("Głębiej"),
        }
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nDisallow: /prywatne/\n", "text/plain")
        elif path == "/sitemap.xml":
            self._send(200, _urlset(f"{base}/", f"{base}/a.html", f"{base}/ukryta.html", f"{base}/pliki/plan.pdf",
                                    f"{base}/prywatne/x.html", "https://example.com/"), "application/xml")
        elif path == "/obraz.png":
            self._send(200, PNG, "image/png")
        elif path in pages:
            self._send(200, pages[path].encode(), "text/html")
        else:
            self._send(404, _html("Nie znaleziono").encode(), "text/html")

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _renderer(discovery: bool):
    pytest.importorskip("playwright")
    from audytor.crawler.render import Renderer, RenderOptions, discovery_options

    fast = dict(settle_ms=50, network_idle_ms=500, cookie_wait_ms=0, scroll=False, save_mhtml=False,
                timeout_ms=10_000, dismiss_cookies=False)
    options = discovery_options(**fast) if discovery else RenderOptions(**fast)
    try:
        r = Renderer(options)
        r.start()
    except Exception as exc:  # brak Chromium -> pomiń
        pytest.skip(f"Chromium niedostępny: {exc}")
    return r


@pytest.fixture(scope="module")
def renderer():
    r = _renderer(discovery=True)
    yield r
    r.close()


def _crawl(renderer, site, **kwargs):
    from audytor.crawler.crawl import CrawlOptions, SiteCrawler

    kwargs.setdefault("delay_s", 0)
    kwargs.setdefault("save_snapshots", False)
    return SiteCrawler(renderer, CrawlOptions(**kwargs)).crawl(site + "/")


@pytest.mark.browser
def test_crawl_with_sitemap_finds_unlinked_pages(site, renderer):
    from audytor.crawler.sitemap import SITEMAP_SOURCE

    wynik = _crawl(renderer, site, max_depth=2, use_sitemap=True)
    strony = {p.url.removeprefix(site): p for p in wynik.pages}
    assert list(strony) == ["/", "/a.html", "/ukryta.html", "/glebiej.html"]   # linki ze startowej przed mapą
    assert strony["/ukryta.html"].found_on == SITEMAP_SOURCE
    assert strony["/ukryta.html"].depth == 1
    assert strony["/glebiej.html"].depth == 2                                  # z ukrytej dalej po linkach
    assert wynik.documents == [f"{site}/pliki/plan.pdf"]
    assert wynik.summary()["z_sitemap"] == 1
    assert wynik.sitemap["files"][0]["status"] == "ok"
    assert wynik.sitemap["dodane_do_kolejki"] == 1                             # / i /a.html były już znane
    assert wynik.sitemap["pominiete"] == {"inna_witryna": 1, "robots": 1, "ponad_limit": 0, "nieprawidlowy_adres": 0}
    assert wynik.to_dict()["schema_version"] == "1.1"


@pytest.mark.browser
def test_sitemap_crash_does_not_stop_crawl(site, renderer, monkeypatch):
    from audytor.crawler import crawl

    def awaria(*args, **kwargs):
        raise MemoryError("symulowana awaria odczytu mapy")

    monkeypatch.setattr(crawl, "read_sitemaps", awaria)
    wynik = _crawl(renderer, site, max_depth=1, use_sitemap=True)
    assert [p.url.removeprefix(site) for p in wynik.pages] == ["/", "/a.html"]   # crawl po linkach doszedł do końca
    assert wynik.stop_reason == "kolejka_pusta"
    assert "MemoryError: symulowana awaria" in wynik.sitemap["warnings"][0]
    assert wynik.sitemap["dodane_do_kolejki"] == 0


@pytest.mark.browser
def test_sitemap_is_off_by_default_and_skipped_at_depth_zero(site, renderer):
    _Handler.requests.clear()
    wynik = _crawl(renderer, site, max_depth=2)
    assert wynik.sitemap is None
    assert "/ukryta.html" not in {p.url.removeprefix(site) for p in wynik.pages}
    assert "/sitemap.xml" not in _Handler.requests

    _Handler.requests.clear()
    wynik = _crawl(renderer, site, max_depth=0, use_sitemap=True)
    assert [p.url for p in wynik.pages] == [site + "/"]
    assert "/sitemap.xml" not in _Handler.requests


@pytest.mark.browser
def test_discovery_options_skip_images_but_keep_links(site, renderer):
    _Handler.requests.clear()
    with renderer.open(site + "/") as opened:
        links = renderer.page_links(opened)
    assert links.internal == [f"{site}/a.html"]
    assert "/obraz.png" not in _Handler.requests          # szybkie odkrywanie: obrazków nie pobieramy

    # zwykły renderer (migawki, audyt) – pobiera obrazki; ta sama przeglądarka, inne ustawienia
    szybkie = renderer.options
    renderer.options = dataclasses.replace(szybkie, block_resources=())
    try:
        _Handler.requests.clear()
        with renderer.open(site + "/"):
            pass
        assert "/obraz.png" in _Handler.requests
    finally:
        renderer.options = szybkie


@pytest.mark.browser
def test_cli_fast_crawl_with_sitemap(site, tmp_path):
    pytest.importorskip("playwright")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONIOENCODING": "utf-8"}
    proces = subprocess.run(
        [sys.executable, "-m", "audytor.crawler", site + "/", "--crawl", "--fast", "--sitemap", "--delay", "0",
         "--out", str(tmp_path), "--name", "witryna"],
        capture_output=True, text=True, env=env, timeout=120, encoding="utf-8",
    )
    if "Chromium" in proces.stderr and proces.returncode != 0:
        pytest.skip(proces.stderr)
    assert proces.returncode == 0, proces.stderr
    assert "mapa witryny:" in proces.stdout
    dane = json.loads((tmp_path / "witryna" / "crawl.json").read_text(encoding="utf-8"))
    assert dane["summary"]["z_sitemap"] == 1
    assert dane["options"]["use_sitemap"] is True and dane["options"]["save_snapshots"] is False
    assert [p.name for p in (tmp_path / "witryna").iterdir()] == ["crawl.json"]   # bez migawek


def test_cli_sitemap_and_fast_require_crawl():
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONIOENCODING": "utf-8"}
    for flag in ("--sitemap", "--fast"):
        proces = subprocess.run([sys.executable, "-m", "audytor.crawler", "https://p.pl/", flag],
                                capture_output=True, text=True, env=env, timeout=60, encoding="utf-8")
        assert proces.returncode == 2
        assert f"{flag} działa tylko z --crawl" in proces.stderr
