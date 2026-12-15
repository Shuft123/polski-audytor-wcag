# Backend: API, worker, docker-compose, CI

Osoba 6, sprint 1 (F21 – szkielet API, F28 – repozytorium, CI, docker-compose). Szkielet łączy moduły
kolegów w jedną usługę: crawler (osoba 1) i axe-core (osoba 2) uruchamia worker, wyniki trafiają do bazy
w modelu danych v1 (osoba 2), a API je udostępnia w formacie z [kontraktu](kontrakt-danych.md).

## Architektura

```mermaid
flowchart LR
    K[Klient<br/>curl / Swagger / dashboard] -- "POST /skany" --> API[API<br/>FastAPI]
    API -- "skan: oczekuje" --> DB[(PostgreSQL)]
    API -- "zadanie audytor.skanuj_strone(id)" --> R[(Redis)]
    R --> W[Worker Celery]
    W -- "render + axe-core<br/>(audytor.skan.skanuj_strone)" --> S[Strona WWW]
    W -- "podstrona + problemy,<br/>status: zakonczony / blad" --> DB
    W -- "migawka + wynik.json" --> V[/wolumen wyniki/]
    K -- "GET /skany/{id}, /wyniki" --> API
```

Stan skanu jest w tabeli `skan` (nie w Celery): `oczekuje` → `w_trakcie` → `zakonczony` albo `blad`
(z `opis_bledu`). Dwa tryby (pole `tryb` w `POST /skany`):

- **`lista`** (domyślny, sprint 2) – strona startowa + podane `podstrony`, cały skan w jednym zadaniu
  `audytor.skanuj_strone` (`src/audytor/worker/zadania.py`);
- **`witryna`** (sprint 3) – crawler sam odkrywa podstrony, a skan idzie łańcuchem zadań z ponawianiem:
  `odkryj_podstrony` → `skanuj_paczke` (po 5 podstron) → … → `zakoncz_skan` (`src/audytor/worker/kolejka.py`,
  opis w [kolejka.md](kolejka.md)). API wysyła zawsze `audytor.skanuj_strone`, a worker przekazuje skan witryny
  do łańcucha.

Od sprintu 2 worker po podstronach sprawdza też **deklarację dostępności** witryny (wyszukanie F17 + walidator F18 v1)
i zapisuje wynik w tabeli `wynik_deklaracji` – opis: [deklaracja.md](deklaracja.md#deklaracja-w-przebiegu-skanu-sprint-2).
Błąd tego kroku nie zmienia statusu skanu. Wyłączenie: `"parametry": {"deklaracja": false}`.

## Endpointy

Pełny opis z przykładami: http://localhost:8000/docs (Swagger) albo `/openapi.json`.

| Metoda i ścieżka | Odpowiedź | Opis |
|---|---|---|
| `GET /health` | 200 / 503 | `{"status", "wersja", "baza", "kolejka"}`. 503, gdy baza lub Redis nie działa albo brak tabel (wtedy `baza` podpowiada `alembic upgrade head`). |
| `POST /skany` | 202 | Body: `{"url": "https://...", "tryb": "lista", "podstrony": [...], "max_podstron": 20, "glebokosc": 2, "pomin_kroki": [], "parametry": {}}` – wszystko poza `url` opcjonalne. `tryb: "witryna"` – podstrony odkrywa crawler (do `glebokosc` 0–5 kliknięć od startowej, najwyżej `max_podstron`); podanie wtedy `podstrony` → 422. Adresy normalizowane jak w crawlerze; nie-HTTP(S), `max_podstron` spoza 1–50 albo nieznany krok (`alt`, `linki`, `fokus`, `deklaracja`) → 422. Podstrony z innej witryny i ponad limit są pomijane – lista w polu `uwagi`. Odpowiedź: skan ze statusem `oczekuje`, nagłówek `Location`. Gdy Redis nie działa → 503, a skan dostaje status `blad`. |
| `GET /skany?limit=20` | 200 | Ostatnie skany, od najnowszego. |
| `GET /skany/{id}` | 200 / 404 | Status skanu, czasy (UTC), `opis_bledu`, `tryb`, `etap` (`oczekuje` → `odkrywanie` → `skanowanie` → `zakonczenie` → `koniec`), postęp: `planowane_podstrony` (w trybie `witryna` – odkryte) / `liczba_podstron` (przetworzone) / `podstrony_z_bledem`, `liczba_problemow`, `dokumenty` (linki do PDF/DOC znalezione w witrynie), `uwagi` (pominięte adresy; w trybie `witryna` – przekierowanie startowej, limit czasu odkrywania, robots.txt). |
| `GET /skany/{id}/podstrony` | 200 / 404 | Skrót podstron (id, url, `status`: oczekuje / w_trakcie / gotowa / blad, `blad`, liczba problemów, `test_fokusu`) ze ścieżkami do `zrzut` i `mapa_fokusu` – lista rośnie w trakcie skanu. |
| `GET /skany/{id}/wyniki` | 200 / 404 | `{"skan", "podstrony": [...], "deklaracja", "podsumowanie"}` – podstrony w formacie `WynikStrony` (kontrakt, sekcja 2) plus `id`, `fokus` (wynik testu fokusu albo `null`) i `zrzut`; `deklaracja` – wynik wyszukania i walidacji deklaracji witryny (`null`, dopóki skan trwa albo krok nie działa). |
| `GET /skany/{id}/raport.pdf` | 200 / 404 / 409 / 503 | Raport PDF (PDF/UA-1, WeasyPrint) z danych `/wyniki`: podsumowanie, deklaracja, problemy z szablonu strony, podstrony z problemami, dokumenty. 409, dopóki skan trwa. Szkielet – sprint 3 (`src/audytor/raport/`). |
| `GET /skany/{id}/podstrony/{pid}/zrzut` | 200 / 404 | Zrzut ekranu podstrony z migawki (JPEG/PNG) – podgląd w dashboardzie i raporcie. |
| `GET /skany/{id}/podstrony/{pid}/mapa-fokusu` | 200 / 404 | Mapa kolejności fokusu (PNG), gdy test fokusu ją zapisał. |

Przykład – skan witryny (crawler odkrywa do 20 podstron, 2 kliknięcia od startowej), potem raport:

```
curl -X POST http://localhost:8000/skany -H "Content-Type: application/json" -d "{\"url\": \"https://www.wasilkow.pl/\", \"tryb\": \"witryna\", \"glebokosc\": 2, \"max_podstron\": 20}"
curl http://localhost:8000/skany/1            # etap, liczba_podstron / planowane_podstrony
curl -o raport.pdf http://localhost:8000/skany/1/raport.pdf
```

Przykład – skan trzech podstron bez testu fokusu:

```
curl -X POST http://localhost:8000/skany -H "Content-Type: application/json" -d "{\"url\": \"https://www.wasilkow.pl/\", \"podstrony\": [\"https://www.wasilkow.pl/kontakt\", \"https://www.wasilkow.pl/deklaracja-dostepnosci\"], \"pomin_kroki\": [\"fokus\"]}"
```

## Zmienne środowiskowe

Czyta je `src/audytor/ustawienia.py` (API, worker, Alembic). Wzór: `.env.example`.

| Zmienna | Domyślnie | Znaczenie |
|---|---|---|
| `AUDYTOR_DB_URL` | `sqlite:///audytor.db` | Baza (SQLAlchemy). W Dockerze `postgresql+psycopg://audytor:audytor@postgres:5432/audytor`. |
| `AUDYTOR_REDIS_URL` | `redis://localhost:6379/0` | Broker Celery. |
| `AUDYTOR_WYNIKI_DIR` | `wyniki` | Migawki i `wynik.json` – `skan-<id>/<strona>/`. |
| `AUDYTOR_PRZEGLADARKA` | (puste) | `chrome` / `msedge` – przeglądarka z systemu zamiast Chromium z Playwrighta. |
| `AUDYTOR_TIMEOUT_S` | `30` | Limit wczytania strony. |
| `AUDYTOR_OPOZNIENIE_S` | `1` | Pauza między podstronami tej samej witryny w jednym skanie (albo Crawl-delay z robots.txt, jeśli większy). |
| `AUDYTOR_ODKRYWANIE_S` | `120` | Tryb `witryna`: limit czasu odkrywania podstron. Zadanie odkrywania ma limit Celery o 60 s większy (crawler może przekroczyć budżet o wczytanie jednej strony). |

## Praca bez Dockera

Potrzebne: PostgreSQL (albo SQLite – domyślnie) i Redis. Najprościej postawić tylko je z compose:

```
docker compose up -d postgres redis
set AUDYTOR_DB_URL=postgresql+psycopg://audytor:audytor@localhost:5432/audytor     # PowerShell: $env:AUDYTOR_DB_URL="..."
alembic upgrade head
audytor-api --reload                                   # terminal 1: http://localhost:8000/docs
celery -A audytor.worker worker --loglevel=info --pool=solo   # terminal 2 (na Windows --pool=solo)
```

Celery na Windows nie obsługuje domyślnej puli procesów – stąd `--pool=solo`. W Dockerze to nie jest potrzebne.

## Migracje bazy (Alembic)

Tabele tworzy `alembic upgrade head` (w Dockerze robi to usługa `migracje` przed startem API i workera).
API i worker **nie** tworzą tabel same. `audytor-scan --db` dalej używa `create_all` – wygodne do
szybkich testów na SQLite, ale nie mieszaj tego z migracjami na tej samej bazie.

Zmiana modelu (`src/audytor/db/models.py`):

```
alembic revision --autogenerate -m "krótki opis zmiany"    # na bazie z aktualnymi migracjami
# przejrzyj wygenerowany plik w migrations/versions/ (autogenerate nie widzi np. zmian CHECK)
alembic upgrade head
```

CI uruchamia `alembic check` na PostgreSQL i test `tests/db/test_migracje.py` na SQLite – gdy model
zmieni się bez migracji, PR się nie zmerguje.

## Jak podpiąć moduł do skanu (kroki workera)

Worker po axe-core na każdej podstronie uruchamia **kroki podstrony**, a po wszystkich podstronach –
**kroki skanu** (`src/audytor/worker/kroki/`). Każdy moduł ma **swój plik** – edytujesz tylko go, więc
równoległe PR-y osób 3, 4 i 5 nie kolidują ze sobą ani z `zadania.py`.

| Plik | Osoba | Rodzaj | Co ustawić w kontekście | Gdzie trafia wynik |
|---|---|---|---|---|
| `kroki/alt.py` | 3 | podstrona | `ctx.dodaj_problemy([...])` | tabela `problem` + `wynik.json` podstrony |
| `kroki/linki.py` | 3 | podstrona | `ctx.dodaj_problemy([...])` | tabela `problem` + `wynik.json` podstrony |
| `kroki/fokus.py` | 4 | podstrona (startowa; w trybie „witryna” także podstrony o innym szablonie) | `ctx.fokus = WynikFokusu.to_dict()` | `wynik_fokusu` (+ jego problemy) |
| `kroki/deklaracja.py` | 5 | skan | `ctx.deklaracja = DeclarationResult.to_dict()` | `wynik_deklaracji` |

Kontekst podstrony (`KontekstPodstrony`): `ctx.url`, `ctx.wynik` (wynik axe), `ctx.folder` (migawka:
`dom.html`, `screenshot.jpg`), `ctx.parametry` (z `POST /skany`), `ctx.otworz(url)` – strona na żywo we
wspólnej przeglądarce z limitem tempa, `ctx.pozostalo_s()` – ile zostało z budżetu skanu (ok. 8 min).
Kontekst skanu (`KontekstSkanu`): `ctx.url_startowy`, `ctx.podstrony` (sprawdzone), `ctx.folder_skanu`.
Szkielety z przykładami są w docstringach plików.

Zasady, których pilnuje worker:
- wyjątek w kroku nie przerywa skanu – trafia do `ostrzezenia` podstrony, wyniki axe zostają;
- krok nie rusza dla podstron z błędem ani po przekroczeniu budżetu czasu (wtedy ostrzeżenie);
- krok można wyłączyć dla jednego skanu: `"parametry": {"pomin_kroki": ["fokus"]}`;
- parametry kroków: `"fokus_max_krokow"` – limit naciśnięć Tab w teście fokusu (domyślnie 40, docs/ai-wizja-fokus.md, sekcja 4),
  `"fokus_max_podstron"` – ile stron przechodzi test fokusu (domyślnie 1, w trybie „witryna” 4), `"alt_wizja"`,
  `"alt_max_wizja"` – model wizyjny przy ocenie altów (sekcja 7);
- testy kroku w CI: bez internetu i bez modelu AI (wzór: `tests/backend/test_worker_kroki.py`).

## CI (`.github/workflows/ci.yml`)

Przy każdym PR do `main` i po merge'u:

| Zadanie | Co robi |
|---|---|
| `lint` | `ruff check .` (reguły E, F, W; linia do 120 znaków – `pyproject.toml`). |
| `testy` | `pytest` z zainstalowanym Chromium – także testy `browser` (lokalny serwer HTTP, bez internetu). |
| `migracje (PostgreSQL)` | `alembic upgrade head`, `alembic check`, downgrade i ponowny upgrade na prawdziwym PostgreSQL. |
| `docker-compose (skan przez API)` | Buduje obraz, startuje całość, sprawdza `/health`, wykonuje skan `https://example.com/` przez API w trybie `lista` i `witryna` i pobiera raport PDF. |

## Znane ograniczenia (sprint 1)

- Worker uruchamia przeglądarkę dla każdego skanu (ok. 1–2 s narzutu). Przy wielu podstronach (sprint 3)
  warto trzymać jeden `Renderer` na proces workera.
- Brak uwierzytelniania API – usługa ma działać lokalnie / w sieci zespołu. Do ustalenia przed pilotażem.
- Wyniki (migawki) w wolumenie Dockera `wyniki`; podgląd: `docker compose cp worker:/app/wyniki ./wyniki-z-dockera`.
