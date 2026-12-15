"""Lokalne witryny gmin do testów trybu „witryna” i deklaracji (osoba 5, sprint 3) – bez internetu.

Każdy folder obok tego pliku to jedna mała witryna (opis i oczekiwane wyniki:
tests/data/deklaracje-oczekiwane.json, klucz `witryny_gmin`). W plikach .html, .xml i .txt serwer podmienia:

- `{{BAZA}}` – adres, pod którym przyszło zapytanie (np. http://127.0.0.1:8090),
- `{{BAZA_BIP}}` – ten sam serwer pod drugą nazwą hosta (127.0.0.1 <-> localhost): dla audytora to inna
  domena, tak jak BIP gminy na osobnym adresie.

Uruchomienie ręczne (np. do demo skanu w trybu „witryna” przez API):

    python tests/data/witryny/serwer.py gmina-lipowo --port 8090
    # potem: POST /skany {"url": "http://127.0.0.1:8090/", "tryb": "witryna", ...}
    # (z kontenera Dockera: http://host.docker.internal:8090/ – wtedy BIP w gminie-klonowo nie działa)

W testach:

    from serwer import serwuj            # import przez importlib – patrz tests/deklaracja/test_witryny_gmin.py
    with serwuj("gmina-lipowo") as baza:  # baza = "http://127.0.0.1:<wolny port>"
        ...
"""

from __future__ import annotations

import argparse
import http.server
import mimetypes
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
TEKSTOWE = {".html", ".xml", ".txt"}
WITRYNY = tuple(sorted(p.name for p in FOLDER.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))))


def _drugi_host(host: str) -> str:
    """127.0.0.1:port <-> localhost:port (inna domena dla audytora, ten sam serwer)."""
    nazwa, _, port = host.partition(":")
    druga = {"127.0.0.1": "localhost", "localhost": "127.0.0.1"}.get(nazwa, nazwa)
    return f"{druga}:{port}" if port else druga


def _handler(korzen: Path) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        zapytania: list[str] = []

        def log_message(self, *args) -> None:  # cisza w testach
            pass

        def do_GET(self) -> None:  # noqa: N802 – nazwa z http.server
            sciezka = self.path.split("?", 1)[0].split("#", 1)[0]
            type(self).zapytania.append(sciezka)
            plik = (korzen / sciezka.lstrip("/")).resolve()
            if plik.is_dir():
                plik = plik / "index.html"
            if korzen not in plik.parents or not plik.is_file():
                return self._wyslij(404, b"<!doctype html><title>404</title><h1>Nie znaleziono</h1>", "text/html")
            dane = plik.read_bytes()
            if plik.suffix in TEKSTOWE:
                host = self.headers.get("Host") or f"127.0.0.1:{self.server.server_address[1]}"
                tekst = dane.decode("utf-8").replace("{{BAZA_BIP}}", f"http://{_drugi_host(host)}")
                dane = tekst.replace("{{BAZA}}", f"http://{host}").encode("utf-8")
            typ = mimetypes.guess_type(plik.name)[0] or "application/octet-stream"
            self._wyslij(200, dane, typ)

        def _wyslij(self, kod: int, dane: bytes, typ: str) -> None:
            self.send_response(kod)
            self.send_header("Content-Type", f"{typ}; charset=utf-8" if typ.startswith("text/") else typ)
            self.send_header("Content-Length", str(len(dane)))
            self.end_headers()
            self.wfile.write(dane)

    return Handler


@contextmanager
def serwuj(nazwa: str, port: int = 0) -> Iterator[str]:
    """Uruchamia witrynę `nazwa` na 127.0.0.1 w osobnym wątku; zwraca adres bazowy bez końcowego „/”."""
    korzen = (FOLDER / nazwa).resolve()
    if nazwa not in WITRYNY:
        raise ValueError(f"Nie ma witryny {nazwa!r}; dostępne: {', '.join(WITRYNY)}")
    serwer = http.server.ThreadingHTTPServer(("127.0.0.1", port), _handler(korzen))
    watek = threading.Thread(target=serwer.serve_forever, daemon=True)
    watek.start()
    try:
        yield f"http://127.0.0.1:{serwer.server_address[1]}"
    finally:
        serwer.shutdown()
        serwer.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Lokalna witryna gminy do testów (Ctrl+C kończy).")
    parser.add_argument("witryna", choices=WITRYNY)
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    with serwuj(args.witryna, args.port) as baza:
        print(f"{args.witryna}: {baza}/  (BIP jako inna domena: {baza.replace('127.0.0.1', 'localhost')}/)")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
