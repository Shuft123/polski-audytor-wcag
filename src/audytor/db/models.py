"""Model danych (F7): skan -> podstrona -> problem (+ fokus, deklaracja). Diagram ERD: docs/model-danych.md.

Modele są przenośne między PostgreSQL (docelowo, docker-compose osoby 6) i SQLite (testy, praca
lokalna): wartości wyliczeniowe trzymamy jako tekst z ograniczeniem CHECK, listy jako JSON.
Migracje (Alembic) dodajemy razem z osobą 6 – do tego czasu tabele tworzy `utworz_tabele()`.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from audytor.wyniki import Status, Waga, Zrodlo


class StatusSkanu(StrEnum):
    """Stan skanu w kolejce (F4)."""

    OCZEKUJE = "oczekuje"
    W_TRAKCIE = "w_trakcie"
    ZAKONCZONY = "zakonczony"
    BLAD = "blad"


class StatusPodstrony(StrEnum):
    """Stan podstrony w skanie (F4, migracja 0003).

    oczekuje  – adres odkryty (crawler / lista podstron), czeka na paczkę skanu,
    w_trakcie – paczka właśnie ją sprawdza,
    gotowa    – sprawdzona: wyniki axe i kroków zapisane,
    blad      – nie udało się jej sprawdzić; powód w `podstrona.blad`.
    """

    OCZEKUJE = "oczekuje"
    W_TRAKCIE = "w_trakcie"
    GOTOWA = "gotowa"
    BLAD = "blad"


def _enum(klasa: type[StrEnum], nazwa: str) -> Enum:
    # Zapisujemy wartości ("blad"), a nie nazwy (BLAD); bez natywnego typu ENUM w PostgreSQL,
    # żeby dodanie nowej wartości nie wymagało ALTER TYPE.
    return Enum(
        klasa,
        name=nazwa,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda k: [e.value for e in k],
        validate_strings=True,
    )


# W PostgreSQL JSONB (da się po nim szukać i indeksować, np. problemy wg kryterium WCAG), w SQLite JSON.
_JSON = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: _JSON, list[str]: _JSON, list[dict[str, Any]]: _JSON}


class Skan(Base):
    """Jedno zlecenie skanu witryny (z API, kolejki albo wiersza poleceń)."""

    __tablename__ = "skan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url_startowy: Mapped[str] = mapped_column(String(2048))
    status: Mapped[StatusSkanu] = mapped_column(_enum(StatusSkanu, "status_skanu"), default=StatusSkanu.OCZEKUJE)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rozpoczeto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    zakonczono: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opis_bledu: Mapped[str | None] = mapped_column(Text)
    parametry: Mapped[dict[str, Any]] = mapped_column(default=dict)   # limity, opcje crawlera itd.
    # Migracja 0003 (sprint 3):
    dokumenty: Mapped[list[str]] = mapped_column(                # linki do PDF/DOC… znalezione w witrynie
        default=list, server_default=text("'[]'")
    )
    odkrywanie: Mapped[dict[str, Any] | None] = mapped_column()  # podsumowanie crawlowania (crawl.json bez stron)
    # Chwila ostatniego zapytania do witryny – limit tempa między zadaniami kolejki (crawler.tempo.RateLimiter).
    ostatnie_zapytanie: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Migracja 0004 (sprint 3): podsumowanie witryny (grupy szablonu, F7) policzone raz na końcu skanu.
    podsumowanie: Mapped[dict[str, Any] | None] = mapped_column()

    podstrony: Mapped[list[Podstrona]] = relationship(
        back_populates="skan", cascade="all, delete-orphan", order_by="Podstrona.id"
    )
    # Deklaracja dostępności dotyczy całej witryny, więc jest jedna na skan (F17/F18, migracja 0002).
    deklaracja: Mapped[WynikDeklaracji | None] = relationship(
        back_populates="skan", cascade="all, delete-orphan", uselist=False
    )

    def __repr__(self) -> str:
        return f"<Skan #{self.id} {self.url_startowy} {self.status}>"


class Podstrona(Base):
    """Jedna podstrona w ramach skanu – odkryta (status oczekuje) albo już sprawdzona."""

    __tablename__ = "podstrona"
    __table_args__ = (
        UniqueConstraint("skan_id", "url", name="uq_podstrona_skan_url"),
        Index("ix_podstrona_skan_status", "skan_id", "status"),     # kolejka: „następne oczekujące tego skanu”
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    skan_id: Mapped[int] = mapped_column(ForeignKey("skan.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(2048))              # final_url
    requested_url: Mapped[str] = mapped_column(String(2048))
    http_status: Mapped[int | None]
    sprawdzono: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # None = jeszcze nie sprawdzona
    migawka: Mapped[str | None] = mapped_column(String(255))    # folder migawki (dom.html, zrzut, meta.json)
    narzedzia: Mapped[dict[str, Any]] = mapped_column(default=dict)
    ostrzezenia: Mapped[list[str]] = mapped_column(default=list)
    blad: Mapped[str | None] = mapped_column(Text)              # podstrona NIE sprawdzona – powód (migracja 0002)
    # Migracja 0003 (sprint 3):
    status: Mapped[StatusPodstrony] = mapped_column(
        _enum(StatusPodstrony, "status_podstrony"), default=StatusPodstrony.GOTOWA, server_default="gotowa"
    )
    glebokosc: Mapped[int | None]                               # odkrywanie: 0 = strona startowa
    znaleziono_na: Mapped[str | None] = mapped_column(String(2048))   # odkrywanie: strona z linkiem

    skan: Mapped[Skan] = relationship(back_populates="podstrony")
    problemy: Mapped[list[Problem]] = relationship(
        back_populates="podstrona", cascade="all, delete-orphan", order_by="Problem.id"
    )
    fokus: Mapped[WynikFokusu | None] = relationship(
        back_populates="podstrona", cascade="all, delete-orphan", uselist=False
    )

    def __repr__(self) -> str:
        return f"<Podstrona #{self.id} {self.url}>"


class Problem(Base):
    """Jeden wykryty problem – te same pola co `audytor.wyniki.Problem` (kontrakt, sekcja 2)."""

    __tablename__ = "problem"
    __table_args__ = (UniqueConstraint("podstrona_id", "klucz", name="uq_problem_podstrona_klucz"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    podstrona_id: Mapped[int] = mapped_column(ForeignKey("podstrona.id", ondelete="CASCADE"), index=True)
    klucz: Mapped[str] = mapped_column(String(32), index=True)  # stały id z formatu wyniku (ten sam między skanami)
    zrodlo: Mapped[Zrodlo] = mapped_column(_enum(Zrodlo, "zrodlo_problemu"))
    regula: Mapped[str] = mapped_column(String(100), index=True)
    kryteria_wcag: Mapped[list[str]] = mapped_column(default=list)
    poziom_wcag: Mapped[str | None] = mapped_column(String(3))
    status: Mapped[Status] = mapped_column(_enum(Status, "status_problemu"), index=True)
    waga: Mapped[Waga | None] = mapped_column(_enum(Waga, "waga_problemu"))
    selektor: Mapped[str] = mapped_column(Text, default="")
    fragment_html: Mapped[str] = mapped_column(Text, default="")
    opis: Mapped[str] = mapped_column(Text, default="")
    szczegoly: Mapped[str] = mapped_column(Text, default="")
    link_pomocy: Mapped[str | None] = mapped_column(String(2048))
    poziom_pewnosci: Mapped[float | None] = mapped_column(Float)
    uzasadnienie: Mapped[str | None] = mapped_column(Text)
    wykryto: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    podstrona: Mapped[Podstrona] = relationship(back_populates="problemy")

    def __repr__(self) -> str:
        return f"<Problem #{self.id} {self.zrodlo}:{self.regula} {self.status}>"


class WynikFokusu(Base):
    """Pełny wynik testu fokusu jednej podstrony (F8, osoba 4) – `WynikFokusu.to_dict()` z audytor.fokus.

    Problemy wykryte przez test (fokus niewidoczny, słabo widoczny, zgubiony, pułapka) trafiają do tabeli
    `problem` ze źródłem "heurystyka"; tu zostaje to, czego nie da się zapisać jako problem: kroki Tab,
    podsumowanie i powód zakończenia – potrzebne do mapy fokusu w raporcie.
    """

    __tablename__ = "wynik_fokusu"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    podstrona_id: Mapped[int] = mapped_column(
        ForeignKey("podstrona.id", ondelete="CASCADE"), unique=True, index=True
    )
    sprawdzono: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    zakonczenie: Mapped[str] = mapped_column(Text, default="")        # dlaczego przestano naciskać Tab
    limit_krokow: Mapped[int | None]
    podsumowanie: Mapped[dict[str, Any]] = mapped_column(default=dict)  # liczby kroków wg werdyktu
    kroki: Mapped[list[dict[str, Any]]] = mapped_column(default=list)
    ostrzezenia: Mapped[list[str]] = mapped_column(default=list)
    mapa: Mapped[str | None] = mapped_column(String(255))     # plik mapy fokusu w folderze migawki

    podstrona: Mapped[Podstrona] = relationship(back_populates="fokus")

    def __repr__(self) -> str:
        return f"<WynikFokusu #{self.id} podstrona #{self.podstrona_id}>"


class WynikDeklaracji(Base):
    """Wynik wyszukania (F17) i walidacji (F18) deklaracji dostępności witryny – osoba 5.

    Pola odpowiadają `DeclarationResult.to_dict()` z audytor.deklaracja. `walidacja` to miejsce na wynik
    walidatora v1 (sekcje B i C checklisty) – jego format ustala osoba 5.
    """

    __tablename__ = "wynik_deklaracji"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    skan_id: Mapped[int] = mapped_column(ForeignKey("skan.id", ondelete="CASCADE"), unique=True, index=True)
    sprawdzono: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    znaleziono: Mapped[bool] = mapped_column(Boolean)
    url_deklaracji: Mapped[str | None] = mapped_column(String(2048))
    metoda: Mapped[str] = mapped_column(String(30))           # link | meta | typowy_adres | brak
    status: Mapped[str] = mapped_column(String(30))           # zweryfikowana | bez_a11y | niezweryfikowana | brak
    pewnosc: Mapped[float] = mapped_column(Float)
    zweryfikowano: Mapped[bool] = mapped_column(Boolean)
    identyfikatory_a11y: Mapped[list[str]] = mapped_column(default=list)
    brakujace_identyfikatory: Mapped[list[str]] = mapped_column(default=list)
    kandydaci: Mapped[list[dict[str, Any]]] = mapped_column(default=list)
    ostrzezenia: Mapped[list[str]] = mapped_column(default=list)
    walidacja: Mapped[dict[str, Any] | None] = mapped_column()   # F18 v1 – format ustala osoba 5

    skan: Mapped[Skan] = relationship(back_populates="deklaracja")

    def __repr__(self) -> str:
        return f"<WynikDeklaracji #{self.id} skan #{self.skan_id} {self.status}>"
