"""Uruchamianie crawlera z wiersza poleceń.

Przykłady:
    python -m audytor.crawler https://pb.edu.pl
    python -m audytor.crawler https://pb.edu.pl https://www.gov.pl --out tests/data/snapshots
    python -m audytor.crawler --urls-file strony.txt --delay 2
    python -m audytor.crawler https://www.wasilkow.pl/ --crawl --depth 2 --max-pages 20   # cała witryna
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from .links import normalize_url
from .render import Renderer, RenderError, RenderOptions, RobotsDisallowedError, discovery_options
from .snapshot import save_snapshot, slug_for_url

DEFAULT_OUT = Path("tests") / "data" / "snapshots"
DEFAULT_CRAWL_OUT = Path("wyniki") / "crawl"      # folder w .gitignore – crawl nie trafia przypadkiem do repo


def _viewport(value: str) -> tuple[int, int]:
    try:
        width, height = (int(v) for v in value.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("format: SZEROKOŚĆxWYSOKOŚĆ, np. 1366x768") from None
    if width < 200 or height < 200:
        raise argparse.ArgumentTypeError("minimalny rozmiar okna to 200x200")
    return width, height


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m audytor.crawler",
        description="Renderuje strony (Playwright), zapisuje DOM, zrzut ekranu, MHTML "
        "i linki wewnętrzne z kontrolą robots.txt. Z --crawl przechodzi całą witrynę od podanej strony.",
    )
    parser.add_argument("urls", nargs="*", metavar="URL", help="adresy stron do zapisania")
    parser.add_argument("--urls-file", type=Path, help="plik z adresami, jeden w linii (# = komentarz)")
    parser.add_argument("--out", type=Path, default=None,
                        help=f"folder wyjściowy (domyślnie {DEFAULT_OUT}, z --crawl: {DEFAULT_CRAWL_OUT})")
    parser.add_argument("--name", help="nazwa folderu migawki / crawlowania (tylko przy jednym adresie)")
    parser.add_argument("--delay", type=float, default=1.0, help="pauza między stronami w sekundach (domyślnie 1)")
    parser.add_argument("--timeout", type=float, default=30.0, help="limit wczytania strony w sekundach (domyślnie 30)")
    parser.add_argument("--viewport", type=_viewport, default=(1366, 768), help="rozmiar okna, np. 1366x768")
    parser.add_argument("--max-height", type=int, default=15000,
                        help="maks. wysokość zrzutu w px; dłuższe strony są przycinane (domyślnie 15000)")
    parser.add_argument("--jpeg", action="store_true", help="zrzut jako JPEG (mniejszy plik) zamiast PNG")
    parser.add_argument("--no-mhtml", action="store_true", help="nie zapisuj kopii MHTML")
    parser.add_argument("--no-scroll", action="store_true", help="nie przewijaj strony przed zrzutem")
    parser.add_argument("--ignore-robots", action="store_true",
                        help="NIE sprawdzaj robots.txt (tylko do testów własnych stron)")
    parser.add_argument("--keep-cookie-banner", action="store_true",
                        help="nie zamykaj banera cookies (domyślnie zamykany przyciskiem odrzucenia)")
    parser.add_argument("--headed", action="store_true", help="pokaż okno przeglądarki")
    parser.add_argument("--channel", choices=["msedge", "chrome"],
                        help="użyj przeglądarki zainstalowanej w systemie zamiast Chromium z Playwrighta")

    crawl = parser.add_argument_group("crawling wielu podstron (F1)")
    crawl.add_argument("--crawl", action="store_true",
                       help="przejdź witrynę od podanej strony po linkach wewnętrznych")
    crawl.add_argument("--depth", type=int, default=2,
                       help="głębokość: 0 = tylko strona startowa, 1 = + jej linki… (domyślnie 2, maks. 10)")
    crawl.add_argument("--max-pages", type=int, default=20,
                       help="ile stron najwyżej odwiedzić, łącznie ze startową (domyślnie 20, maks. 500)")
    crawl.add_argument("--max-time", type=float, default=None,
                       help="limit czasu crawlowania w sekundach (domyślnie bez limitu)")
    crawl.add_argument("--no-snapshots", action="store_true",
                       help="tylko lista podstron (crawl.json), bez migawek – szybciej")
    crawl.add_argument("--sitemap", action="store_true",
                       help="dołóż adresy z mapy witryny (sitemap.xml z robots.txt albo /sitemap.xml)")
    crawl.add_argument("--fast", action="store_true",
                       help="szybkie odkrywanie: bez migawek, obrazków, czcionek i przewijania (jak tryb „witryna”)")
    return parser


def _read_urls(args: argparse.Namespace, parser: argparse.ArgumentParser) -> list[str]:
    urls = list(args.urls)
    if args.urls_file:
        try:
            lines = args.urls_file.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            parser.error(f"nie można odczytać {args.urls_file}: {exc}")
        urls += [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    if not urls:
        parser.error("podaj co najmniej jeden adres URL lub --urls-file")
    bad = [u for u in urls if normalize_url(u) is None]
    if bad:
        parser.error("nieprawidłowe adresy (wymagany http:// lub https://): " + ", ".join(bad))
    if args.name and len(urls) > 1:
        parser.error("--name można użyć tylko z jednym adresem")
    if args.crawl:
        if not 0 <= args.depth <= 10:
            parser.error("--depth musi być w zakresie 0–10")
        if not 1 <= args.max_pages <= 500:
            parser.error("--max-pages musi być w zakresie 1–500")
    else:
        for flag in ("no_snapshots", "sitemap", "fast"):
            if getattr(args, flag):
                parser.error(f"--{flag.replace('_', '-')} działa tylko z --crawl")
    return urls


def _banner_summary(info: dict) -> str:
    if not info.get("checked"):
        return "nie sprawdzano"
    if not info.get("detected"):
        return "brak"
    if info.get("dismissed"):
        return f"zamknięty („{info.get('button_text')}”)"
    return "NIE zamknięty (patrz uwagi)"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    urls = _read_urls(args, parser)

    make_options = discovery_options if args.fast else RenderOptions
    extra = {} if args.fast else {
        "scroll": not args.no_scroll,
        "save_mhtml": not args.no_mhtml,
        "dismiss_cookies": not args.keep_cookie_banner,
    }
    options = make_options(
        viewport_width=args.viewport[0],
        viewport_height=args.viewport[1],
        timeout_ms=int(args.timeout * 1000),
        max_screenshot_height=args.max_height,
        screenshot_type="jpeg" if args.jpeg else "png",
        respect_robots=not args.ignore_robots,
        channel=args.channel,
        **extra,
    )

    failures = 0
    last_visit: dict[str, float] = {}
    try:
        renderer = Renderer(options, headless=not args.headed)
        renderer.start()
    except Exception as exc:
        print(f"Nie udało się uruchomić przeglądarki: {str(exc).splitlines()[0]}", file=sys.stderr)
        print("Spróbuj: python -m playwright install chromium"
              + ("" if args.channel else "  albo dodaj --channel msedge"), file=sys.stderr)
        return 3
    if args.crawl:
        with renderer:
            return _crawl(renderer, urls, args)

    out = args.out or DEFAULT_OUT
    with renderer:
        for index, url in enumerate(urls, start=1):
            prefix = f"[{index}/{len(urls)}] {url}"

            # Ograniczenie tempa per host: --delay albo Crawl-delay z robots.txt (większe).
            host = urlsplit(normalize_url(url) or url).hostname or ""
            wait = args.delay
            crawl_delay = renderer.robots.policy_for(normalize_url(url)).crawl_delay() if renderer.robots else None
            if crawl_delay:
                wait = max(wait, crawl_delay)
            if host in last_visit:
                remaining = wait - (time.monotonic() - last_visit[host])
                if remaining > 0:
                    time.sleep(remaining)

            try:
                snapshot = renderer.render(url)
            except RobotsDisallowedError as exc:
                print(f"{prefix}\n    POMINIĘTO: {exc}", file=sys.stderr)
                failures += 1
                continue
            except RenderError as exc:
                print(f"{prefix}\n    BŁĄD: {exc}", file=sys.stderr)
                failures += 1
                continue
            except Exception as exc:  # jedna zepsuta strona nie przerywa całego przebiegu
                print(f"{prefix}\n    NIEOCZEKIWANY BŁĄD: {type(exc).__name__}: {exc}", file=sys.stderr)
                failures += 1
                continue
            finally:
                last_visit[host] = time.monotonic()

            folder = save_snapshot(snapshot, out, name=args.name)
            print(
                f"{prefix}\n"
                f"    OK  HTTP {snapshot.http_status}  {snapshot.render_ms} ms  \"{snapshot.title[:60]}\"\n"
                f"    linki wewnętrzne: {len(snapshot.links_internal)}, "
                f"zablokowane robots.txt: {len(snapshot.links_blocked_by_robots)}, "
                f"dokumenty: {len(snapshot.documents)}\n"
                f"    baner cookies: {_banner_summary(snapshot.cookie_banner)}\n"
                f"    zapisano: {folder}"
            )
            for warning in snapshot.warnings:
                print(f"    uwaga: {warning}")

    ok = len(urls) - failures
    print(f"\nGotowe: {ok} z {len(urls)} stron zapisanych.")
    return 0 if failures == 0 else 1


_STATUS = {"ok": "OK", "blad": "BŁĄD", "pominieta": "POMINIĘTO"}
_STOP = {
    "kolejka_pusta": "odwiedzono wszystkie znalezione podstrony w limicie głębokości",
    "limit_stron": "osiągnięto limit stron (--max-pages)",
    "limit_czasu": "osiągnięto limit czasu (--max-time)",
    "strona_startowa_niedostepna": "strona startowa niedostępna",
    "dosc_adresow": "znaleziono dość adresów",
}


def _crawl(renderer: Renderer, urls: list[str], args: argparse.Namespace) -> int:
    from .crawl import CrawlOptions, SiteCrawler

    options = CrawlOptions(
        max_depth=args.depth,
        max_pages=args.max_pages,
        delay_s=args.delay,
        time_budget_s=args.max_time,
        save_snapshots=not (args.no_snapshots or args.fast),
        use_sitemap=args.sitemap,
    )
    crawler = SiteCrawler(renderer, options)
    out_root = args.out or DEFAULT_CRAWL_OUT
    failures = 0
    for url in urls:
        start = normalize_url(url) or url
        parts = urlsplit(start)
        folder = out_root / (args.name or slug_for_url(f"{parts.scheme}://{parts.netloc}/"))
        print(f"Crawling: {start}  (głębokość {args.depth}, maks. {args.max_pages} stron) -> {folder}")
        counter = {"n": 0}

        def progress(page) -> None:
            counter["n"] += 1
            line = f"  [{counter['n']:>3}] g{page.depth} {_STATUS.get(page.status, page.status):9} "
            if page.status == "ok":
                line += f"HTTP {page.http_status}  {page.final_url}"
                if page.new_links:
                    line += f"  (+{page.new_links} nowych)"
            else:
                line += f"{page.url}\n              {page.reason}"
            print(line, flush=True)

        result = crawler.crawl(start, out_dir=folder, on_result=progress)
        s = result.summary()
        print(f"Koniec: {_STOP.get(result.stop_reason, result.stop_reason)}.")
        print(f"  odwiedzone: {s['ok']}, błędy: {s['blad']}, pominięte: {s['pominieta']}, "
              f"nieodwiedzone (ponad limit): {s['nie_odwiedzone']}")
        print(f"  zablokowane w robots.txt: {s['zablokowane_robots']}, dokumenty (PDF/DOC…): {s['dokumenty']}")
        if result.sitemap is not None:
            sm = result.sitemap
            files = ", ".join(f"{f['url']} ({f['status']})" for f in sm["files"]) or "brak"
            print(f"  mapa witryny: {files}")
            print(f"    adresów w mapie: {sm['urls']}, nowych w kolejce: {sm['dodane_do_kolejki']}, "
                  f"odwiedzonych z mapy: {s['z_sitemap']}")
            for warning in sm["warnings"]:
                print(f"    uwaga: {warning}")
        print(f"  zapisano: {folder / 'crawl.json'}\n")
        if result.stop_reason == "strona_startowa_niedostepna":
            failures += 1
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
