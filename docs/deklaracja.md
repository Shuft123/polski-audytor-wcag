# Moduł deklaracji dostępności (`audytor.deklaracja`)

Osoba odpowiedzialna: Maciej Klepacki (osoba 5) · zastępstwo: Łukasz Perkowski (osoba 6)
Funkcjonalności: **F17** wykrycie deklaracji (gotowe, od sprintu 2 w przebiegu skanu), **F18** walidacja (wersja 1 – sprint 2: sekcje B i C checklisty; wersja 2 – sprint 3: treść D, daty i coroczny przegląd, PDF i BIP, A4, A6), **F19** zgodność z wynikami (sprint 8).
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
| `dokument` | silny link do pliku PDF/DOC/ODT zamiast strony HTML (sprint 3) – deklaracja jest, ale niezgodna z warunkami technicznymi (A3) | `DOKUMENT` |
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

<a id="walidator-v1-f18-sprint-2"></a>

## Walidator (F18)

Wersja 1 – sprint 2 (A3, B, C), wersja 2 – sprint 3 (D, A4, A6, PDF i BIP).

`audytor.deklaracja.walidacja.waliduj_deklaracje(html, url, dzis=None, *, adres_witryny=None, dokument=False)` – bez sieci,
na HTML strony deklaracji. Sprawdza sekcje **A**, **B** (identyfikatory `a11y-*`), **C** (śródtytuły) i **D** (treść)
z [checklisty](deklaracja-checklista.md). `adres_witryny` włącza A6, `dokument=True` – plik zamiast strony (A3).
W wyniku `wersja_walidatora: "2"`.

### Sekcje A, B, C

| Kod | Co sprawdza | Wynik przy niespełnieniu |
|---|---|---|
| A3 | strona HTML, nie PDF/DOC (rozszerzenie adresu, `%PDF-`/`PK` na początku albo `dokument=True`) | `blad`, reszta pominięta |
| A4 | *(v2, krok skanu)* strona deklaracji sama jest dostępna – naruszenia axe-core tej strony | `blad` (lista reguł); brak audytu: `nie_dotyczy` / `ostrzezenie` |
| A6 | *(v2)* deklaracja dotyczy sprawdzanej strony – host z `a11y-url` (link, też względny, albo adres w tekście) = host witryny, bez `www.` | `blad` – np. deklaracja BIP podpięta pod stronę główną gminy |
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

Zakres deklaracji to nagłówki od tytułu „Deklaracja dostępności…” do ostatniego rozpoznanego śródtytułu razem z jego
podsekcjami (v2) – menu i stopka strony nie psują wyniku. **Ocena:** `niezgodna` (choć jeden `blad`), `z_uwagami` (tylko ostrzeżenia), `zgodna`.
**Struktura:** `2.0`, `przestarzala`, `bez_identyfikatorow`, `dokument`.

### Sekcja D – treść (v2, sprint 3)

| Kod | Co sprawdza | Wynik przy niespełnieniu |
|---|---|---|
| D1 | formuła wstępu „…zobowiązuje się zapewnić dostępność swojej…” i odwołanie do ustawy z 4 kwietnia 2019 r. (w `a11y-wstep`) | `blad` |
| D1 `a11y-zakres` | wartość „strona internetowa” / „aplikacja mobilna” (też w dopełniaczu) | `ostrzezenie` |
| D2 | dokładnie jedna z trzech formuł stanu („jest w pełni zgodna / częściowo zgodna / niezgodna z załącznikiem do ustawy”) | `blad` (z rozpoznanym stanem, gdy podany inaczej) |
| D3 | przy stanie częściowo zgodna / niezgodna – niepusta sekcja „Niedostępne treści” | `blad` |
| D4 `a11y-data-…` | data w `<time datetime="rrrr-mm-dd">`, poprawna, ta sama w tekście i w `datetime`, nie z przyszłości | `blad` |
| D4 kolejnosc | aktualizacja nie przed publikacją, przegląd nie przed sporządzeniem | `blad` |
| D5 | **coroczny przegląd** (art. 11, do 31 marca): ostatnia data przeglądu albo sporządzenia nie starsza niż 1 kwietnia roku przed ostatnim terminem – np. 15.12.2026 wymaga daty od 2025-04-01 | `blad`; brak dat: `ostrzezenie` |
| D6 | sposób przygotowania: samoocena albo badanie zewnętrzne | `ostrzezenie` (do weryfikacji) |
| D7 `a11y-kontakt` / `a11y-email` / `a11y-telefon` | niepusty kontakt, poprawny e-mail (link `mailto:`), telefon z ≥ 9 cyframi | `blad`; e-mail „(at)” albo link bez `mailto:` – `ostrzezenie` |
| D8 rpo | link do Rzecznika Praw Obywatelskich (host `rpo.gov.pl` / `brpo.gov.pl`) – w procedurze albo gdziekolwiek w deklaracji | `blad` (osobny opis, gdy jest wzmianka bez linku) |
| D8 terminy / D8 prawa | 7 dni i 2 miesiące; prawo do żądania i do skargi – w procedurze albo w całej deklaracji | `ostrzezenie` (do weryfikacji) |
| D9 | dostępność architektoniczna: wejście, schody/winda/pochylnia, pętla, parking, pies asystujący, PJM (albo `a11y-architektura-url`); brak ≥ 2 tematów | `ostrzezenie` (do weryfikacji) |
| D10 | informacja o tłumaczu polskiego języka migowego | `ostrzezenie` (do weryfikacji) |
| D11 | sekcja aplikacji: linki do ich deklaracji albo „nie posiada aplikacji” | `ostrzezenie` |

Sprawdzenia treści opisowej (D6, D8 terminy/prawa, D9, D10) dają najwyżej `ostrzezenie` – słowa kluczowe to tylko
podpowiedź dla audytora. Tekst ze starego wzoru, gdzie `a11y-…` leży na samym nagłówku (`<h2 id="a11y-procedura">`),
jest brany spod tego nagłówka.

### Wynik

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
  "podsumowanie": {"A": {"ok": 1, "blad": 0, "...": 0}, "B": {"ok": 13, "blad": 6, "...": 0}, "C": {"...": 0}, "D": {"...": 0}},
  "sprawdzenia": [
    {"kod": "B1 a11y-wstep", "sekcja": "B", "wymog": "Identyfikator a11y-wstep – …", "wynik": "blad",
     "szczegoly": "Brak obowiązkowego identyfikatora."},
    {"kod": "C4", "sekcja": "C", "wymog": "Śródtytuł „Przygotowanie deklaracji dostępności” (…)", "wynik": "blad",
     "szczegoly": "Brak wymaganego śródtytułu. Podobny nagłówek: „Przygotowanie deklaracji” – …"}
  ],
  "wersja_walidatora": "2",
  "wersja_warunkow": "2.0 (31.07.2024)",
  "rodzaj_podmiotu": "publiczny"
}
```

`rodzaj_podmiotu` (`publiczny` | `prywatny` | `nieznany`) dopisuje przebieg skanu – z treści strony (ustawa z 2019 r.,
„podmiot publiczny”, BIP, urząd… albo ustawa z 26 kwietnia 2024 r. – PAD) i adresu (`gov.pl`, `edu.pl`, `bip`, `gmina`…).
`audytor.deklaracja.walidacja.dopisz_sprawdzenie(walidacja, sprawdzenie)` dopisuje sprawdzenie (np. A4) i przelicza ocenę.

Wiersz poleceń:

```bash
# bez sieci – zapisana strona deklaracji (folder migawki, plik .html albo .pdf); --adres-witryny włącza A6
python -m audytor.deklaracja --waliduj-strone tests/data/snapshots/wasilkow-pl_deklaracja --data 2026-12-15
python -m audytor.deklaracja --waliduj-strone tests/data/deklaracje/bip-deklaracja.html \
    --adres-witryny https://gmina-przykladowa.example.pl/ --data 2026-12-15
# z siecią – wyszukanie i walidacja; w CSV kolumny walidacja i bledy_walidacji
python -m audytor.deklaracja --urls-file tests/data/strony-testowe-deklaracja.csv --waliduj --csv wyniki.csv
```

**Nie sprawdza:** porównania deklaracji z wynikami skanu (D3 vs błędy na stronie – F19, sprint 8), deklaracji aplikacji
mobilnych i wersji językowych (A1 – tylko strona startowa skanu). Wynik walidacji nie tworzy wierszy w tabeli `problem` –
raport (F22) czyta go z `wynik_deklaracji.walidacja`.

<a id="deklaracja-w-przebiegu-skanu-sprint-2"></a>

## Deklaracja w przebiegu skanu

Krok skanu `worker/kroki/deklaracja.py` (raz na skan, po podstronach; w trybie „witryna” – w `zakoncz_skan`)
wywołuje `sprawdz_deklaracje` (`deklaracja/przebieg.py`):

1. wyszukanie na DOM strony startowej z migawki skanu (bez ponownego pobierania), weryfikacja kandydatów
   – `fetch_html` z `robots.txt` i pauzą `AUDYTOR_OPOZNIENIE_S`, a w razie potrzeby przeglądarka workera (`RendererFetcher`);
   plik PDF/DOC pod mocnym linkiem daje stan `dokument`, deklaracja na innej domenie (BIP) – ostrzeżenie,
2. walidacja v2: deklaracja zweryfikowana, dokument (A3) i strona bez `a11y-*` **podmiotu publicznego**; przy informacji
   PAD sklepu i braku deklaracji `walidacja = {"wykonano": false, "powod": "…", "rodzaj_podmiotu": "…"}`,
3. **A4**: wynik axe-core strony deklaracji z podstron tego skanu, a gdy jej tam nie ma – osobny audyt axe-core
   przeglądarką skanu (`ZAPAS_A4_S` = 30 s budżetu); błąd albo brak czasu – A4 `ostrzezenie` / `nie_dotyczy`, skan idzie dalej,
4. zapis do `wynik_deklaracji` (`audytor.db.zapisz_wynik_deklaracji`).

Błąd na tym etapie (wyjątek, miękki limit czasu Celery) albo mniej niż 90 s budżetu skanu nie psuje skanu: zapisujemy stan
`blad_sprawdzenia` z powodem w `ostrzezenia`. Wyłączenie dla jednego skanu: `POST /skany` z `"parametry": {"deklaracja": false}`.

## Dane testowe i oczekiwane wyniki

[`tests/data/deklaracje-oczekiwane.json`](../tests/data/deklaracje-oczekiwane.json) – **15 pozycji** (walidacja na 15.12.2026):

- `strony` (12): 5 stron głównych z migawek (F17: adres i metoda) i 9 stron deklaracji z oczekiwaną walidacją v2 –
  2 prawdziwe (pb.edu.pl – `zgodna`, wasilkow.pl – `niezgodna`, stary wzór) i 7 wymyślonych w `tests/data/deklaracje/`:
  wzorcowa 2.0, wzór 2019/2020, typowe błędy struktury, informacja PAD sklepu, **deklaracja BIP** podpięta pod stronę
  główną (A6), **poprawna struktura z błędną treścią** (D), **deklaracja w PDF** (A3). Test: `tests/deklaracja/test_oczekiwane.py`.
- `witryny_gmin` (3): małe lokalne witryny w `tests/data/witryny/` do trybu „witryna” – **Gmina Lipowo** (wszystko
  poprawnie, sitemap, robots.txt, dokument PDF), **Gmina Brzozowo** (deklaracja tylko w PDF), **Gmina Klonowo** (BIP pod
  inną nazwą hosta). Oczekiwane: lista podstron i dokumentów z odkrywania, adres i stan deklaracji, walidacja.
  Test: `tests/deklaracja/test_witryny_gmin.py` (deklaracja – zwykłym HTTP; odkrywanie – crawlerem z Chromium, `browser`).
  Ręcznie: `python tests/data/witryny/serwer.py gmina-lipowo --port 8090`, potem skan `http://127.0.0.1:8090/` w trybie
  „witryna” (z Dockera: `http://host.docker.internal:8090/`). Prawdziwa mała gmina do tego samego testu: wasilkow.pl.

Nowa strona: migawka (lista w `strony-testowe-podstrony.txt`), wynik `--waliduj-strone`, **ręczne sprawdzenie** z warunkami
technicznymi, wpis do JSON. Formularze testowe pod F12 (sprint 4): [`tests/data/formularze/`](../tests/data/formularze/README.md).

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

## Znane ograniczenia (wersja 2)

- Bez przeglądarki strona główna jest pobierana bez JS. Jeśli HTML ma ≥ 5 linków, ale stopka powstaje w JS (np. um.warszawa.pl), link nie zostanie zauważony – deklaracja znajdzie się wtedy tylko pod typowym adresem. Pewny wynik daje `--render`.
- Ochrona przed botami w części sklepów może blokować także przeglądarkę headless.
- Treść opisowa (D6, D8 terminy/prawa, D9, D10) to słowa kluczowe – wynik „do weryfikacji”, nie ocena prawna.
- Rodzaj podmiotu (publiczny / prywatny) jest zgadywany z treści i adresu; strona bez `a11y-*` o nieznanym rodzaju
  nie jest walidowana (jak sklep).
- PDF rozpoznajemy po rozszerzeniu i początku pliku; treści PDF nie czytamy (audyt dokumentów – F25, sprint 7).
- D5 liczy termin z daty walidacji (`sprawdzono`) – ten sam HTML za rok może dostać błąd przeglądu. W testach data jest stała.
