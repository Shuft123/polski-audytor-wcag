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
(z `opis_bledu`). Sprint 1 skanuje jedną stronę – `url_startowy`. Wiele podstron (F1) i pełna kolejka
(F4, ponawianie, limity) – sprint 3, w tym samym zadaniu workera (`src/audytor/worker/zadania.py`).

Od sprintu 2 worker po podstronach sprawdza też **deklarację dostępności** witryny (wyszukanie F17 + walidator F18 v1)
i zapisuje wynik w tabeli `wynik_deklaracji` – opis: [deklaracja.md](deklaracja.md#deklaracja-w-przebiegu-skanu-sprint-2).
Błąd tego kroku nie zmienia statusu skanu. Wyłączenie: `"parametry": {"deklaracja": false}`.

## Endpointy

Pełny opis z przykładami: http://localhost:8000/docs (Swagger) albo `/openapi.json`.

| Metoda i ścieżka | Odpowiedź | Opis |
|---|---|---|
| `GET /health` | 200 / 503 | `{"status", "wersja", "baza", "kolejka"}`. 503, gdy baza lub Redis nie działa albo brak tabel (wtedy `baza` podpowiada `alembic upgrade head`). |
| `POST /skany` | 202 | Body: `{"url": "https://...", "podstrony": [...], "max_podstron": 20, "pomin_kroki": [], "parametry": {}}` – wszystko poza `url` opcjonalne. Adresy normalizowane jak w crawlerze; nie-HTTP(S), `max_podstron` spoza 1–50 albo nieznany krok (`alt`, `linki`, `fokus`, `deklaracja`) → 422. Podstrony z innej witryny i ponad limit są pomijane – lista w polu `uwagi`. Odpowiedź: skan ze statusem `oczekuje`, nagłówek `Location`. Gdy Redis nie działa → 503, a skan dostaje status `blad`. |
| `GET /skany?limit=20` | 200 | Ostatnie skany, od najnowszego. |
| `GET /skany/{id}` | 200 / 404 | Status skanu, czasy (UTC), `opis_bledu`, postęp: `planowane_podstrony` / `liczba_podstron` (przetworzone) / `podstrony_z_bledem`, `liczba_problemow`, `uwagi`. |
| `GET /skany/{id}/podstrony` | 200 / 404 | Skrót podstron (id, url, `blad`, liczba problemów, `test_fokusu`) ze ścieżkami do `zrzut` i `mapa_fokusu` – lista rośnie w trakcie skanu. |
| `GET /skany/{id}/wyniki` | 200 / 404 | `{"skan", "podstrony": [...], "deklaracja"}` – podstrony w formacie `WynikStrony` (kontrakt, sekcja 2) plus `id`, `fokus` (wynik testu fokusu albo `null`) i `zrzut`; `deklaracja` – wynik wyszukania i walidacji deklaracji witryny (`null`, dopóki skan trwa albo krok nie działa). |
| `GET /skany/{id}/podstrony/{pid}/zrzut` | 200 / 404 | Zrzut ekranu podstrony z migawki (JPEG/PNG) – podgląd w dashboardzie i raporcie. |
| `GET /skany/{id}/podstrony/{pid}/mapa-fokusu` | 200 / 404 | Mapa kolejności fokusu (PNG), gdy test fokusu ją zapisał. |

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
| `docker-compose (skan przez API)` | Buduje obraz, startuje całość, sprawdza `/health` i wykonuje skan `https://example.com/` przez API. |

## Znane ograniczenia (sprint 1)

- Worker uruchamia przeglądarkę dla każdego skanu (ok. 1–2 s narzutu). Przy wielu podstronach (sprint 3)
  warto trzymać jeden `Renderer` na proces workera.
- Brak uwierzytelniania API – usługa ma działać lokalnie / w sieci zespołu. Do ustalenia przed pilotażem.
- Wyniki (migawki) w wolumenie Dockera `wyniki`; podgląd: `docker compose cp worker:/app/wyniki ./wyniki-z-dockera`.
