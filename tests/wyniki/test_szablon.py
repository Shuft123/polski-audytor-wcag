"""Grupowanie problemów z szablonu strony (audytor.wyniki.szablon, sprint 3) – bez przeglądarki."""

import json
from pathlib import Path

import pytest

from audytor.wyniki import Problem, WynikStrony
from audytor.wyniki.szablon import normalizuj_html, podsumuj_witryne

DATA = Path(__file__).parent / "data"
START = "https://gmina.pl/"


def _p(url, regula="image-alt", selektor="#logo > img", html='<img src="logo.png">', waga="krytyczna",
       status="blad", zrodlo="axe") -> Problem:
    return Problem(url_podstrony=url, zrodlo=zrodlo, regula=regula, kryteria_wcag=["1.1.1"], status=status,
                   selektor=selektor, fragment_html=html, waga=waga, poziom_wcag="A", opis=f"opis {regula}")


def _strona(url, problemy, blad=None) -> WynikStrony:
    return WynikStrony(url=url, requested_url=url, sprawdzono="2026-12-09T12:00:00+00:00", problemy=problemy,
                       blad=blad)


def _witryna(n: int, wspolne=True):
    strony = []
    for i in range(n):
        url = f"{START}s{i}"
        problemy = [_p(url, regula="link-name", selektor=f"#tresc > a:nth-child({i})", html=f"<a href='/x{i}'></a>",
                       waga="powazna")]
        if wspolne:
            problemy.append(_p(url))                                    # logo w nagłówku – na każdej stronie
        strony.append(_strona(url, problemy))
    return strony


def test_repeated_problem_becomes_one_template_group():
    s = podsumuj_witryne(_witryna(4)).to_dict()
    assert s["liczba_podstron"] == 4 and s["prog_stron"] == 2
    [grupa] = s["szablon"]
    assert (grupa["regula"], grupa["liczba_stron"], grupa["udzial"]) == ("image-alt", 4, 1.0)
    assert grupa["strony"] == [f"{START}s{i}" for i in range(4)]
    assert len(grupa["klucze"]) == 4
    assert s["problemy"] == {"razem": 8, "z_szablonu": 4, "unikalne": 4, "po_zgrupowaniu": 5}
    assert all(p["z_szablonu"] == 1 and p["unikalne"] == 1 for p in s["podstrony"])


def test_single_page_has_no_template():
    s = podsumuj_witryne(_witryna(1)).to_dict()
    assert s["szablon"] == [] and s["problemy"]["z_szablonu"] == 0


def test_threshold_is_share_of_pages():
    strony = _witryna(10, wspolne=False)
    for w in strony[:4]:                                   # logo bez altu tylko na 4 z 10 podstron
        w.problemy.append(_p(w.url))
    assert podsumuj_witryne(strony).grupy == []          # próg 50% = 5 podstron
    assert len(podsumuj_witryne(strony, udzial=0.4).grupy) == 1


def test_same_element_with_different_selector_grouped_by_html():
    """Stopka po treści o różnej długości: axe daje inny nth-child, ale to ten sam element."""
    strony = []
    for i in range(3):
        url = f"{START}s{i}"
        strony.append(_strona(url, [_p(url, regula="color-contrast", selektor=f"body > div:nth-child({5 + i}) > p",
                                       html="<p>© 2026   Urząd Gminy</p>" if i else "<p>© 2026 Urząd Gminy</p>",
                                       waga="powazna")]))
    [grupa] = podsumuj_witryne(strony).grupy
    assert grupa.liczba_stron == 3


def test_active_menu_item_is_still_the_same_element():
    assert normalizuj_html('<a class="menu-link active" aria-current="page" href="/a">A</a>') == \
        normalizuj_html('<a class="menu-link" href="/a">A</a>')
    assert normalizuj_html('<li class="current">x</li>') == "<li>x</li>"
    assert normalizuj_html('<a class="activeX" href="/a">A</a>') != normalizuj_html('<a href="/a">A</a>')


def test_different_rules_on_same_element_are_separate_groups():
    strony = _witryna(3)
    for w in strony:
        w.problemy.append(_p(w.url, regula="role-img-alt"))
    assert sorted(g.regula for g in podsumuj_witryne(strony).grupy) == ["image-alt", "role-img-alt"]


def test_group_takes_most_severe_weight_and_error_status():
    strony = [_strona(f"{START}s{i}", [_p(f"{START}s{i}", waga=w, status=st)])
              for i, (w, st) in enumerate([("drobna", "do_weryfikacji"), ("powazna", "blad"), ("drobna", "blad")])]
    [g] = podsumuj_witryne(strony).grupy
    assert (g.waga, g.status) == ("powazna", "blad")


def test_failed_pages_and_rejected_problems_ignored():
    strony = _witryna(3)
    strony.append(_strona(f"{START}blad", [], blad="Pominięto zgodnie z robots.txt"))
    strony[0].problemy.append(_p(strony[0].url, regula="label", status="odrzucony"))
    s = podsumuj_witryne(strony).to_dict()
    assert s["liczba_podstron"] == 3
    assert s["problemy"]["razem"] == 6


def test_groups_sorted_by_weight_then_pages():
    strony = _witryna(4)
    for w in strony:
        w.problemy.append(_p(w.url, regula="color-contrast", selektor="footer p", html="<p>stopka</p>", waga="drobna"))
    assert [g.regula for g in podsumuj_witryne(strony).grupy] == ["image-alt", "color-contrast"]


def test_heuristic_and_axe_with_same_rule_name_not_merged():
    strony = _witryna(3)
    for w in strony:
        w.problemy.append(_p(w.url, zrodlo="heurystyka", status="do_weryfikacji"))
    assert sorted(g.zrodlo for g in podsumuj_witryne(strony).grupy) == ["axe", "heurystyka"]


@pytest.fixture(scope="module")
def wasilkow():
    """Wyniki axe-core dla 5 migawek wasilkow.pl z tests/data/snapshots (axe uruchomiony offline – bez CSS
    strony, więc część problemów kontrastu różni się od skanu na żywo)."""
    dane = json.loads((DATA / "wasilkow_axe_5_podstron.json").read_text(encoding="utf-8"))
    return [_strona(url, [_p(url, regula=r, selektor=sel, html=html, status=st, waga=w)
                          for r, sel, html, st, w in problemy])
            for url, problemy in dane.items()]


def test_real_site_template_elements(wasilkow):
    s = podsumuj_witryne(wasilkow).to_dict()
    assert s["liczba_podstron"] == 5 and s["prog_stron"] == 3
    grupy = {(g["regula"], g["selektor"]): g["liczba_stron"] for g in s["szablon"]}
    # logo YouTube w stopce bez altu i bez nazwy linku – na każdej podstronie
    assert grupy[("image-alt", ".YouTubeLogo > img")] == 5
    assert grupy[("link-name", ".YouTubeLogo")] == 5
    # „© 2026. Urząd Miejski w Wasilkowie…” w stopce
    assert grupy[("color-contrast", ".component-content > p")] == 5
    assert s["szablon"][0]["waga"] == "krytyczna"
    # strona logowania to prawie sam szablon – zostaje 1 problem własny
    logowanie = next(p for p in s["podstrony"] if p["url"].endswith("/login"))
    assert (logowanie["problemy"], logowanie["unikalne"]) == (6, 1)
