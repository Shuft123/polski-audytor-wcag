"""Raport PDF z wyników skanu (sprint 3, osoba 6) – szkielet: HTML (Jinja2) -> PDF (WeasyPrint, PDF/UA-1).

Wejście to te same dane, które zwraca `GET /skany/{id}/wyniki` (`WynikiSkanu.model_dump(mode="json")`), więc
raport nie ma własnej logiki liczenia – pokazuje to, co API.

    from audytor.raport import raport_pdf
    pdf: bytes = raport_pdf(wyniki)             # wyniki – słownik z /wyniki

Bezpieczeństwo: dane pochodzą z obcych stron (fragmenty HTML, tytuły), więc szablon ma autoescape, a WeasyPrint
nie pobiera nic z sieci (`_bez_sieci`) – raport nie odpytuje witryny gminy ani adresów z jej kodu.

Raport sam ma być dostępny: PDF/UA-1 (znaczniki struktury, język `pl`, tytuł dokumentu), nagłówki w kolejności,
tabele z nagłówkami kolumn, bez informacji przekazywanej samym kolorem.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

WARIANT_PDF = "pdf/ua-1"
MAKS_PROBLEMOW_PODSTRONY = 200          # szkielet: długie listy ucinamy z informacją, ile pominięto

ETYKIETY_STATUSU = {"blad": "Błąd", "do_weryfikacji": "Do weryfikacji", "odrzucony": "Odrzucony"}
ETYKIETY_WAGI = {"krytyczna": "krytyczna", "powazna": "poważna", "umiarkowana": "umiarkowana", "drobna": "drobna"}
ETYKIETY_DEKLARACJI = {"zgodna": "zgodna z wymaganiami", "z_uwagami": "z uwagami", "niezgodna": "niezgodna"}

_srodowisko = Environment(
    loader=PackageLoader("audytor.raport", "szablony"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def _data(iso: str | None) -> str:
    if not iso:
        return "–"
    try:
        czas = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    return czas.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")


def _procent(ulamek: float | None) -> str:
    return f"{round((ulamek or 0) * 100)}%"


_srodowisko.filters.update(data=_data, procent=_procent,
                           status=lambda s: ETYKIETY_STATUSU.get(s, s or "–"),
                           waga=lambda w: ETYKIETY_WAGI.get(w, w or "–"))


def _dane_raportu(wyniki: dict[str, Any], wygenerowano: datetime | None) -> dict[str, Any]:
    skan = wyniki["skan"]
    podsumowanie = wyniki.get("podsumowanie") or {}
    z_szablonu = {k for g in podsumowanie.get("szablon", []) for k in g.get("klucze", [])}
    podstrony = []
    statusy: Counter[str] = Counter()
    for p in wyniki.get("podstrony", []):
        problemy = [x for x in p.get("problemy", []) if x.get("status") != "odrzucony"]
        statusy.update(x.get("status") for x in problemy)
        unikalne = [x for x in problemy if x.get("id") not in z_szablonu]
        podstrony.append({
            "url": p["url"], "blad": p.get("blad"), "http_status": p.get("http_status"),
            "liczba": len(problemy), "z_szablonu": len(problemy) - len(unikalne),
            "problemy": unikalne[:MAKS_PROBLEMOW_PODSTRONY],
            "pominieto": max(len(unikalne) - MAKS_PROBLEMOW_PODSTRONY, 0),
        })
    deklaracja = wyniki.get("deklaracja")
    walidacja = (deklaracja or {}).get("walidacja") or {}
    return {
        "skan": skan,
        "podstrony": podstrony,
        "sprawdzone": [p for p in podstrony if not p["blad"]],
        "z_bledem": [p for p in podstrony if p["blad"]],
        "statusy": statusy,
        "podsumowanie": podsumowanie,
        "szablon": podsumowanie.get("szablon", []),
        "deklaracja": deklaracja,
        "ocena_deklaracji": ETYKIETY_DEKLARACJI.get(walidacja.get("ocena"), walidacja.get("ocena")),
        "walidacja": walidacja,
        "wygenerowano": (wygenerowano or datetime.now(timezone.utc)).isoformat(),
    }


def raport_html(wyniki: dict[str, Any], wygenerowano: datetime | None = None) -> str:
    """Raport jako dokument HTML (podstawa PDF; przydatny też do podglądu w przeglądarce)."""
    return _srodowisko.get_template("raport.html").render(**_dane_raportu(wyniki, wygenerowano))


def _bez_sieci(url: str, *args, **kwargs):
    raise ValueError(f"Raport nie pobiera zasobów z zewnątrz: {url[:80]}")


def _pobieracz():
    """WeasyPrint >= 66 chce obiektu `URLFetcher`, starsze – funkcji. Oba nic nie pobierają."""
    try:
        from weasyprint.urls import URLFetcher
    except ImportError:
        return _bez_sieci

    class BezSieci(URLFetcher):
        def fetch(self, url, headers=None):
            return _bez_sieci(url)

    return BezSieci()


def raport_pdf(wyniki: dict[str, Any], wygenerowano: datetime | None = None) -> bytes:
    """Raport PDF (PDF/UA-1). Wymaga WeasyPrint i bibliotek Pango (w obrazie Dockera są)."""
    from weasyprint import HTML   # import tutaj: ciężki i wymaga bibliotek systemowych

    html = raport_html(wyniki, wygenerowano)
    return HTML(string=html, base_url=None, url_fetcher=_pobieracz()).write_pdf(pdf_variant=WARIANT_PDF)


__all__ = ["raport_html", "raport_pdf"]
