"""Model wizyjny w kroku `alt`: czy alt pasuje do obrazu i opis obrazu (osoba 4, F9, sprint 3).

Nie jest osobnym krokiem skanu: woła go krok `alt`, gdy włączony jest parametr `alt_wizja`. Dla każdego obrazu:

1. niepusty alt – pytanie wprost, czy pasuje do obrazu. „Nie” daje od razu problem `niezgodny_z_obrazem`
   (`niezgodne`) i model tekstowy nie jest już o ten obraz pytany. Działa także bez modelu tekstowego.
   Wyjątek: ikony w linkach (`jest_ikona_linku`) – ich alt mówi, co robi link, a nie co widać;
2. pozostałe – opis obrazu do promptu oceny altu (`teksty`), gdy model tekstowy jest włączony. Bez obrazów
   w linkach: ich alt ma mówić, dokąd prowadzi link, a z opisem Bielik zaczyna oceniać wygląd (wasilkow.pl:
   zastrzeżenia do 6 z 16 poprawnych altów, bez opisu do 1).

Wszystkie pytania do modelu wizyjnego padają **przed** oceną altów, a nie na zmianę z nią. Na wspólnym
serwerze modeli (karta 8 GB) Gemma i Bielik nie mieszczą się razem w pamięci, więc pytanie ich na przemian
oznaczałoby wczytywanie modelu przy każdym obrazie – tak jest jedno przełączenie na podstronę.
Strona jest zamykana, zanim zacznie się ocena.

Opisy i pomiar kosztu (czas, tokeny, trafienia cache) zapisujemy w `opisy-obrazow.json` w folderze podstrony:
audytor widzi, na jakiej podstawie model uznał alt za niezgodny z obrazem.
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from celery.exceptions import SoftTimeLimitExceeded
from PIL import Image

from audytor.ai import WynikAlt
from audytor.ai.obrazy import ObrazNaStronie
from audytor.wizja import KlientWizji, Opisywacz, Pomiar
from audytor.wizja.opisywacz import Cache

from . import KontekstPodstrony

log = logging.getLogger(__name__)

PLIK_OPISOW = "opisy-obrazow.json"
# Poniżej tylu sekund budżetu skanu nie zaczynamy kolejnego opisu – zostaje czas na ocenę altów i dalsze kroki.
ZAPAS_S = 150.0
# Na zestawie tests/data/alt/alt_obrazy.jsonl każde „nie pasuje” było słuszne (0 fałszywych alarmów), ale zestaw
# jest mały, a model nie zwraca własnej miary pewności – stąd 0,8, a nie 1,0.
PEWNOSC_NIEZGODNOSCI = 0.8
# Obraz w linku z krótszym bokiem poniżej tylu pikseli to ikona. Pytany wprost model widzi literę „f”, a nie
# „Facebook”, i odrzuca poprawny alt (2 z 7 w teście; na większych grafikach w linkach 1 z 19).
MAX_IKONA_PX = 100

# Skany, w których model wizyjny przestał odpowiadać – kolejne podstrony nie czekają znowu na limit czasu.
_bez_wizji: set[int] = set()


@dataclass
class OpisyPodstrony:
    teksty: dict[str, str] = field(default_factory=dict)      # selektor obrazu -> opis do promptu oceny altu
    niezgodne: dict[str, WynikAlt] = field(default_factory=dict)      # selektor -> gotowa ocena „nie pasuje”
    pomiar: Pomiar = field(default_factory=Pomiar)
    ostrzezenia: list[str] = field(default_factory=list)


def jest_ikona_linku(obraz: ObrazNaStronie, plik: bytes | Image.Image) -> bool:
    rozmiar = plik.size if isinstance(plik, Image.Image) else Image.open(io.BytesIO(plik)).size
    return obraz.w_linku and min(rozmiar) < MAX_IKONA_PX


def opisz_obrazy(ctx: KontekstPodstrony, obrazy: Iterable[ObrazNaStronie], nowy_klient: Callable[[], KlientWizji],
                 limit: int, cache: Cache | None = None, opisy: bool = True) -> OpisyPodstrony:
    """Pytania do modelu wizyjnego o podane obrazy. Problem z modelem albo stroną = ostrzeżenie, nie wyjątek.

    `opisy=False` – tylko zgodność altu z obrazem (model tekstowy wyłączony, opis nie byłby użyty).
    """
    from audytor import wizja

    wynik = OpisyPodstrony()
    obrazy = list(obrazy)
    if not obrazy or limit <= 0:
        return wynik
    if ctx.skan_id in _bez_wizji:
        wynik.ostrzezenia.append("opis obrazów wyłączony – model wizyjny nie odpowiadał na wcześniejszej podstronie")
        return wynik
    szczegoly = []
    try:
        opisywacz = Opisywacz(nowy_klient(), limit, cache, moge_pytac=lambda: ctx.pozostalo_s() >= ZAPAS_S)
        wynik.pomiar = opisywacz.pomiar
        with ctx.otworz(ctx.url) as opened:
            for obraz in obrazy:
                plik = wizja.zrzut_elementu(opened.page, obraz.selektor)
                if plik is None:
                    continue
                alt = (obraz.alt or "").strip()
                zgodnosc = opisywacz.pasuje(plik, alt) if alt and not jest_ikona_linku(obraz, plik) else None
                niezgodny = zgodnosc is not None and not zgodnosc.pasuje
                opis = opisywacz.opisz(plik) if opisy and not niezgodny and not obraz.w_linku else None
                if niezgodny:
                    wynik.niezgodne[obraz.selektor] = WynikAlt(
                        "blad", "niezgodny_z_obrazem", PEWNOSC_NIEZGODNOSCI,
                        f"Na obrazie: {zgodnosc.na_obrazie or '(brak opisu)'} {zgodnosc.powod}".strip(), "ai",
                        model=zgodnosc.model)
                if opis is not None:
                    wynik.teksty[obraz.selektor] = opis.do_promptu()
                if zgodnosc is not None or opis is not None:
                    szczegoly.append({"selektor": obraz.selektor, "src": obraz.src, "alt": obraz.alt,
                                      "zgodnosc": zgodnosc.to_dict() if zgodnosc else None,
                                      "opis": opis.to_dict() if opis else None})
    except SoftTimeLimitExceeded:   # limit czasu zadania Celery to nie awaria modelu
        raise
    except Exception as exc:   # noqa: BLE001 – strona nie wstała: alty są oceniane bez opisów
        wynik.ostrzezenia.append(f"opis obrazów wyłączony – {exc}"[:250])
        return wynik

    if opisywacz.powod:
        _bez_wizji.add(ctx.skan_id)
        wynik.ostrzezenia.append(f"opis obrazów wyłączony – {opisywacz.powod}")
    if opisywacz.pominiete:
        wynik.ostrzezenia.append(f"obrazy bez sprawdzenia modelem wizyjnym – {opisywacz.pominiete} "
                                 f"(limit {limit}, brak czasu skanu albo błąd modelu)")
    if ctx.folder is not None and szczegoly:
        dane = {"model": opisywacz.klient.nazwa_modelu, "pomiar": wynik.pomiar.to_dict(), "obrazy": szczegoly}
        (ctx.folder / PLIK_OPISOW).write_text(json.dumps(dane, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Skan #%s, %s: model wizyjny – %s", ctx.skan_id, ctx.url, wynik.pomiar.to_dict())
    return wynik
