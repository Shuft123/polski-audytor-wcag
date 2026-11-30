"""Test fokusu w przebiegu skanu z prawdziwą przeglądarką: worker -> krok fokusu -> baza i pliki (F8).

Strona z lokalnego serwera HTTP, bez internetu i bez modelu AI. Pomijany, gdy Chromium nie jest zainstalowany.
"""

import functools
import http.server
import os
import threading
from dataclasses import replace

import pytest

pytest.importorskip("playwright")

from audytor.crawler.render import Renderer, RenderOptions  # noqa: E402
from audytor.db import Skan, StatusSkanu, wynik_fokusu_dict  # noqa: E402
from audytor.worker.kroki import Kroki  # noqa: E402
from audytor.worker.kroki import fokus as krok_fokusu  # noqa: E402
from audytor.worker.zadania import wykonaj_skan  # noqa: E402
from audytor.wyniki import wczytaj_wynik  # noqa: E402

pytestmark = pytest.mark.browser

STRONA = """<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><title>Gmina testowa</title>
<style>
  body { font: 16px sans-serif; background: #fff; margin: 20px; }
  a, button { display: inline-block; margin: 20px; padding: 6px 12px; background: #eee; border: 0; color: #000; }
  #dobry:focus-visible { outline: 3px solid #000; outline-offset: 2px; }
  #zly:focus { outline: none; }
</style></head>
<body><main><h1>Gmina</h1>
  <a id="dobry" href="#a">Aktualności</a>
  <button id="zly">Szukaj</button>
  <a id="kontakt" href="#k">Kontakt</a>
</main></body></html>
"""


class _CichyHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def strona(tmp_path_factory):
    root = tmp_path_factory.mktemp("strona-fokus")
    (root / "index.html").write_text(STRONA, encoding="utf-8")
    serwer = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_CichyHandler, directory=str(root)))
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serwer.server_address[1]}"
    serwer.shutdown()


@pytest.fixture
def ust(ustawienia):
    ust = replace(ustawienia, przegladarka=os.environ.get("AUDYTOR_PRZEGLADARKA") or None, timeout_s=15)
    try:
        with Renderer(RenderOptions(channel=ust.przegladarka)):
            pass
    except Exception as exc:
        pytest.skip(f"Przeglądarka niedostępna: {exc}")
    return ust


def _szybki_renderer(ust):
    return Renderer(RenderOptions(channel=ust.przegladarka, settle_ms=100, network_idle_ms=1000,
                                  cookie_wait_ms=300, save_mhtml=False, screenshot_type="jpeg"))


def _skan(sesje, url, parametry=None):
    from datetime import datetime, timezone

    with sesje() as sesja:
        s = Skan(url_startowy=url, status=StatusSkanu.OCZEKUJE, utworzono=datetime.now(timezone.utc),
                 parametry=parametry or {})
        sesja.add(s)
        sesja.commit()
        return s.id


def test_focus_step_saves_result_problems_and_files(sesje, ust, strona):
    skan_id = _skan(sesje, strona + "/index.html", {"fokus_max_krokow": 10})

    status = wykonaj_skan(sesje, skan_id, ust, renderer=_szybki_renderer,
                          kroki=Kroki(podstrony=(krok_fokusu.KROK,)))

    assert status == StatusSkanu.ZAKONCZONY
    with sesje() as sesja:
        [podstrona] = sesja.get(Skan, skan_id).podstrony
        fokus = wynik_fokusu_dict(podstrona)
        assert fokus["limit_krokow"] == 10
        werdykty = {k["selektor"]: k["werdykt"] for k in fokus["kroki"]}
        assert werdykty == {"#dobry": "ok", "#zly": "brak", "#kontakt": "ok"}
        assert [p.regula for p in podstrona.problemy if p.zrodlo == "heurystyka"] == ["fokus-niewidoczny"]
        assert fokus["mapa"] == krok_fokusu.PLIK_MAPY
        folder = ust.wyniki_dir / f"skan-{skan_id}" / podstrona.migawka

    # Obraz porównania tylko dla elementu z problemem; ścieżka względem folderu podstrony.
    pliki = {k["selektor"]: k["plik_porownania"] for k in fokus["kroki"]}
    assert pliki["#dobry"] is None and pliki["#kontakt"] is None
    assert (folder / pliki["#zly"]).is_file() and pliki["#zly"].startswith("fokus/")
    assert (folder / krok_fokusu.PLIK_MAPY).is_file()
    # Problem fokusu jest też w wynik.json (raport i API czytają jedno źródło).
    assert any(p.regula == "fokus-niewidoczny" for p in wczytaj_wynik(folder).problemy)


def test_focus_step_can_be_skipped(sesje, ust, strona):
    skan_id = _skan(sesje, strona + "/index.html", {"pomin_kroki": ["fokus"]})

    status = wykonaj_skan(sesje, skan_id, ust, renderer=_szybki_renderer,
                          kroki=Kroki(podstrony=(krok_fokusu.KROK,)))

    assert status == StatusSkanu.ZAKONCZONY
    with sesje() as sesja:
        [podstrona] = sesja.get(Skan, skan_id).podstrony
        assert wynik_fokusu_dict(podstrona) is None
