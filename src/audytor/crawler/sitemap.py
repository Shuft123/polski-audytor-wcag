"""Odczyt sitemap.xml jako dodatkowego źródła adresów (F1, sprint 3).

Linki w menu nie zawsze prowadzą do wszystkich podstron (np. aktualności sprzed lat, strony bez linku
w nawigacji). Mapa witryny wypełnia tę lukę. Gdzie jej szukamy:
  1. w robots.txt – wiersze `Sitemap: …` (jeśli są, tylko one),
  2. inaczej pod domyślnym adresem `/sitemap.xml`.

Obsługiwane formaty (protokół sitemaps.org): `<urlset>`, indeks `<sitemapindex>` (mapy zagnieżdżone),
pliki skompresowane gzipem (`.xml.gz`) i mapa tekstowa (jeden adres w wierszu).

Zasady:
- tylko adresy tej samej witryny (jak `links.is_internal`) i dozwolone w robots.txt – resztę liczymy w `pominiete`,
- linki do PDF/DOC… trafiają do `documents`, obrazy i inne pliki są pomijane (jak linki na stronie),
- limit tempa: każdy plik mapy to zapytanie do witryny – idzie przez ten sam `RateLimiter` co strony,
- limity: `max_urls` adresów, `max_files` plików mapy, `max_bytes` na plik (po rozpakowaniu).

Błąd mapy nigdy nie przerywa crawlowania – trafia do `files[*].error` i `warnings`. Dotyczy to też błędów
nieprzewidzianych (wyjątek dowolnego typu przy jednym pliku = status `blad` i ostrzeżenie, reszta map dalej).
Ostrzeżenie dostaje też plik, który formalnie jest mapą, ale nic z niego nie wynika: pusty, z wpisami bez `<loc>`,
z nieprawidłowymi adresami albo z adresami wyłącznie innej witryny – żeby audytor wiedział, że mapa nie zadziałała.
"""

from __future__ import annotations

import gzip
import io
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from .links import (
    DOCUMENT_EXTENSIONS,
    SKIPPED_EXTENSIONS,
    _extension,
    is_internal,
    normalize_url,
    site_host,
    strip_tracking,
)

SITEMAP_SOURCE = "sitemap.xml"          # wartość `found_on` stron znalezionych tylko w mapie witryny
DEFAULT_MAX_URLS = 500
DEFAULT_MAX_FILES = 10
DEFAULT_MAX_BYTES = 10 * 1024 * 1024    # protokół sitemaps.org: najwyżej 50 MB, 50 000 adresów na plik

# Stan pliku mapy w wyniku
PLIK_OK = "ok"
PLIK_BRAK = "brak"                      # 404 / 410 – witryna nie ma mapy pod tym adresem (to nie błąd)
PLIK_BLAD = "blad"                      # błąd sieci, serwera albo nieprawidłowy format
PLIK_ROBOTS = "zablokowany"             # plik mapy zablokowany w robots.txt
PLIK_LIMIT = "pominiety"                # ponad limit plików


class SitemapFetchError(Exception):
    """Pliku nie udało się pobrać. `missing` = serwer odpowiedział, że go nie ma (404/410)."""

    def __init__(self, message: str, missing: bool = False):
        super().__init__(message)
        self.missing = missing


Fetch = Callable[[str], bytes]


@dataclass
class SitemapResult:
    urls: list[str] = field(default_factory=list)          # podstrony z mapy, bez duplikatów, w kolejności
    documents: list[str] = field(default_factory=list)     # PDF/DOC… z mapy
    files: list[dict] = field(default_factory=list)        # {url, status, urls, error}
    skipped: dict[str, int] = field(
        default_factory=lambda: {"inna_witryna": 0, "robots": 0, "ponad_limit": 0, "nieprawidlowy_adres": 0})
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "files": self.files,
            "urls": len(self.urls),
            "documents": len(self.documents),
            "pominiete": dict(self.skipped),
            "warnings": list(self.warnings),
        }


def _key(url: str) -> str:
    # jak crawl.crawl_key: http/https i www. bez znaczenia (mapy często mieszają oba warianty)
    parts = urlsplit(url)
    port = f":{parts.port}" if parts.port else ""
    return site_host(url) + port + (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def default_sitemap_url(site_url: str) -> str:
    parts = urlsplit(site_url)
    return urlunsplit((parts.scheme, parts.netloc, "/sitemap.xml", "", ""))


def http_fetch(user_agent: str, timeout: float = 10.0, max_bytes: int = DEFAULT_MAX_BYTES) -> Fetch:
    """Pobieranie pliku mapy przez HTTP (urllib) z tym samym User-Agentem co przeglądarka crawlera."""

    def fetch(url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": user_agent})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(max_bytes + 1)
        except urllib.error.HTTPError as exc:
            raise SitemapFetchError(f"HTTP {exc.code}", missing=exc.code in (404, 410)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SitemapFetchError(str(getattr(exc, "reason", exc))) from exc
        if len(data) > max_bytes:
            raise SitemapFetchError(f"plik większy niż {max_bytes // (1024 * 1024)} MB")
        return data

    return fetch


def _unpack(data: bytes, max_bytes: int) -> bytes:
    if data[:2] != b"\x1f\x8b":
        return data
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as packed:
            out = packed.read(max_bytes + 1)
    except (OSError, EOFError) as exc:
        raise SitemapFetchError(f"uszkodzony plik gzip: {exc}") from exc
    if len(out) > max_bytes:
        raise SitemapFetchError(f"plik po rozpakowaniu większy niż {max_bytes // (1024 * 1024)} MB")
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_sitemap(data: bytes) -> tuple[str, list[str]]:
    """Rozpoznaje plik mapy: ("urlset" | "sitemapindex" | "text", lista adresów `<loc>`).

    Bez sieci – używane też w testach. Nieprawidłowy plik -> SitemapFetchError.
    """
    kind, locs, _ = parse_sitemap_details(data)
    return kind, locs


def parse_sitemap_details(data: bytes) -> tuple[str, list[str], int]:
    """Jak `parse_sitemap`, plus liczba wpisów (`<url>` / `<sitemap>`) bez adresu `<loc>`."""
    stripped = data.lstrip()
    head = stripped[:200].lower()
    if head.startswith((b"<!doctype html", b"<html")) or b"<html" in head:
        # Częste: CMS zwraca stronę główną (200) dla nieistniejącego /sitemap.xml – to brak mapy, nie błąd.
        raise SitemapFetchError("zamiast mapy serwer zwrócił stronę HTML", missing=True)
    if stripped.startswith(b"<"):
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            raise SitemapFetchError(f"nieprawidłowy XML: {exc}") from exc
        kind = _local(root.tag)
        if kind not in ("urlset", "sitemapindex"):
            # Niektóre CMS-y owijają poprawną mapę w dodatkowy element (np. wasilkow.pl: <xml><urlset>…).
            inner = next((el for el in root.iter() if _local(el.tag) in ("urlset", "sitemapindex")), None)
            if inner is None:
                raise SitemapFetchError(f"nieznany format mapy: <{kind}>")
            root, kind = inner, _local(inner.tag)
        child = "url" if kind == "urlset" else "sitemap"
        locs, bez_loc = [], 0
        for item in root:
            if _local(item.tag) != child:
                continue
            loc = next((el.text.strip() for el in item
                        if _local(el.tag) == "loc" and el.text and el.text.strip()), None)
            if loc is None:
                bez_loc += 1
            else:
                locs.append(loc)
        return kind, locs, bez_loc
    # Mapa tekstowa (sitemaps.org): jeden pełny adres w wierszu.
    text = data.decode("utf-8", errors="replace")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines and all(ln.lower().startswith(("http://", "https://")) for ln in lines):
        return "text", lines, 0
    raise SitemapFetchError("to nie jest mapa witryny (ani XML, ani lista adresów)")


def read_sitemaps(
    site_url: str,
    fetch: Fetch,
    *,
    robots=None,                      # RobotsCache (albo coś z policy_for/can_fetch); None = bez robots.txt
    limiter=None,                     # RateLimiter; None = bez pauz (testy)
    max_urls: int = DEFAULT_MAX_URLS,
    max_files: int = DEFAULT_MAX_FILES,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> SitemapResult:
    """Czyta mapy witryny `site_url` i zwraca jej podstrony oraz dokumenty (zasady: opis modułu)."""
    result = SitemapResult()
    declared: list[str] = []
    if robots is not None:
        policy = robots.policy_for(site_url)
        parser = getattr(policy, "parser", None)
        declared = list(parser.site_maps() or []) if parser is not None else []
    from_robots = bool(declared)
    queue: deque[str] = deque(dict.fromkeys(declared or [default_sitemap_url(site_url)]))
    seen_files = set(queue)
    seen_urls: set[str] = set()
    fetched = 0

    while queue:
        url = queue.popleft()
        entry = {"url": url, "status": PLIK_OK, "urls": 0, "error": None}
        result.files.append(entry)
        if fetched >= max_files:
            entry["status"] = PLIK_LIMIT
            continue
        if robots is not None and not robots.can_fetch(url):
            entry["status"] = PLIK_ROBOTS
            continue

        fetched += 1
        try:
            _read_file(url, entry, result, fetch, site_url, robots, limiter, max_urls, max_bytes, from_robots,
                       queue, seen_files, seen_urls)
        except Exception as exc:  # noqa: BLE001 – nieprzewidziany błąd jednego pliku nie przerywa odczytu map
            entry["status"] = PLIK_BLAD
            entry["error"] = f"nieoczekiwany błąd: {type(exc).__name__}: {exc}"
            result.warnings.append(f"Mapa witryny {url}: {entry['error']}")

    if result.skipped["ponad_limit"]:
        result.warnings.append(
            f"Mapa witryny ma więcej adresów niż limit {max_urls} – pominięto {result.skipped['ponad_limit']}")
    return result


def _read_file(url, entry, result: SitemapResult, fetch: Fetch, site_url, robots, limiter, max_urls, max_bytes,
               from_robots, queue: deque, seen_files: set, seen_urls: set) -> None:
    """Pobiera i przetwarza jeden plik mapy; wynik dopisuje do `entry` i `result`."""

    def warn(text: str) -> None:
        result.warnings.append(f"Mapa witryny {url}: {text}")

    if limiter is not None:
        limiter.wait(url)
    try:
        kind, locs, bez_loc = parse_sitemap_details(_unpack(fetch(url), max_bytes))
    except SitemapFetchError as exc:
        entry["status"] = PLIK_BRAK if exc.missing else PLIK_BLAD
        entry["error"] = str(exc)
        # brak domyślnej /sitemap.xml to normalna sytuacja; brak mapy podanej w robots.txt – już nie
        if not exc.missing or from_robots:
            warn(str(exc))
        return
    finally:
        if limiter is not None:
            limiter.visited(url)

    element = "<url>" if kind == "urlset" else "<sitemap>"
    if bez_loc:
        warn(f"{bez_loc} wpisów {element} bez adresu <loc> – nietypowy format, te wpisy pominięto")
    if not locs:
        if not bez_loc:
            warn("plik nie zawiera żadnych adresów")
        return

    if kind == "sitemapindex":
        for loc in locs:
            nested = normalize_url(loc)
            if nested is None:
                result.skipped["nieprawidlowy_adres"] += 1
            elif nested not in seen_files:
                seen_files.add(nested)
                queue.append(nested)
        entry["urls"] = len(locs)
        return

    obce, zle = [], 0
    for loc in locs:
        page = normalize_url(loc)
        if page is None:
            zle += 1
            continue
        page = strip_tracking(page)
        if not is_internal(page, site_url):
            obce.append(page)
            continue
        if _key(page) in seen_urls:
            continue
        ext = _extension(page)
        if ext in SKIPPED_EXTENSIONS:
            continue
        if robots is not None and not robots.can_fetch(page):
            result.skipped["robots"] += 1
            continue
        seen_urls.add(_key(page))
        entry["urls"] += 1
        if ext in DOCUMENT_EXTENSIONS:
            result.documents.append(page)
        elif len(result.urls) < max_urls:
            result.urls.append(page)
        else:
            result.skipped["ponad_limit"] += 1

    result.skipped["inna_witryna"] += len(obce)
    result.skipped["nieprawidlowy_adres"] += zle
    if zle:
        warn(f"{zle} nieprawidłowych adresów (nie http/https) – pominięto")
    if obce and len(obce) + zle == len(locs):
        # np. mapa po zmianie domeny urzędu wciąż wskazuje starą domenę – crawler nie dostanie z niej nic
        warn(f"wszystkie adresy ({len(obce)}) prowadzą do innej witryny, np. {obce[0]} – mapa nie dotyczy "
             f"crawlowanej witryny {site_url}")
