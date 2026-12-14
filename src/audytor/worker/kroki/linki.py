"""Krok: ocena celu linków (osoba 3, F10, WCAG 2.4.4) – sprint 3.

Linki z migawki (`dom.html`), bez ponownego wczytania strony. Reguły rozstrzygają większość (nazwy plików,
same symbole, adresy URL, ogólne nazwy bez kontekstu); model dostaje tylko linki o ogólnej nazwie
(„Więcej”, „Sprawdź”) z kontekstem – czy kontekst wyjaśnia cel. Moduł: `audytor.ai.linki`.

Pomijane: linki bez nazwy (axe-core `link-name`), linki ukryte (`aria-hidden`), linki, których nazwa pochodzi
tylko z altu obrazu (ocenia je krok `alt`, F9), powtórzenia (ta sama nazwa, adres i kontekst).

Parametry skanu (jak w kroku `alt`, ten sam przełącznik modelu i ten sam cache):

| Parametr skanu       | Domyślnie                     | Znaczenie                                     |
|----------------------|-------------------------------|-----------------------------------------------|
| `linki_model`        | `alt_model` / AUDYTOR_AI_W_SKANIE | ocena modelem ogólnych linków             |
| `linki_max`          | 20                            | ile linków na podstronę może trafić do modelu |
| `alt_potwierdzenia`  | 2                             | dodatkowe zapytania przy zgłoszonym problemie |

Model, który przestał odpowiadać w kroku `alt`, jest pomijany także tutaj (ten sam skan).
"""

from __future__ import annotations

import logging

from audytor.ai.linki import NIEOCENIONE, link_na_problem, linki_z_migawki, ocen_link, reguly_linku

from . import KontekstPodstrony, KrokPodstrony
from . import alt as krok_alt

log = logging.getLogger(__name__)

DOMYSLNIE_MAX_LINKOW = 20
MAX_LINKOW = 200


def ocen_linki(ctx: KontekstPodstrony) -> None:
    """Ocena celu linków podstrony – problemy przez `ctx.dodaj_problemy()`."""
    if ctx.folder is None or not (ctx.folder / "dom.html").is_file():
        ctx.wynik.ostrzezenia.append("Ocena linków pominięta – brak migawki DOM podstrony")
        return
    p = ctx.parametry
    opcje_alt = krok_alt.OpcjeAlt.z_parametrow(p)
    model = krok_alt._bool(p.get("linki_model"), opcje_alt.model)    # alt_model / AUDYTOR_AI_W_SKANIE
    limit = krok_alt._int(p.get("linki_max"), DOMYSLNIE_MAX_LINKOW, 0, MAX_LINKOW)

    klient = None
    if model and ctx.skan_id not in krok_alt._bez_modelu:
        try:
            klient = krok_alt._klient_ai()
        except Exception as exc:   # noqa: BLE001
            krok_alt._bez_modelu.add(ctx.skan_id)
            ctx.wynik.ostrzezenia.append(f"Ocena linków bez modelu – {exc}"[:500])

    cache = krok_alt._cache()
    widziane: set[tuple[str, str, str]] = set()
    problemy = []
    do_modelu = nieocenione = bledy = bledy_z_rzedu = 0
    for link in linki_z_migawki(ctx.folder):
        if link.ukryty or link.nazwa_z_obrazu or not link.nazwa.strip():
            continue
        k = (link.nazwa, link.href, link.kontekst)
        if k in widziane:
            continue
        widziane.add(k)
        wynik = reguly_linku(link.nazwa, link.kontekst, link.naglowek)
        if wynik is None:
            if klient is None:
                nieocenione += 1
                continue
            tylko_cache = do_modelu >= limit or ctx.pozostalo_s() < krok_alt.ZAPAS_S   # limit = zapytania do modelu
            wynik = ocen_link(link.nazwa, link.kontekst, link.naglowek, link.href, klient=klient,
                              potwierdzenia=opcje_alt.potwierdzenia, cache=cache, tylko_cache=tylko_cache)
            if wynik is None:
                nieocenione += 1
                continue
            if not wynik.z_cache:
                do_modelu += 1
            if wynik.blad_modelu:
                bledy += 1
                bledy_z_rzedu += 1
                nieocenione += 1
                if bledy_z_rzedu >= krok_alt.MAX_BLEDOW_MODELU:
                    krok_alt._bez_modelu.add(ctx.skan_id)
                    klient = None
                continue
            bledy_z_rzedu = 0
        if wynik.werdykt == NIEOCENIONE:
            nieocenione += 1
        elif (problem := link_na_problem(wynik, ctx.url, link)) is not None:
            problemy.append(problem)

    ctx.dodaj_problemy(problemy)
    if nieocenione:
        powod = ("model wyłączony – parametr linki_model" if not model
                 else "model nie odpowiadał" if ctx.skan_id in krok_alt._bez_modelu
                 else f"limit linków na podstronę: {limit} albo koniec czasu skanu")
        ctx.wynik.ostrzezenia.append(f"Ocena linków: nieocenione linki o ogólnej nazwie – {nieocenione} ({powod})")
    if bledy:
        ctx.wynik.ostrzezenia.append(f"Ocena linków: model nie odpowiedział – linki: {bledy}")


KROK = KrokPodstrony(nazwa="linki", funkcja=ocen_linki)
