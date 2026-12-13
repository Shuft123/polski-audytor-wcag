"""Krok: ocena tekstu alternatywnego obrazów (osoba 3, F9, WCAG 1.1.1) – sprint 3.

Uruchamiany dla każdej sprawdzonej podstrony, po axe-core. Obrazy bierze z migawki (`dom.html`), więc nie
wczytuje strony drugi raz – chyba że włączony jest opis obrazu modelem wizyjnym (niżej).

Przebieg dla jednej podstrony:
1. obrazy z `dom.html` (`audytor.ai.obrazy_z_migawki`); pomijane: ukryte (`aria-hidden`, `role="presentation"`),
   bez atrybutu alt (zgłasza je axe-core – `image-alt`) i powtórzenia (ten sam src, alt i link);
2. reguły (bez modelu) – rozstrzygają nazwy plików, „zdjęcie”, puste alty w linkach itd.;
3. reszta idzie do modelu (Bielik), jeśli jest włączony – najwyżej `alt_max_obrazow` na podstronę i tylko,
   gdy do końca budżetu skanu zostało więcej niż `ZAPAS_S`; pozostałe obrazy zostają nieocenione (ostrzeżenie);
4. wynik -> problem we wspólnym formacie (`alt_na_problem`): `zrodlo` "ai" albo "heurystyka",
   status zawsze "do_weryfikacji", `poziom_pewnosci` ze zgodności odpowiedzi (F15).

Włączanie modelu – parametry skanu (`parametry` w POST /skany) mają pierwszeństwo przed zmiennymi środowiskowymi:

| Parametr skanu      | Zmienna środowiskowa       | Domyślnie | Znaczenie                                      |
|---------------------|----------------------------|-----------|------------------------------------------------|
| `alt_model`         | AUDYTOR_AI_W_SKANIE        | false     | ocena modelem (bez niego same reguły, jak w CI)|
| `alt_max_obrazow`   | –                          | 20        | ile obrazów na podstronę może trafić do modelu |
| `alt_potwierdzenia` | –                          | 2         | dodatkowe zapytania, gdy model zgłasza problem |
| `alt_wizja`         | AUDYTOR_AI_WIZJA_W_SKANIE  | false     | opis obrazu modelem wizyjnym (`obraz_opis`)    |
| `alt_max_wizja`     | –                          | 10        | ile obrazów na podstronę może dostać opis      |

Backend modelu: zmienne AUDYTOR_AI_* (docs/ai-ocena-alt.md), model wizyjny: AUDYTOR_WIZJA_*
(docs/ai-wizja-fokus.md), cache ocen: AUDYTOR_AI_CACHE (`audytor.ai.cache`).

Odporność: błąd modelu nie tworzy problemu (obraz zostaje nieoceniony). Po `MAX_BLEDOW_MODELU` błędach z rzędu
(Ollama wyłączona, Tailscale nie działa) model jest wyłączany do końca skanu – reszta podstron idzie na samych
regułach, zamiast czekać na timeout przy każdym obrazie.
"""

from __future__ import annotations

import logging
import os
from contextlib import ExitStack
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from audytor.ai import WynikAlt, alt_na_problem, obrazy_z_migawki, ocen_alt, reguly
from audytor.ai.alt import NIEOCENIONE
from audytor.ai.cache import CacheOcen
from audytor.ai.obrazy import ObrazNaStronie

from . import KontekstPodstrony, KrokPodstrony

log = logging.getLogger(__name__)

DOMYSLNIE_MAX_OBRAZOW = 20
MAX_OBRAZOW = 200
DOMYSLNIE_POTWIERDZENIA = 2
MAX_POTWIERDZEN = 4
DOMYSLNIE_MAX_WIZJA = 10
MAX_WIZJA = 50
# Czas zostawiany innym krokom (fokus na stronie startowej ~60 s) i kolejnym podstronom.
ZAPAS_S = 90.0
MAX_BLEDOW_MODELU = 2

# Skany, w których model przestał odpowiadać – reszta ich podstron idzie na samych regułach.
_bez_modelu: set[int] = set()


def _bool(wartosc: Any, domyslnie: bool) -> bool:
    if wartosc is None:
        return domyslnie
    if isinstance(wartosc, str):
        return wartosc.strip().lower() in {"1", "true", "tak", "yes", "on"}
    return bool(wartosc)


def _int(wartosc: Any, domyslnie: int, najmniej: int, najwiecej: int) -> int:
    try:
        liczba = int(wartosc) if wartosc is not None else domyslnie
    except (TypeError, ValueError):
        liczba = domyslnie
    return max(najmniej, min(liczba, najwiecej))


@dataclass(frozen=True)
class OpcjeAlt:
    model: bool = False
    max_obrazow: int = DOMYSLNIE_MAX_OBRAZOW
    potwierdzenia: int = DOMYSLNIE_POTWIERDZENIA
    wizja: bool = False
    max_wizja: int = DOMYSLNIE_MAX_WIZJA

    @classmethod
    def z_parametrow(cls, parametry: dict[str, Any], env: dict[str, str] | None = None) -> OpcjeAlt:
        env = os.environ if env is None else env
        model = _bool(parametry.get("alt_model"), _bool(env.get("AUDYTOR_AI_W_SKANIE"), False))
        wizja = _bool(parametry.get("alt_wizja"), _bool(env.get("AUDYTOR_AI_WIZJA_W_SKANIE"), False))
        return cls(
            model=model,
            max_obrazow=_int(parametry.get("alt_max_obrazow"), DOMYSLNIE_MAX_OBRAZOW, 0, MAX_OBRAZOW),
            potwierdzenia=_int(parametry.get("alt_potwierdzenia"), DOMYSLNIE_POTWIERDZENIA, 0, MAX_POTWIERDZEN),
            wizja=model and wizja,             # opis obrazu bez modelu tekstowego nic nie daje
            max_wizja=_int(parametry.get("alt_max_wizja"), DOMYSLNIE_MAX_WIZJA, 0, MAX_WIZJA),
        )


@lru_cache(maxsize=1)
def _cache() -> CacheOcen:
    return CacheOcen.ze_srodowiska()


def _klient_ai():
    from audytor.ai import KlientOpenAI

    return KlientOpenAI()


def _klient_wizji():
    from audytor.wizja import KlientOpenAIWizja

    return KlientOpenAIWizja()


def potrzebuje_opisu(obraz: ObrazNaStronie) -> bool:
    """Czy opis obrazu może zmienić ocenę: niepusty alt (czy pasuje do obrazu?) albo pusty alt poza linkiem
    (dekoracja czy treść?). Pusty alt w linku rozstrzygają reguły po tekście linku."""
    if obraz.alt is None:
        return False
    return bool(obraz.alt.strip()) or not obraz.w_linku


def _kandydaci(obrazy: list[ObrazNaStronie]) -> tuple[list[ObrazNaStronie], int]:
    widziane: set[tuple[str | None, str, str]] = set()
    wynik, powtorki = [], 0
    for obraz in obrazy:
        if obraz.ukryty or obraz.alt is None:      # brak alt – axe-core (image-alt)
            continue
        k = (obraz.alt, obraz.src, obraz.tekst_linku or "")
        if k in widziane:
            powtorki += 1
            continue
        widziane.add(k)
        wynik.append(obraz)
    return wynik, powtorki


class _Wizja:
    """Opis obrazów modelem wizyjnym – strona otwierana raz na podstronę, dopiero gdy pierwszy obraz tego wymaga."""

    def __init__(self, ctx: KontekstPodstrony, stos: ExitStack, limit: int) -> None:
        self.ctx, self.stos, self.limit = ctx, stos, limit
        self.klient = None
        self.strona = None
        self.uzyte = 0
        self.wylaczona = limit <= 0
        self.powod: str | None = None

    def opis(self, obraz: ObrazNaStronie) -> str | None:
        if self.wylaczona or self.uzyte >= self.limit or not potrzebuje_opisu(obraz):
            return None
        from audytor.wizja import opisz_obraz, zrzut_elementu

        try:
            if self.klient is None:
                self.klient = _klient_wizji()
            if self.strona is None:
                self.strona = self.stos.enter_context(self.ctx.otworz(self.ctx.url)).page
        except Exception as exc:   # noqa: BLE001 – strona nie wstała: ocena idzie dalej bez opisów
            self.wylaczona, self.powod = True, f"opis obrazów wyłączony – {exc}"[:200]
            return None
        self.uzyte += 1
        obraz_png = zrzut_elementu(self.strona, obraz.selektor)
        opis = opisz_obraz(obraz_png, self.klient) if obraz_png else None
        return opis.do_promptu() if opis else None


def ocen_alty(ctx: KontekstPodstrony) -> None:
    """Ocena altów obrazów podstrony – problemy przez `ctx.dodaj_problemy()`."""
    if ctx.folder is None or not (ctx.folder / "dom.html").is_file():
        ctx.wynik.ostrzezenia.append("Ocena altów pominięta – brak migawki DOM podstrony")
        return
    opcje = OpcjeAlt.z_parametrow(ctx.parametry)
    klient = None
    if opcje.model and ctx.skan_id not in _bez_modelu:
        try:
            klient = _klient_ai()
        except Exception as exc:   # noqa: BLE001 – brak biblioteki openai, zły adres: same reguły
            _bez_modelu.add(ctx.skan_id)
            ctx.wynik.ostrzezenia.append(f"Ocena altów bez modelu – {exc}"[:500])

    kandydaci, powtorki = _kandydaci(obrazy_z_migawki(ctx.folder))
    cache = _cache()
    problemy = []
    do_modelu = nieocenione = bledy_z_rzedu = bledy = 0
    trafienia_przed = cache.trafienia

    with ExitStack() as stos:
        wizja = _Wizja(ctx, stos, opcje.max_wizja if opcje.wizja else 0)
        for obraz in kandydaci:
            wynik: WynikAlt | None = reguly(obraz.alt, obraz.w_linku, obraz.tekst_linku)
            if wynik is None:
                if klient is None or do_modelu >= opcje.max_obrazow or ctx.pozostalo_s() < ZAPAS_S:
                    nieocenione += 1
                    continue
                do_modelu += 1
                wynik = ocen_alt(obraz.alt, obraz.kontekst, obraz.src, obraz.w_linku, wizja.opis(obraz),
                                 tekst_linku=obraz.tekst_linku, klient=klient,
                                 potwierdzenia=opcje.potwierdzenia, cache=cache)
                if wynik.blad_modelu:
                    bledy += 1
                    bledy_z_rzedu += 1
                    nieocenione += 1
                    if bledy_z_rzedu >= MAX_BLEDOW_MODELU:
                        log.warning("Skan #%s: model nie odpowiada (%s) – dalej same reguły",
                                    ctx.skan_id, wynik.uzasadnienie)
                        _bez_modelu.add(ctx.skan_id)
                        klient = None
                    continue
                bledy_z_rzedu = 0
            if wynik.werdykt == NIEOCENIONE:
                nieocenione += 1
            elif (problem := alt_na_problem(wynik, ctx.url, obraz)) is not None:
                problemy.append(problem)

    ctx.dodaj_problemy(problemy)
    _ostrzezenia(ctx, opcje, nieocenione=nieocenione, bledy=bledy, powtorki=powtorki,
                 z_cache=cache.trafienia - trafienia_przed, wizja=wizja)


def _ostrzezenia(ctx: KontekstPodstrony, opcje: OpcjeAlt, *, nieocenione: int, bledy: int, powtorki: int,
                 z_cache: int, wizja: _Wizja) -> None:
    if nieocenione:
        if not opcje.model:
            powod = "model wyłączony – parametr alt_model"
        elif ctx.skan_id in _bez_modelu:
            powod = "model nie odpowiadał"
        else:
            powod = f"limit obrazów na podstronę: {opcje.max_obrazow} albo koniec czasu skanu"
        ctx.wynik.ostrzezenia.append(f"Ocena altów: nieocenione obrazy – {nieocenione} ({powod})")
    if bledy:
        ctx.wynik.ostrzezenia.append(f"Ocena altów: model nie odpowiedział – obrazy: {bledy}")
    if wizja.powod:
        ctx.wynik.ostrzezenia.append(f"Ocena altów: {wizja.powod}")
    log.info("Skan #%s, %s: alty – %d powtórek pominiętych, %d ocen z cache, %d opisów obrazów",
             ctx.skan_id, ctx.url, powtorki, z_cache, wizja.uzyte)


KROK = KrokPodstrony(nazwa="alt", funkcja=ocen_alty)
