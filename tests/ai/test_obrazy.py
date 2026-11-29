"""Wyciąganie obrazów z migawki (F9) i zamiana ocen na wspólny format wyniku."""

from pathlib import Path

from audytor.ai import alt_na_problem, ocen_alt, ocen_migawke, obrazy_z_migawki, wyciagnij_obrazy
from audytor.ai.alt import WynikAlt
from audytor.wyniki import WynikStrony, zapisz_wynik, wczytaj_wynik

MIGAWKI = Path(__file__).parents[1] / "data" / "snapshots"

HTML = """<!doctype html><html><body>
<header id="naglowek"><a href="/"><img src="logo.png" alt="Gmina Testowa – strona główna"></a></header>
<main>
  <p>Nowy budynek przedszkola <img src="p1.jpg" alt="zdjęcie"></p>
  <a href="/aktualnosci"><img src="ikona.svg" alt=""> Aktualności</a>
  <a href="/kontakt" aria-label="Napisz do nas"><img src="koperta.svg" alt=""></a>
  <a href="/galeria"><img src="g.jpg" alt=""></a>
  <button><img src="lupa.svg" alt="Lupa"></button>
  <figure><img src="wykres.png" alt="Wykres"><figcaption>Liczba mieszkańców 2015–2025</figcaption></figure>
  <img src="brak.jpg">
  <img src="ozdoba.png" alt="" aria-hidden="true">
  <input type="image" src="szukaj.png" alt="Szukaj">
  <script>var x = '<img src="nie.png">';</script>
</main></body></html>"""


def _po_src(obrazy):
    return {o.src: o for o in obrazy}


def test_wyciaga_alt_i_link():
    o = _po_src(wyciagnij_obrazy(HTML))
    assert set(o) == {"logo.png", "p1.jpg", "ikona.svg", "koperta.svg", "g.jpg", "lupa.svg", "wykres.png",
                      "brak.jpg", "ozdoba.png", "szukaj.png"}
    assert o["brak.jpg"].alt is None and o["g.jpg"].alt == ""
    assert o["logo.png"].w_linku and o["logo.png"].selektor == "#naglowek > a > img"
    assert not o["p1.jpg"].w_linku and o["p1.jpg"].tekst_linku is None
    assert o["ikona.svg"].tekst_linku == "Aktualności"
    assert o["koperta.svg"].tekst_linku == "Napisz do nas"
    assert o["g.jpg"].tekst_linku == ""
    assert o["lupa.svg"].w_linku          # przycisk też się liczy
    assert o["szukaj.png"].w_linku and o["szukaj.png"].alt == "Szukaj"
    assert o["ozdoba.png"].ukryty


def test_kontekst_podpis_figure_i_blok():
    o = _po_src(wyciagnij_obrazy(HTML))
    assert o["wykres.png"].kontekst == "Liczba mieszkańców 2015–2025"
    assert o["p1.jpg"].kontekst.startswith("Nowy budynek przedszkola")


def test_fragment_html():
    o = _po_src(wyciagnij_obrazy(HTML))
    assert o["p1.jpg"].fragment_html == '<img src="p1.jpg" alt="zdjęcie">'


def test_reguly_na_obrazach_z_html():
    o = _po_src(wyciagnij_obrazy(HTML))
    ocena = {src: ocen_alt(x.alt, x.kontekst, x.src, x.w_linku, tekst_linku=x.tekst_linku).kategoria
             for src, x in o.items()}
    assert ocena["ikona.svg"] == "pusty_dekoracyjny"
    assert ocena["koperta.svg"] == "pusty_dekoracyjny"     # nazwa z aria-label
    assert ocena["g.jpg"] == "pusty_informacyjny"          # link bez żadnej nazwy
    assert ocena["p1.jpg"] == "zbyt_ogolny"


def test_problem_z_reguly_to_heurystyka():
    obraz = _po_src(wyciagnij_obrazy(HTML))["g.jpg"]
    w = ocen_alt(obraz.alt, w_linku=True, tekst_linku=obraz.tekst_linku)
    p = alt_na_problem(w, "https://gmina-testowa.pl/", obraz)
    assert (p.zrodlo, p.regula, p.status, p.waga) == ("heurystyka", "ai-alt-tekst", "do_weryfikacji", "krytyczna")
    assert p.kryteria_wcag == ["1.1.1"] and p.poziom_wcag == "A" and p.selektor == obraz.selektor


def test_problem_z_modelu_to_ai_i_nigdy_blad():
    w = WynikAlt("blad", "zbyt_ogolny", 0.9, "Ogólnikowy.", "ai", model="bielik")
    p = alt_na_problem(w, "https://gmina-testowa.pl/", selektor="img", fragment_html="<img>")
    assert (p.zrodlo, p.status, p.waga, p.poziom_pewnosci, p.uzasadnienie) == (
        "ai", "do_weryfikacji", "powazna", 0.9, "Ogólnikowy.")


def test_waga_krytyczna_tylko_gdy_obraz_jest_jedyna_nazwa_linku():
    o = _po_src(wyciagnij_obrazy(HTML))
    blad_ai = WynikAlt("blad", "pusty_informacyjny", 1.0, "", "ai")
    assert alt_na_problem(blad_ai, "u", o["g.jpg"]).waga == "krytyczna"       # link bez nazwy
    assert alt_na_problem(blad_ai, "u", o["p1.jpg"]).waga == "powazna"        # obraz poza linkiem


def test_ok_i_nieocenione_nie_tworza_problemu():
    assert alt_na_problem(WynikAlt("ok", "ok", 1.0, "", "ai"), "u") is None
    assert alt_na_problem(WynikAlt("nieocenione", "nieocenione", 0.0, "", "regula"), "u") is None


def test_migawka_wasilkow_same_reguly(tmp_path):
    wynik = ocen_migawke(MIGAWKI / "wasilkow-pl", klient=None)
    assert wynik.url == "https://www.wasilkow.pl/" and wynik.migawka == "wasilkow-pl"
    assert wynik.problemy and all(p.zrodlo == "heurystyka" for p in wynik.problemy)
    assert any("Wasilków-029.jpg" in p.fragment_html for p in wynik.problemy)
    assert not any("alt=" not in p.fragment_html for p in wynik.problemy)   # brak alt zgłasza axe
    assert len({p.id for p in wynik.problemy}) == len(wynik.problemy)      # selektory unikalne
    # wynik zapisuje się i wczytuje we wspólnym formacie
    assert isinstance(wczytaj_wynik(zapisz_wynik(wynik, tmp_path)), WynikStrony)


def test_selektory_unikalne_we_wszystkich_migawkach():
    for folder in MIGAWKI.iterdir():
        if (folder / "dom.html").is_file():
            selektory = [o.selektor for o in obrazy_z_migawki(folder)]
            assert len(set(selektory)) == len(selektory), folder.name
