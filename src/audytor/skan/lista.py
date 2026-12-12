"""Skan wielu podstron (F6, sprint 2): lista adresów do sprawdzenia.

Limit tempa zapytań na witrynę jest wspólny z crawlerem: `audytor.crawler.tempo.RateLimiter` (sprint 3).

Używają tego worker (`audytor.worker.zadania`) i komenda `audytor-scan`. Skąd lista podstron:
  - sprint 2: `url_startowy` skanu + podane jawnie `parametry["podstrony"]` (API, wiersz poleceń),
  - sprint 3: lista z crawlera wielu podstron (F1, osoba 1) – ta sama funkcja `lista_podstron`.

Parametry skanu (pole `parametry` w tabeli `skan`, docs/audyt-axe.md):
    "podstrony":    lista adresów do sprawdzenia oprócz strony startowej (tylko ta sama witryna),
    "max_podstron": ile podstron najwyżej (domyślnie 20, maks. 50) – licząc stronę startową.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from audytor.crawler.links import is_internal, normalize_url

DOMYSLNIE_MAX_PODSTRON = 20
LIMIT_PODSTRON = 50            # twardy limit – skan dłuższej listy to zadanie kolejki (F4, sprint 3)


@dataclass
class ListaPodstron:
    adresy: list[str]                                   # do sprawdzenia, strona startowa pierwsza
    pominiete: list[str] = field(default_factory=list)  # komunikaty: co i dlaczego pominięto


def _liczba(wartosc: object, domyslnie: int) -> int:
    try:
        return int(wartosc)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return domyslnie


def lista_podstron(url_startowy: str, parametry: dict | None = None) -> ListaPodstron:
    """Strona startowa + `parametry["podstrony"]`: znormalizowane, bez duplikatów, tylko ta sama witryna,
    najwyżej `parametry["max_podstron"]` adresów (domyślnie 20, nie więcej niż 50)."""
    parametry = parametry or {}
    start = normalize_url(url_startowy) or url_startowy
    limit = min(max(_liczba(parametry.get("max_podstron"), DOMYSLNIE_MAX_PODSTRON), 1), LIMIT_PODSTRON)
    podane = parametry.get("podstrony") or []
    if isinstance(podane, str):
        podane = [podane]

    wynik = ListaPodstron(adresy=[start])
    widziane = {start}
    nadmiarowe = 0
    for surowy in podane:
        url = normalize_url(str(surowy))   # bez fragmentu #, z ukośnikiem po domenie
        if url is None:
            wynik.pominiete.append(f"{surowy}: nieprawidłowy adres")
        elif url in widziane:
            continue                        # duplikat – bez komunikatu
        elif not is_internal(url, start):
            wynik.pominiete.append(f"{url}: inna witryna niż {start}")
        elif len(wynik.adresy) >= limit:
            nadmiarowe += 1
        else:
            wynik.adresy.append(url)
        if url is not None:
            widziane.add(url)
    if nadmiarowe:
        wynik.pominiete.append(f"pominięto {nadmiarowe} podstron ponad limit {limit}")
    return wynik
