"""Test fokusu w trybie „witryna” (F8, sprint 3): cały przebieg workera na lokalnej witrynie, z Chromium."""

import functools
import http.server
import os
import threading
from dataclasses import replace
from datetime import datetime, timezone

import pytest

pytest.importorskip("playwright")

from audytor.crawler.render import Renderer, RenderOptions  # noqa: E402
from audytor.db import Skan, StatusSkanu, wynik_fokusu_dict  # noqa: E402
from audytor.fokus.witryna import StanWitryny  # noqa: E402
from audytor.worker.kroki import Kroki  # noqa: E402
from audytor.worker.kroki import fokus as krok_fokusu  # noqa: E402
from audytor.worker.zadania import wykonaj_skan  # noqa: E402

pytestmark = pytest.mark.browser

STYL = """<style>
  a, button, input { display: inline-block; margin: 12px; padding: 6px 12px; border: 1px solid #888; }
  :focus-visible { outline: 3px solid #000; outline-offset: 2px; }
  .bez-fokusu:focus { outline: none; }
</style>"""
MENU = "<nav class='menu'>" + "".join(f"<a class='poz' href='/{n}.html'>{n.title()}</a>" for n in
                                      ("start", "urzad", "kultura", "sport", "kontakt")) + "</nav>"


def strona(tytul, tresc):
    return f"""<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{tytul}</title>{STYL}</head>
<body>{MENU}<main><h1>{tytul}</h1>{tresc}</main></body></html>"""


STRONY = {
    "index.html": strona("Gmina", '<section class="kafelki"><a class="kafel" href="/a1.html">Dożynki</a></section>'),
    "a1.html": strona("Dożynki", '<article class="wpis"><p class="lead">Tekst</p><div class="tagi">'
                                 '<a class="tag bez-fokusu" href="/t1">Święta</a></div></article>'),
    "a2.html": strona("Remont", '<article class="wpis"><p class="lead">Inny</p><div class="tagi">'
                                '<a class="tag bez-fokusu" href="/t2">Drogi</a></div></article>'),
    "formularz.html": strona("Napisz", '<form class="formularz"><fieldset class="pola"><input class="pole" name="imie">'
                                       '<button class="wyslij bez-fokusu">Wyślij</button></fieldset></form>'),
}


class _Cichy(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def witryna(tmp_path_factory):
    root = tmp_path_factory.mktemp("witryna-fokus")
    for nazwa, html in STRONY.items():
        (root / nazwa).write_text(html, encoding="utf-8")
    serwer = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Cichy, directory=str(root)))
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serwer.server_address[1]}"
    serwer.shutdown()


@pytest.fixture
def skanuj(sesje, ustawienia, witryna):
    ust = replace(ustawienia, przegladarka=os.environ.get("AUDYTOR_PRZEGLADARKA") or None, timeout_s=15,
                  opoznienie_s=0)

    def renderer(u):
        return Renderer(RenderOptions(channel=u.przegladarka, settle_ms=50, network_idle_ms=1000, cookie_wait_ms=100,
                                      save_mhtml=False, screenshot_type="jpeg"))

    try:
        with renderer(ust):
            pass
    except Exception as exc:
        pytest.skip(f"Przeglądarka niedostępna: {exc}")

    def uruchom(**parametry):
        podstrony = [f"{witryna}/{n}" for n in STRONY if n != "index.html"]
        with sesje() as sesja:
            skan = Skan(url_startowy=f"{witryna}/index.html", status=StatusSkanu.OCZEKUJE,
                        utworzono=datetime.now(timezone.utc), parametry={"podstrony": podstrony, **parametry})
            sesja.add(skan)
            sesja.commit()
            skan_id = skan.id
        assert wykonaj_skan(sesje, skan_id, ust, renderer=renderer,
                            kroki=Kroki(podstrony=(krok_fokusu.KROK,))) == StatusSkanu.ZAKONCZONY
        with sesje() as sesja:
            wyniki = {p.url.rsplit("/", 1)[-1]: wynik_fokusu_dict(p) for p in sesja.get(Skan, skan_id).podstrony}
        return wyniki, ust.wyniki_dir / f"skan-{skan_id}"

    return uruchom


def test_site_mode_tests_one_page_per_template(skanuj):
    wyniki, folder_skanu = skanuj(tryb="witryna")

    assert [n for n, w in wyniki.items() if w] == ["index.html", "a1.html", "formularz.html"]   # a2 = szablon a1
    assert [k["nazwa"] for k in wyniki["index.html"]["kroki"]] == [
        "Start", "Urzad", "Kultura", "Sport", "Kontakt", "Dożynki"]

    # Na podstronie menu jest pominięte, więc test dochodzi do treści.
    assert [(k["nazwa"], k["werdykt"]) for k in wyniki["a1.html"]["kroki"]] == [("Święta", "brak")]
    assert wyniki["a1.html"]["podsumowanie"]["pominiete_znane"] == 5
    assert [(k["tag"], k["werdykt"]) for k in wyniki["formularz.html"]["kroki"]] == [("input", "ok"), ("button", "brak")]
    assert len(StanWitryny.wczytaj(folder_skanu).strony) == 3


def test_page_limit_and_list_mode(skanuj):
    wyniki, _ = skanuj(tryb="witryna", fokus_max_podstron=2)
    assert [n for n, w in wyniki.items() if w] == ["index.html", "a1.html"]

    wyniki, folder_skanu = skanuj()                      # lista podstron: jak w sprincie 2
    assert [n for n, w in wyniki.items() if w] == ["index.html"]
    assert not (folder_skanu / "fokus-witryna.json").exists()
