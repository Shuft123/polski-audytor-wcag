"""Migracja 0003 na SQLite: statusy istniejących podstron, nowe kolumny, downgrade (PostgreSQL – w CI)."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def baza(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migracje.db'}"
    monkeypatch.setenv("AUDYTOR_DB_URL", url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg, create_engine(url)


def _dane_z_0002(c) -> None:
    c.execute(text("INSERT INTO skan (url_startowy, status, utworzono, parametry) "
                   "VALUES ('https://p.pl/', 'zakonczony', '2026-12-01', '{}')"))
    c.execute(text("INSERT INTO podstrona (skan_id, url, requested_url, sprawdzono, narzedzia, ostrzezenia, blad) "
                   "VALUES (1, 'https://p.pl/', 'https://p.pl/', '2026-12-01', '{}', '[]', NULL), "
                   "(1, 'https://p.pl/x', 'https://p.pl/x', '2026-12-01', '{}', '[]', 'robots.txt')"))


def test_existing_pages_get_status_from_error_field(baza):
    cfg, engine = baza
    command.upgrade(cfg, "0002")
    with engine.begin() as c:
        _dane_z_0002(c)
    command.upgrade(cfg, "head")
    with engine.connect() as c:
        assert c.execute(text("SELECT url, status FROM podstrona ORDER BY url")).all() == [
            ("https://p.pl/", "gotowa"), ("https://p.pl/x", "blad")]
        assert c.execute(text("SELECT dokumenty FROM skan")).scalar() == "[]"


def test_new_columns_and_status_check(baza):
    cfg, engine = baza
    command.upgrade(cfg, "head")
    kolumny = {k["name"] for k in inspect(engine).get_columns("podstrona")}
    assert {"status", "glebokosc", "znaleziono_na"} <= kolumny
    assert {"dokumenty", "odkrywanie", "ostatnie_zapytanie"} <= {k["name"] for k in inspect(engine).get_columns("skan")}
    with engine.begin() as c:
        _dane_z_0002(c)
        # odkryta, jeszcze nie sprawdzona – bez daty sprawdzenia
        c.execute(text("INSERT INTO podstrona (skan_id, url, requested_url, narzedzia, ostrzezenia, status) "
                       "VALUES (1, 'https://p.pl/y', 'https://p.pl/y', '{}', '[]', 'oczekuje')"))
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("INSERT INTO podstrona (skan_id, url, requested_url, narzedzia, ostrzezenia, status) "
                       "VALUES (1, 'https://p.pl/z', 'https://p.pl/z', '{}', '[]', 'gotowe')"))


def test_downgrade_removes_pending_pages_and_columns(baza):
    cfg, engine = baza
    command.upgrade(cfg, "head")
    with engine.begin() as c:
        _dane_z_0002(c)
        c.execute(text("INSERT INTO podstrona (skan_id, url, requested_url, narzedzia, ostrzezenia, status) "
                       "VALUES (1, 'https://p.pl/y', 'https://p.pl/y', '{}', '[]', 'oczekuje')"))
    command.downgrade(cfg, "0002")
    assert "status" not in {k["name"] for k in inspect(engine).get_columns("podstrona")}
    with engine.connect() as c:
        assert c.execute(text("SELECT url FROM podstrona ORDER BY url")).scalars().all() == [
            "https://p.pl/", "https://p.pl/x"]
    command.upgrade(cfg, "head")
