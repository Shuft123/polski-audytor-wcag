"""Wybór podstron i elementów do testu fokusu (F8, sprint 3) – bez przeglądarki."""

from pathlib import Path

import pytest

from audytor.fokus.witryna import ILE_TEGO_SAMEGO, PLIK_STANU, StanWitryny, podobienstwo, podpis_szablonu

MIGAWKI = Path(__file__).parents[1] / "data" / "snapshots"


def podpis(nazwa):
    return podpis_szablonu((MIGAWKI / nazwa / "dom.html").read_text(encoding="utf-8"))


def test_content_and_entry_numbers_do_not_change_the_template():
    a = podpis_szablonu('<main><article class="wpis post-1201"><a class="link" href="/a">A</a></article></main>')
    b = podpis_szablonu('<main><article class="post-77 wpis"><a class="link" href="/b">B</a><a class="link">C</a>'
                        "</article></main>")
    assert podobienstwo(a, b) == 1.0
    assert podpis_szablonu('<input type="checkbox">') != podpis_szablonu('<input type="text">')


@pytest.mark.parametrize("strona, ten_sam", [
    ("wasilkow-pl_galeria-cerkiew", True),              # też artykuł w systemie CMS
    ("wasilkow-pl", False),
    ("wasilkow-pl_formularz-logowania", False),
    ("wasilkow-pl_formularz-wyszukiwania", False),
])
def test_templates_of_a_real_site(strona, ten_sam):
    stan = StanWitryny()
    stan.dodaj_strone("https://www.wasilkow.pl/deklaracja", podpis("wasilkow-pl_deklaracja"))
    assert (stan.podobna(podpis(strona)) is not None) is ten_sam


def test_element_kind_is_known_after_the_same_verdicts():
    stan = StanWitryny()
    for i in range(ILE_TEGO_SAMEGO):
        assert not stan.zna(f"miniatura-{i}", "miniatura")
        stan.dodaj_element(f"miniatura-{i}", "miniatura", "ok")
    assert stan.zna("miniatura-99", "miniatura")
    stan.dodaj_element("miniatura-x", "miniatura", "brak")     # jeden inny werdykt: znów sprawdzamy każdą
    assert not stan.zna("miniatura-100", "miniatura")


def test_state_survives_between_batches_and_retries(tmp_path):
    stan = StanWitryny()
    stan.dodaj_element("menu", "link", "ok")
    stan.dodaj_strone("https://a.pl/", {"div.start"})
    stan.dodaj_element("pole", "input", "brak")
    stan.dodaj_strone("https://a.pl/formularz", {"form.pole"})
    stan.zapisz(tmp_path)

    nowa_paczka = StanWitryny.wczytaj(tmp_path)
    assert nowa_paczka.zna("menu", "?") and nowa_paczka.zna("pole", "?")
    assert nowa_paczka.podobna({"form.pole"}) == ("https://a.pl/formularz", 1.0)

    # Ponowiona paczka bada formularz jeszcze raz – nie może uznać go za już zbadany.
    ponowienie = StanWitryny.wczytaj(tmp_path, bez_url="https://a.pl/formularz")
    assert ponowienie.zna("menu", "?") and not ponowienie.zna("pole", "?")
    assert ponowienie.podobna({"form.pole"}) is None


def test_broken_state_file_is_ignored(tmp_path):
    (tmp_path / PLIK_STANU).write_text("{zepsuty", encoding="utf-8")
    assert StanWitryny.wczytaj(tmp_path).strony == []
