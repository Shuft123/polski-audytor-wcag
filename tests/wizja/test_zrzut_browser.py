"""Wycinek obrazu z żywej strony (Chromium, lokalny serwer, bez modelu)."""

import functools
import http.server
import io
import threading

import pytest
from PIL import Image

pytest.importorskip("playwright")

from audytor.crawler.render import Renderer, RenderOptions  # noqa: E402
from audytor.wizja import zrzut_elementu  # noqa: E402

pytestmark = pytest.mark.browser

# Zdjęcie w nagłówku z nałożonym menu (jak na wasilkow.pl) i ikona SVG.
STRONA = """<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><title>Obrazy</title></head>
<body style="margin:0">
  <div style="position:relative">
    <img id="naglowek" src="naglowek.png" alt="">
    <nav style="position:absolute;top:10px;left:10px;color:#fff;font-size:30px">MENU STRONY</nav>
  </div>
  <img id="ikona" src="ikona.svg" alt="Szukaj" width="40" height="40">
  <img id="ukryty" src="naglowek.png" alt="" style="display:none">
</body></html>
"""
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="15" fill="red"/></svg>'


class _Cichy(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def strona(tmp_path_factory):
    root = tmp_path_factory.mktemp("obrazy")
    (root / "index.html").write_text(STRONA, encoding="utf-8")
    Image.new("RGB", (300, 100), (0, 90, 40)).save(root / "naglowek.png")
    (root / "ikona.svg").write_text(SVG, encoding="utf-8")
    serwer = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Cichy, directory=str(root)))
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serwer.server_address[1]}", root
    serwer.shutdown()


@pytest.fixture(scope="module")
def strona_otwarta(strona):
    url, root = strona
    try:
        renderer = Renderer(RenderOptions(settle_ms=100, network_idle_ms=1000, cookie_wait_ms=200, save_mhtml=False))
        renderer.start()
    except Exception as exc:
        pytest.skip(f"Chromium niedostępny: {exc}")
    with renderer.open(url + "/index.html") as opened:
        yield opened.page, root
    renderer.close()


def test_original_file_is_used_not_screen_with_overlay(strona_otwarta):
    page, root = strona_otwarta
    dane = zrzut_elementu(page, "#naglowek")
    assert dane == (root / "naglowek.png").read_bytes()      # bez napisu „MENU STRONY” z HTML


def test_svg_falls_back_to_element_screenshot(strona_otwarta):
    page, _ = strona_otwarta
    obraz = Image.open(io.BytesIO(zrzut_elementu(page, "#ikona")))
    assert obraz.format == "PNG" and obraz.size == (40, 40)


def test_missing_or_hidden_element_gives_none(strona_otwarta):
    page, _ = strona_otwarta
    assert zrzut_elementu(page, "#nie-ma") is None
    assert zrzut_elementu(page, "#ukryty") is None
