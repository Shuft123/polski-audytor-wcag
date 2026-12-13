"""Zamiana oceny altu (`WynikAlt`) na wspólny format problemu (`Problem`, kontrakt danych 2.4)
i ocena całej migawki strony."""

from __future__ import annotations

import json
from pathlib import Path

from audytor import __version__
from audytor.wyniki import Problem, Status, Waga, WynikStrony, Zrodlo, teraz_utc

from .alt import KRYTERIUM, NIEOCENIONE, WERSJA_PROMPTU, WynikAlt, ocen_alt
from .klient import KlientLLM
from .obrazy import ObrazNaStronie, obrazy_z_migawki

REGULA_ALT = "ai-alt-tekst"
LINK_POMOCY_ALT = "https://www.w3.org/WAI/WCAG21/Understanding/non-text-content.html"

# Kategoria -> (opis problemu, wskazówka naprawy). Kategorie "ok" / "pusty_dekoracyjny" nie tworzą problemu.
OPISY = {
    "brak_atrybutu": ("Obraz nie ma atrybutu alt.",
                      'Dodaj alt opisujący treść obrazu albo alt="" dla obrazu dekoracyjnego.'),
    "nazwa_pliku": ("Tekst alternatywny to nazwa pliku.",
                    "Zastąp nazwę pliku krótkim opisem tego, co obraz przekazuje."),
    "zbyt_ogolny": ("Tekst alternatywny nie opisuje treści obrazu.",
                    "Opisz, co jest na obrazie i po co jest na stronie, zamiast ogólnego słowa."),
    "pusty_informacyjny": ("Obraz niosący informację ma pusty tekst alternatywny.",
                           "Obraz jest jedyną treścią linku/przycisku albo przekazuje informację – "
                           "alt powinien podać cel linku lub tę informację."),
    "wyglad_zamiast_funkcji": ("Tekst alternatywny opisuje wygląd ikony zamiast jej funkcji.",
                               "W linku/przycisku alt powinien mówić, dokąd prowadzi lub co robi "
                               "(np. „Szukaj” zamiast „Lupa”)."),
    "powtorzenie_kontekstu": ("Tekst alternatywny powtarza tekst obok obrazu.",
                              "Jeśli obraz nie dodaje nowej informacji, ustaw alt=\"\"; jeśli dodaje – opisz ją."),
    "niezgodny_z_obrazem": ("Tekst alternatywny nie pasuje do treści obrazu.",
                            "Popraw alt tak, by opisywał to, co faktycznie przedstawia obraz."),
    "niepewne": ("Nie udało się automatycznie ocenić tekstu alternatywnego.",
                 "Sprawdź ręcznie, czy alt przekazuje treść lub funkcję obrazu."),
}


def _waga(wynik: WynikAlt, obraz: ObrazNaStronie | None) -> str:
    jedyna_tresc_linku = obraz is not None and obraz.w_linku and obraz.tekst_linku == ""
    if wynik.werdykt == "blad" and jedyna_tresc_linku:
        return Waga.KRYTYCZNA.value      # link bez sensownej nazwy – czytnik nie powie, dokąd prowadzi
    if wynik.werdykt == "blad":
        return Waga.POWAZNA.value
    return Waga.UMIARKOWANA.value


def alt_na_problem(wynik: WynikAlt, url_podstrony: str, obraz: ObrazNaStronie | None = None,
                   selektor: str = "", fragment_html: str = "") -> Problem | None:
    """`WynikAlt` -> `Problem` albo None, gdy obraz jest w porządku (wtedy nie tworzymy problemu).

    Zasady z kontraktu (2.4): ocena modelu -> `zrodlo="ai"`, reguła -> `"heurystyka"`;
    status zawsze `do_weryfikacji` (wyniki AI nie są twardymi błędami); pewność obowiązkowa.
    Werdykt modułu („blad” / „do_weryfikacji”) przenosi się na `waga`.
    """
    if wynik.werdykt in ("ok", NIEOCENIONE):
        return None
    opis, wskazowka = OPISY.get(wynik.kategoria, OPISY["niepewne"])
    if obraz is not None:
        selektor, fragment_html = obraz.selektor, obraz.fragment_html
    return Problem(
        url_podstrony=url_podstrony,
        zrodlo=(Zrodlo.AI if wynik.zrodlo == "ai" else Zrodlo.HEURYSTYKA).value,
        regula=REGULA_ALT,
        kryteria_wcag=[wynik.kryterium or KRYTERIUM],
        poziom_wcag="A",
        status=Status.DO_WERYFIKACJI.value,
        waga=_waga(wynik, obraz),
        selektor=selektor,
        fragment_html=fragment_html,
        opis=opis,
        szczegoly=wskazowka,
        link_pomocy=LINK_POMOCY_ALT,
        poziom_pewnosci=wynik.pewnosc,
        uzasadnienie=wynik.uzasadnienie or None,
    )


def ocen_migawke(folder: str | Path, klient: KlientLLM | None = None, *, pomin_brak_alt: bool = True,
                 liczba_prob: int = 1, potwierdzenia: int = 0, postep=None) -> WynikStrony:
    """Ocena altów wszystkich obrazów z migawki -> `WynikStrony` (tylko problemy z F9).

    `pomin_brak_alt=True` – brak atrybutu alt zgłasza już axe-core (`image-alt`), więc go nie dublujemy.
    `postep(i, n, obraz)` – opcjonalna funkcja wywoływana przed każdym obrazem (pasek postępu w CLI).
    """
    folder = Path(folder)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    url = meta.get("final_url") or meta.get("requested_url") or ""
    obrazy = obrazy_z_migawki(folder)
    problemy: list[Problem] = []
    ostrzezenia: list[str] = []
    widziane: set[tuple[str | None, str, str]] = set()
    pominiete_powtorki = 0
    for i, obraz in enumerate(obrazy):
        if obraz.ukryty or (pomin_brak_alt and obraz.alt is None):
            continue
        # Ten sam obraz z tym samym altem w tym samym miejscu (np. karuzela, duplikat menu) – raz.
        klucz = (obraz.alt, obraz.src, obraz.tekst_linku or "")
        if klucz in widziane:
            pominiete_powtorki += 1
            continue
        widziane.add(klucz)
        if postep is not None:
            postep(i, len(obrazy), obraz)
        wynik = ocen_alt(obraz.alt, obraz.kontekst, obraz.src, obraz.w_linku,
                         tekst_linku=obraz.tekst_linku, klient=klient, liczba_prob=liczba_prob,
                         potwierdzenia=potwierdzenia)
        if (problem := alt_na_problem(wynik, url, obraz)) is not None:
            problemy.append(problem)
    if pominiete_powtorki:
        ostrzezenia.append(f"Pominięto {pominiete_powtorki} powtórzonych obrazów (ten sam src, alt i link).")
    if klient is None:
        ostrzezenia.append("Tryb „same reguły” – obrazy, których reguły nie rozstrzygają, nie zostały ocenione.")
    narzedzia = {"audytor": __version__, "ai-alt": WERSJA_PROMPTU}
    if klient is not None:
        narzedzia["model"] = klient.nazwa_modelu
    return WynikStrony(url=url, requested_url=meta.get("requested_url") or url, sprawdzono=teraz_utc(),
                       problemy=problemy, narzedzia=narzedzia, migawka=folder.name,
                       http_status=meta.get("http_status"), ostrzezenia=ostrzezenia)

