# Moduł deklaracji dostępności (`audytor.deklaracja`)

Osoba odpowiedzialna: Maciej Klepacki (osoba 5) · zastępstwo: Łukasz Perkowski (osoba 6)
Funkcjonalności: **F17** wykrycie deklaracji (gotowe, od sprintu 2 w przebiegu skanu), **F18** walidacja (wersja 1 – sprint 2: sekcje B i C checklisty; reszta – sprint 3–4), **F19** zgodność z wynikami (sprint 8).
Wymogi prawne: [deklaracja-checklista.md](deklaracja-checklista.md).

## Jak działa wykrywanie (F17)

1. **Kandydaci z DOM strony głównej** (bez sieci, `find_in_html`). Każdy link `<a href>` dostaje punkty:

   | Sygnał | Punkty |
   |---|---|
   | meta tag `deklaracja-dostępności` | +100 |
   | tekst / `aria-label` / `title` / `alt` obrazka: „deklaracja dostępności” (też „accessibility statement”) | +60 |
   | tekst: „deklaracja” + „dostępność” | +50 |
   | tekst: „dostępność cyfrowa” | +25 |
   | tekst: „dostępność” (rzeczownik – **nie** „dostępny/dostępna”) | +20 |
   | adres zawiera `deklaracja-dostepnosci` | +30 |
   | adres zawiera `deklaracja` (tylko gdy pasuje też tekst – inaczej łapiemy deklaracje podatkowe) | +15 |
   | adres zawiera `dostepnosc` / `accessibility` | +10 |
   | link w stopce (`<footer>`, `role="contentinfo"`, id/klasa z „footer”/„stopka”) | +15 |
   | inna strona o dostępności (architektoniczna, PJM, ETR, koordynator…) bez słowa „deklaracja” | −15 |
   | link na inną domenę (np. BIP) | −5 |

   Kandydat musi mieć co najmniej 20 punktów. Pewność = punkty / 100 (maks. 1,0).

2. **Weryfikacja** (z siecią, `find_declaration`). Pobieramy 3 najlepszych kandydatów i liczymy identyfikatory `a11y-*`. Wygrywa zweryfikowana strona z największą liczbą identyfikatorów. Gdy żaden kandydat nie jest deklaracją, sprawdzamy typowe adresy (`/deklaracja-dostepnosci` itd.) – wtedy `method = "typowy_adres"` i ostrzeżenie, że brakuje linku na stronie głównej.

   Zawsze sprawdzamy `robots.txt` (wspólny `RobotsCache` z crawlera) i robimy pauzę między zapytaniami (domyślnie 1 s). Gdy `robots.txt` jest nieosiągalny (np. błąd SSL, brak domeny), zgodnie z RFC 9309 nie pobieramy strony – komunikat podaje prawdziwą przyczynę.

3. **Przeglądarka zapasowa** (gdy zainstalowany Playwright; wyłączenie: `--bez-przegladarki`). Stronę pobieramy przez Chromium z modułu crawlera, gdy:
   - Python zgłasza błąd certyfikatu SSL (np. bialystok.pl – niepełny łańcuch certyfikatów),
   - serwer odrzuca zwykłe zapytanie kodem 401/403/429/503 (ochrona przed botami w sklepach),
   - strona główna ma mniej niż 5 linków (budowana w JS).

   Każde takie użycie jest zapisane w `warnings`.

4. **Certyfikaty systemowe.** CLI włącza pakiet `truststore` (zależność projektu), który sprawdza certyfikaty przez magazyn systemu. Windows i macOS same uzupełniają niepełne łańcuchy, więc błąd `CERTIFICATE_VERIFY_FAILED` zwykle znika bez przeglądarki. **Dotyczy też crawlera** – warto dodać `truststore.inject_into_ssl()` w jego CLI.

## Stan wyniku (`status`)

| Stan | Znaczenie | Na ekranie |
|---|---|---|
| `zweryfikowana` | strona ma identyfikatory `a11y-*` albo tytuł i formułę deklaracji | `OK` |
| `bez_a11y` | silny link („Deklaracja dostępności”), strona działa, ale bez `a11y-*` – u sklepu zwykle informacja PAD, u urzędu deklaracja niezgodna z warunkami technicznymi | `BEZ_A11Y` |
| `niezweryfikowana` | tryb bez sieci (`--snapshot`) – znaleziono tylko link | `OK` |
| `brak` | nie znaleziono; przyczyna w `warnings` (wypisywana jako „powód:”) | `BRAK` |

## Uruchamianie

```bash
# bez sieci – na migawkach crawlera
python -m audytor.deklaracja --snapshot tests/data/snapshots/*

# z siecią, cała lista testowa, podsumowanie do CSV
python -m audytor.deklaracja --urls-file tests/data/strony-testowe-deklaracja.csv --csv wyniki-deklaracji.csv --out wyniki-deklaracji.json

# strona główna zawsze renderowana w przeglądarce (domyślnie tylko gdy trzeba)
python -m audytor.deklaracja https://www.mediaexpert.pl --render
```

## Walidator v1 (F18, sprint 2)

`audytor.deklaracja.walidacja.waliduj_deklaracje(html, url, dzis=None)` – bez sieci, na HTML strony deklaracji.
Sprawdza sekcje **B** (identyfikatory `a11y-*`) i **C** (śródtytuły) z [checklisty](deklaracja-checklista.md) oraz **A3** (HTML, a nie PDF).

| Kod | Co sprawdza | Wynik przy niespełnieniu |
|---|---|---|
| A3 | strona HTML, nie PDF/DOC (rozszerzenie adresu albo `%PDF-` na początku) | `blad`, reszta pominięta |
| B1 `a11y-…` | obecność każdego identyfikatora z `wymagania.IDENTYFIKATORY` | obowiązkowy: `blad`; warunkowy: zależnie od warunku (niżej); opcjonalny: `nie_dotyczy` |
| B2 | każdy identyfikator tylko raz | `blad` |
| B3 `a11y-…` | `a11y-procedura`, `-aplikacje`, `-architektura`, `-komunikacja` na `<section>` | `blad` |
| B4 | identyfikatory z warunków 2019/2020 (`a11y-osoba`, `a11y-deklaracja`, `a11y-audytor`) | `ostrzezenie` – „nieaktualna struktura” |
| B5 | identyfikatory bez polskich znaków i wielkich liter | `blad` |
| B6 | identyfikatory spoza warunków (np. `a11y-procedura-email` z CMS) | tylko `info` |
| C1–C12 | śródtytuły z `wymagania.NAGLOWKI` w brzmieniu ze wzoru (po normalizacji wielkości liter, spacji i końcowego „:”) | wymagany: `blad` (z podpowiedzią podobnego nagłówka); zły poziom: `ostrzezenie` |
| C13 | hierarchia: bez przeskoków poziomów (h2 → h4) w obrębie deklaracji | `blad` |

Warunki (B1 i C):
- `a11y-ocena` – wymagany, gdy w deklaracji pada „nadmierne koszty”,
- `a11y-data-przeglad` – wymagany po 31 marca roku następującego po dacie sporządzenia (art. 11); data z `datetime`
  albo z tekstu (`2020-09-01`, `01.09.2020`, `1 września 2020 r.`), a „dziś” – parametr `dzis` (w testach stała data),
- `a11y-aplikacje` / C10 – wymagane, gdy deklaracja ma śródtytuł „Aplikacje mobilne” albo sekcję; inaczej `nie_dotyczy`
  (nie da się automatycznie stwierdzić, czy podmiot ma aplikacje),
- C3 „Niedostępne treści” – wymagany przy stanie „częściowo zgodna” / „niezgodna” (stan z akapitu `a11y-status`;
  rozpoznaje też stary wzór „jest zgodna z ustawą” i skrót „Status: częściowo zgodna”),
- poziomy: tytuł h1 albo h2, sekcje C2–C9 poziom niżej, C10–C12 (podsekcje „Pozostałych informacji”) – dwa niżej.

Zakres deklaracji to nagłówki od tytułu „Deklaracja dostępności…” do ostatniego rozpoznanego śródtytułu – menu i stopka
strony nie psują wyniku. **Ocena:** `niezgodna` (choć jeden `blad`), `z_uwagami` (tylko ostrzeżenia), `zgodna`.
**Struktura:** `2.0`, `przestarzala`, `bez_identyfikatorow`, `dokument`.

Wynik (`WynikWalidacji.to_dict()`, pole `walidacja` w tabeli `wynik_deklaracji`):

```json
{
  "url": "https://gmina.example.pl/deklaracja-dostepnosci",
  "sprawdzono": "2026-11-29",
  "struktura": "przestarzala",
  "stan_zgodnosci": "czesciowo_zgodna",
  "ocena": "niezgodna",
  "liczba_bledow": 12,
  "liczba_ostrzezen": 2,
  "podsumowanie": {"A": {"ok": 1, "blad": 0, "...": 0}, "B": {"ok": 13, "blad": 6, "...": 0}, "C": {"...": 0}},
  "sprawdzenia": [
    {"kod": "B1 a11y-wstep", "sekcja": "B", "wymog": "Identyfikator a11y-wstep – …", "wynik": "blad",
     "szczegoly": "Brak obowiązkowego identyfikatora."},
    {"kod": "C4", "sekcja": "C", "wymog": "Śródtytuł „Przygotowanie deklaracji dostępności” (…)", "wynik": "blad",
     "szczegoly": "Brak wymaganego śródtytułu. Podobny nagłówek: „Przygotowanie deklaracji” – …"}
  ],
  "wersja_walidatora": "1",
  "wersja_warunkow": "2.0 (31.07.2024)"
}
```

Wiersz poleceń:

```bash
# bez sieci – zapisana strona deklaracji (folder migawki albo plik .html)
python -m audytor.deklaracja --waliduj-strone tests/data/snapshots/wasilkow-pl_deklaracja --data 2026-11-29
# z siecią – wyszukanie i walidacja; w CSV kolumny walidacja i bledy_walidacji
python -m audytor.deklaracja --urls-file tests/data/strony-testowe-deklaracja.csv --waliduj --csv wyniki.csv
```

**Nie sprawdza jeszcze (sprint 3–4):** treści – formuły wstępu i stanu (D1–D2), poprawności dat i `<time>` (D4–D5),
kontaktu i procedury (D7–D8), dostępności samej strony deklaracji (A4 – axe). Wynik walidacji nie tworzy wierszy w tabeli
`problem` – raport (F22) czyta go z `wynik_deklaracji.walidacja`.

## Deklaracja w przebiegu skanu (sprint 2)

Worker (`audytor.worker.zadania`) po sprawdzeniu podstron wywołuje `sprawdz_deklaracje` (`deklaracja/przebieg.py`):

1. wyszukanie na DOM strony startowej z migawki skanu (bez ponownego pobierania), weryfikacja kandydatów
   – `fetch_html` z `robots.txt` i pauzą `AUDYTOR_OPOZNIENIE_S`, a w razie potrzeby przeglądarka workera (`RendererFetcher`),
2. walidacja v1, gdy deklaracja jest zweryfikowana; przy informacji PAD sklepu (`bez_a11y`) i braku deklaracji
   `walidacja = {"wykonano": false, "powod": "…"}`,
3. zapis do `wynik_deklaracji` (`audytor.db.zapisz_wynik_deklaracji`).

Błąd na tym etapie (wyjątek, miękki limit czasu Celery) albo mniej niż 90 s budżetu skanu nie psuje skanu: zapisujemy stan
`blad_sprawdzenia` z powodem w `ostrzezenia`. Wyłączenie dla jednego skanu: `POST /skany` z `"parametry": {"deklaracja": false}`.

## Dane testowe i oczekiwane wyniki

[`tests/data/deklaracje-oczekiwane.json`](../tests/data/deklaracje-oczekiwane.json) – 9 stron: 5 stron głównych z migawek
(F17: adres i metoda) i 6 stron deklaracji z oczekiwaną walidacją – 2 prawdziwe (pb.edu.pl – `zgodna`, wasilkow.pl –
`niezgodna`, stara struktura) i 4 wymyślone w `tests/data/deklaracje/` (wzorcowa 2.0, wzór 2019/2020, typowe błędy,
informacja PAD sklepu). Sprawdza je `tests/deklaracja/test_oczekiwane.py`. Nowa strona: migawka (lista w
`strony-testowe-podstrony.txt`), wynik `--waliduj-strone`, **ręczne sprawdzenie** z warunkami technicznymi, wpis do JSON.

## Użycie z kodu (dla osoby 6 – integracja ze skanem)

```python
from audytor.crawler import Renderer
from audytor.deklaracja import find_declaration

with Renderer() as renderer, renderer.open("https://www.wasilkow.pl/") as opened:
    wynik = find_declaration(opened.final_url, html=opened.page.content())

wynik.found, wynik.declaration_url, wynik.confidence   # True, "https://…", 0.95
wynik.to_dict()                                         # gotowe do JSON / bazy
```

## Format wyniku (przykład z wymyśloną gminą)

```json
{
  "site_url": "https://gmina.example.pl/",
  "found": true,
  "declaration_url": "https://gmina.example.pl/deklaracja-dostepnosci",
  "status": "zweryfikowana",
  "method": "link",
  "confidence": 0.95,
  "verified": true,
  "a11y_ids": ["a11y-data-aktualizacja", "a11y-wstep", "..."],
  "missing_required_ids": ["a11y-komunikacja"],
  "candidates": [{"url": "...", "score": 105, "reasons": ["tekst: „deklaracja dostępności”", "w stopce"], "...": "..."}],
  "warnings": []
}
```

`method`: `meta` | `link` | `typowy_adres` | `brak`. Bez weryfikacji (`--snapshot` bez `--sprawdz`) `verified` jest zawsze `false`.

**Do ustalenia z osobą 2 (model danych):** brak deklaracji albo brak obowiązkowych `a11y-*` to wynik audytu (źródło `deklaracja`, kryterium: art. 10 ustawy, nie WCAG). Proponuję dodać `"deklaracja"` jako trzecią wartość pola `zrodlo` obok `axe` i `ai`.

## Znane ograniczenia (wersja 1)

- Bez przeglądarki strona główna jest pobierana bez JS. Jeśli HTML ma ≥ 5 linków, ale stopka powstaje w JS (np. um.warszawa.pl), link nie zostanie zauważony – deklaracja znajdzie się wtedy tylko pod typowym adresem. Pewny wynik daje `--render`.
- Ochrona przed botami w części sklepów może blokować także przeglądarkę headless.
- Weryfikacja i walidator v1 sprawdzają identyfikatory `a11y-*` i śródtytuły, ale nie treść (sekcja D) – sprint 3–4.
- Deklaracja w PDF bez identyfikatorów nie przechodzi weryfikacji F17, więc w przebiegu skanu nie trafia do walidatora.
  Walidator sam rozpoznaje PDF (A3), gdy dostanie taki adres – do podpięcia razem z D (sprint 3).
