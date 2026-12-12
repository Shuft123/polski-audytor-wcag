"""Odkrywanie podstron dla trybu „witryna” (F1, F2, sprint 3) – worker/odkrywanie.py, lokalna witryna."""

import http.server
import json
import threading
from datetime import datetime, timezone

import pytest

from audytor.db import Skan, StatusPodstrony, StatusSkanu, otworz_baze
from audytor.ustawienia import Ustawienia


def _html(title, links=()):
    a = "".join(f'<a href="{h}">{h}</a> ' for h in links)
    return f"<!doctype html><html lang='pl'><head><meta charset='utf-8'><title>{title}</title></head><body>{a}</body></html>"


PAGES = {
    "/": _html("Start", ["/a.html", "/b.html", "/c.html", "/d.html", "/prywatne/x.html", "/pliki/plan.pdf",
                         "https://example.com/"]),
    "/a.html": _html("A", ["/a1.html", "/"]),
    "/b.html": _html("B"),
    "/c.html": _html("C"),
    "/d.html": _html("D"),
    "/a1.html": _html("A1"),
    "/ukryta.html": _html("Ukryta – tylko w mapie witryny"),
    "/prywatne/start.html": _html("Prywatna"),
}


class _Handler(http.server.BaseHTTPRequestHandler):
    requests: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        type(self).requests.append(path)
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        if path == "/robots.txt":
            self._send(200, "User-agent: *\nDisallow: /prywatne/\n", "text/plain")
        elif path == "/sitemap.xml":
            locs = "".join(f"<url><loc>{base}{p}</loc></url>" for p in ("/", "/ukryta.html", "/pliki/regulamin.pdf"))
            self._send(200, f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>',
                       "application/xml")
        elif path in PAGES:
            self._send(200, PAGES[path], "text/html")
        else:
            self._send(404, _html("Nie znaleziono"), "text/html")

    def _send(self, code, text, ctype):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def ustawienia(tmp_path):
    return Ustawienia(db_url=f"sqlite:///{tmp_path / 'audytor.db'}", wyniki_dir=tmp_path / "wyniki", opoznienie_s=0)


@pytest.fixture
def sesje(ustawienia):
    return otworz_baze(ustawienia.db_url)


def _renderer(_ustawienia):
    pytest.importorskip("playwright")
    from audytor.crawler.render import Renderer, discovery_options

    return Renderer(discovery_options(settle_ms=50, network_idle_ms=300, timeout_ms=10_000))


def _skan(sesje, url, **parametry) -> int:
    with sesje() as s:
        skan = Skan(url_startowy=url, utworzono=datetime.now(timezone.utc),
                    parametry={"tryb": "witryna", **parametry})
        s.add(skan)
        s.commit()
        return skan.id


def _odkryj(sesje, skan_id, ustawienia, **kwargs):
    from audytor.worker.odkrywanie import odkryj_podstrony

    kwargs.setdefault("renderer", _renderer)
    try:
        return odkryj_podstrony(sesje, skan_id, ustawienia, **kwargs)
    except Exception as exc:
        if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
            pytest.skip(f"Chromium niedostępny: {exc}")
        raise


def _podstrony(sesje, skan_id):
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        return skan, [(p.url, p.status, p.glebokosc, p.znaleziono_na) for p in skan.podstrony]


@pytest.mark.browser
def test_stops_loading_pages_when_it_has_enough_urls(site, sesje, ustawienia):
    skan_id = _skan(sesje, site + "/", max_podstron=4)
    _Handler.requests.clear()
    assert _odkryj(sesje, skan_id, ustawienia) == 4

    skan, podstrony = _podstrony(sesje, skan_id)
    assert [u.removeprefix(site) for u, *_ in podstrony] == ["/", "/a.html", "/b.html", "/c.html"]
    assert {st for _, st, *_ in podstrony} == {StatusPodstrony.OCZEKUJE}
    assert podstrony[1][2:] == (1, site + "/")                        # głębokość i strona z linkiem
    # strona startowa wystarczyła – żadnej innej strony nie wczytujemy dwa razy (odkrywanie + skan)
    assert [p for p in _Handler.requests if p.endswith(".html")] == []
    assert _Handler.requests.count("/") == 1
    assert skan.status == StatusSkanu.OCZEKUJE                         # statusem skanu zajmuje się kolejka
    assert skan.odkrywanie["stop_reason"] == "dosc_adresow"
    assert skan.odkrywanie["site_url"] == site + "/"
    assert skan.odkrywanie["wybrane"] == 4 and skan.odkrywanie["tryb"] == "witryna"
    assert skan.dokumenty == [site + "/pliki/plan.pdf", site + "/pliki/regulamin.pdf"]   # z linków i z mapy
    assert skan.ostatnie_zapytanie is not None
    crawl = json.loads((ustawienia.wyniki_dir / f"skan-{skan_id}" / "crawl.json").read_text(encoding="utf-8"))
    assert crawl["stop_reason"] == "dosc_adresow" and crawl["sitemap"]["urls"] == 2


@pytest.mark.browser
def test_whole_small_site_with_sitemap_and_depth(site, sesje, ustawienia):
    skan_id = _skan(sesje, site + "/", max_podstron=20, glebokosc=2)
    assert _odkryj(sesje, skan_id, ustawienia) == 7

    skan, podstrony = _podstrony(sesje, skan_id)
    adresy = [u.removeprefix(site) for u, *_ in podstrony]
    assert adresy == ["/", "/a.html", "/b.html", "/c.html", "/d.html", "/ukryta.html", "/a1.html"]
    assert dict((u.removeprefix(site), z) for u, _, _, z in podstrony)["/ukryta.html"] == "sitemap.xml"
    assert "/prywatne/x.html" not in adresy                         # robots.txt
    assert skan.odkrywanie["stop_reason"] == "kolejka_pusta"


@pytest.mark.browser
def test_depth_zero_gives_start_page_only(site, sesje, ustawienia):
    skan_id = _skan(sesje, site + "/", max_podstron=20, glebokosc=0)
    assert _odkryj(sesje, skan_id, ustawienia) == 1


@pytest.mark.browser
def test_second_call_for_same_scan_is_safe(site, sesje, ustawienia):
    """Kolejka z acks_late: po padnięciu workera zadanie odkrywania wraca – drugi raz nie dubluje podstron."""
    skan_id = _skan(sesje, site + "/", max_podstron=4)
    assert _odkryj(sesje, skan_id, ustawienia) == 4
    assert _odkryj(sesje, skan_id, ustawienia) == 0                  # limit już osiągnięty
    _, podstrony = _podstrony(sesje, skan_id)
    assert len(podstrony) == 4
    assert (ustawienia.wyniki_dir / f"skan-{skan_id}" / "crawl.json").exists()

    # podstrony już przetworzone w skanie zostają; ponowne odkrywanie uzupełnia tylko do limitu
    with sesje() as s:
        skan = s.get(Skan, skan_id)
        skan.podstrony[1].status = StatusPodstrony.GOTOWA
        skan.parametry = {**skan.parametry, "max_podstron": 6}
        s.commit()
    assert _odkryj(sesje, skan_id, ustawienia) == 2
    skan, podstrony = _podstrony(sesje, skan_id)
    assert len(podstrony) == 6 and len({u for u, *_ in podstrony}) == 6
    assert podstrony[1][1] == StatusPodstrony.GOTOWA


@pytest.mark.browser
def test_time_limit_returns_what_was_found(site, sesje, ustawienia):
    skan_id = _skan(sesje, site + "/", max_podstron=20, glebokosc=2)
    assert _odkryj(sesje, skan_id, ustawienia, budzet_s=0) == 6       # startowa + jej linki + mapa, bez wczytywania
    skan, _ = _podstrony(sesje, skan_id)
    assert skan.odkrywanie["stop_reason"] == "limit_czasu"


@pytest.mark.browser
def test_pause_continues_from_last_request_saved_in_database(site, sesje, tmp_path):
    from audytor.worker.odkrywanie import odkryj_podstrony

    ustawienia = Ustawienia(db_url=f"sqlite:///{tmp_path / 'audytor.db'}", wyniki_dir=tmp_path / "w", opoznienie_s=5)
    skan_id = _skan(sesje, site + "/", max_podstron=2)
    with sesje() as s:
        s.get(Skan, skan_id).ostatnie_zapytanie = datetime.now(timezone.utc)
        s.commit()
    pauzy = []
    odkryj_podstrony(sesje, skan_id, ustawienia, renderer=_renderer, spij=pauzy.append)
    assert pauzy and pauzy[0] > 4                                    # pierwsze zapytanie czeka na pauzę z bazy


@pytest.mark.browser
@pytest.mark.parametrize("sciezka, opis", [
    ("/prywatne/start.html", "zablokowana w robots.txt"),
    ("/nie-ma-takiej.html", "zwróciła błąd HTTP 404"),
])
def test_start_page_problem_is_polish_error(site, sesje, ustawienia, sciezka, opis):
    from audytor.worker.odkrywanie import OdkrywanieNieudane

    skan_id = _skan(sesje, site + sciezka)
    with pytest.raises(OdkrywanieNieudane, match=opis):
        _odkryj(sesje, skan_id, ustawienia)
    skan, podstrony = _podstrony(sesje, skan_id)
    assert podstrony == [] and skan.status == StatusSkanu.OCZEKUJE


def test_browser_failure_and_missing_scan_are_polish_errors(sesje, ustawienia):
    from audytor.worker.odkrywanie import OdkrywanieNieudane, odkryj_podstrony

    def zepsuta(_):
        raise RuntimeError("Chromium nie wystartował")

    skan_id = _skan(sesje, "https://gmina-testowa.pl/")
    with pytest.raises(OdkrywanieNieudane, match="Odkrywanie podstron nie powiodło się: RuntimeError: Chromium"):
        odkryj_podstrony(sesje, skan_id, ustawienia, renderer=zepsuta)
    with pytest.raises(OdkrywanieNieudane, match="Nie ma skanu #999"):
        odkryj_podstrony(sesje, 999, ustawienia, renderer=zepsuta)


def test_parameters_are_clamped(sesje, ustawienia, monkeypatch):
    """Złe albo zbyt duże parametry nie wysypują odkrywania – przycinamy je do zakresów API."""
    from audytor.worker import odkrywanie

    uzyte = {}

    class Atrapa:
        def __init__(self, renderer, opcje, limiter=None):
            uzyte["opcje"] = opcje

        def crawl(self, url, out_dir=None):
            raise RuntimeError("koniec testu")

    monkeypatch.setattr(odkrywanie, "SiteCrawler", Atrapa)

    class R:
        robots = None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    skan_id = _skan(sesje, "https://gmina-testowa.pl/", glebokosc="dużo", max_podstron=999)
    with pytest.raises(odkrywanie.OdkrywanieNieudane):
        odkrywanie.odkryj_podstrony(sesje, skan_id, ustawienia, renderer=lambda u: R())
    assert uzyte["opcje"].max_depth == 2 and uzyte["opcje"].max_pages == 50
    assert uzyte["opcje"].time_budget_s == 120 and uzyte["opcje"].use_sitemap
