# Kontrakt danych między modułami

Dokument zawiera ustalony format wymiany danych, dzięki czemu moduł crawlera, modele AI, backend i raporty mogą ze sobą bezkolizyjnie rozmawiać. [Termin: do 02.11.2026]

## 1. Format migawki strony (Crawler -> Reszta)
Migawka to zapis jednej wyrenderowanej strony (po wykonaniu JavaScriptu). Tworzy ją moduł `audytor.crawler` (osoba 1). Szczegóły użycia: [crawler.md](crawler.md).

### 1.1. Gdzie
Migawki testowe leżą w `tests/data/snapshots/<nazwa>/`, jeden folder na stronę. Nazwa folderu powstaje z adresu, np. `https://www.gov.pl/web/zdrowie` -> `gov-pl_web-zdrowie`. Lista stron testowych: `tests/data/strony-testowe.txt` (strony główne) i `tests/data/strony-testowe-podstrony.txt` (podstrony, sprint 2).

| Folder | Strona | Typ |
|---|---|---|
| `pb-edu-pl` | https://pb.edu.pl/ | uczelnia |
| `bialystok-pl` | https://www.bialystok.pl/ | duże miasto |
| `gov-pl` | https://www.gov.pl/ | administracja centralna, dużo JS |
| `x-kom-pl` | https://www.x-kom.pl/ | sklep, ciężki JS |
| `wasilkow-pl` | https://www.wasilkow.pl/ | mała gmina |
| `wasilkow-pl_formularz-wyszukiwania` | wasilkow.pl – wyszukiwanie zaawansowane | formularz (18 pól) – etykiety, F12 |
| `wasilkow-pl_formularz-logowania` | wasilkow.pl – logowanie | formularz (login, hasło) |
| `wasilkow-pl_galeria-cerkiew` | wasilkow.pl – artykuł o cerkwi | zdjęcia – ocena altów (F9) |
| `wasilkow-pl_deklaracja` | wasilkow.pl – deklaracja dostępności | deklaracja (F18) |
| `pb-edu-pl_deklaracja` | pb.edu.pl – deklaracja dostępności | deklaracja (F18), inny układ |

Na podstronach wasilkow.pl jest baner cookies – witryna ma tylko przycisk „Akceptuję”, więc crawler go nie zamyka (sekcja 1.4).

### 1.2. Co zawiera folder migawki
| Plik | Zawartość |
|---|---|
| `dom.html` | DOM po wyrenderowaniu (UTF-8). Na początku `<head>` dopisany jest `<base href="...">` z adresem strony, więc po otwarciu z dysku CSS i obrazki ładują się z oryginalnej witryny (wymaga internetu). |
| `screenshot.png` / `screenshot.jpg` | Zrzut całej strony w oknie 1366x768, **po zamknięciu banera cookies**. Strony wyższe niż 15 000 px są przycinane (informacja w `warnings`). W repozytorium trzymamy JPEG, żeby nie powiększać repo. |
| `screenshot-baner.png` / `.jpg` | (gdy wykryto baner cookies) Widok okna z banerem, **przed** jego zamknięciem – do audytu samego banera. |
| `page.mhtml` | (opcjonalnie) Samowystarczalna kopia strony ze stylami i obrazkami – działa offline. Duża (do kilkunastu MB), dlatego **nie ma jej w repozytorium**; generuje się ją lokalnie (patrz crawler.md). |
| `meta.json` | Metadane – opis poniżej. Nazwy plików w folderze zawsze czytamy z pola `files`. |

### 1.3. `meta.json`
Przykład (`tests/data/snapshots/gov-pl/meta.json`, lista linków skrócona):
```json
{
  "schema_version": "1.1",
  "requested_url": "https://www.gov.pl/",
  "final_url": "https://www.gov.pl/",
  "http_status": 200,
  "fetched_at": "2026-11-03T12:14:46+00:00",
  "title": "Portal Gov.pl",
  "lang": "pl-PL",
  "viewport": {"width": 1366, "height": 768},
  "user_agent": "Mozilla/5.0 (...) Chrome/156.0.8078.4 Safari/537.36 PolskiAudytorWCAG/0.1.0 (+https://github.com/Shuft123/polski-audytor-wcag)",
  "render_ms": 7900,
  "robots": {"robots_url": "https://www.gov.pl/robots.txt", "status": "ok", "crawl_delay": null, "error": null},
  "links": {
    "internal": [
      "https://www.gov.pl/web/premier/sklad-rady-ministrow",
      "https://www.gov.pl/web/premier",
      "..."
    ],
    "blocked_by_robots": [],
    "documents": [],
    "external_count": 3
  },
  "cookie_banner": {"checked": true, "detected": true, "dismissed": true, "method": "text", "button_text": "odrzuć", "frame_url": null},
  "files": {"dom": "dom.html", "screenshot": "screenshot.jpg", "cookie_banner_screenshot": "screenshot-baner.jpg"},
  "warnings": [
    "Sieć nie ucichła (networkidle) – możliwe doładowywane elementy"
  ]
}
```

| Pole | Znaczenie |
|---|---|
| `schema_version` | Wersja formatu. Zmiana niekompatybilna = podbicie wersji i informacja dla zespołu. |
| `requested_url` / `final_url` | Adres podany i adres końcowy po przekierowaniach. **Do wyników audytu używamy `final_url`.** |
| `http_status` | Kod HTTP głównego dokumentu; `null`, gdy strona nie wczytała się w limicie czasu. |
| `fetched_at` | Czas pobrania, ISO 8601 w UTC. |
| `title`, `lang` | `<title>` i atrybut `lang` z `<html>` (pusty napis, gdy brak – to też błąd WCAG 3.1.1). |
| `robots.status` | `ok` (reguły odczytane), `missing` (4xx – brak ograniczeń), `unreachable` (5xx/brak połączenia – strony nie skanujemy), `ignored` (sprawdzanie wyłączone). |
| `links.internal` | Podstrony tej samej witryny dozwolone przez robots.txt, bez duplikatów i fragmentów `#`. `www.` jest ignorowane, poddomeny (np. `bip.gmina.pl`) są zewnętrzne. |
| `links.blocked_by_robots` | Podstrony wewnętrzne zablokowane w robots.txt. |
| `links.documents` | Linki do PDF/DOC/DOCX/ODT/XLS itd. (do audytu dokumentów, F25/F26). |
| `links.external_count` | Liczba różnych linków zewnętrznych. |
| `cookie_banner` | Obsługa banera zgody: `checked` (czy sprawdzano), `detected`, `dismissed`, `method` (`selector` – znany system zgód, `text` – po napisie przycisku), `button_text`, `frame_url` (gdy baner był w iframe). Opis niżej. |
| `files` | Nazwy plików w folderze migawki. |
| `warnings` | Uwagi z renderowania (timeout, przycięty zrzut, kod HTTP >= 400 itd.). |

### 1.4. Baner cookies
Crawler zamyka baner zgody przyciskiem **odrzucenia** albo „tylko niezbędne” – nigdy „akceptuj wszystkie”. Dzięki temu zrzut, DOM i dalsze analizy (alt, linki, kontrast, fokus) dotyczą treści strony, a nie zasłaniającego ją banera. Przed zamknięciem zapisywany jest `screenshot-baner.*`, a wynik trafia do `cookie_banner` w `meta.json` – sam baner też podlega audytowi dostępności.

Gdy baner nie ma opcji odrzucenia (np. tylko „Akceptuję”), zostaje na stronie: `detected: true`, `dismissed: false` i ostrzeżenie w `warnings`.

Stan na migawkach testowych: zamknięty na pb.edu.pl, bialystok.pl, gov.pl i x-kom.pl; na wasilkow.pl jest tylko przycisk „Akceptuję”, więc baner zostaje.

**Ustalenie z osobą 2:** axe-core działa na stronie **po** zamknięciu banera (tak działa `audytor-scan`). Jeśli baner nie dał się zamknąć, axe sprawdza go razem ze stroną. Osobny audyt samego banera (stan przed zamknięciem) – propozycja: sprint 3–4, razem z F8 (test fokusu, bo baner musi być obsługiwalny klawiaturą). Na razie można go sprawdzić ręcznie: `audytor-scan URL --keep-cookie-banner`.

### 1.5. Praca na żywej stronie (dla axe-core i testu fokusu)
Migawki służą do pracy równoległej. W docelowym przebiegu „skanuj adres” axe-core i test fokusu działają na **tej samej otwartej stronie**, którą wyrenderował crawler:
```python
from audytor.crawler import Renderer

with Renderer() as renderer:
    with renderer.open("https://www.gov.pl/") as opened:
        wynik_axe = uruchom_axe(opened.page)      # opened.page to playwright.sync_api.Page
        migawka = renderer.capture(opened)        # DOM, zrzut, linki z tej samej sesji
```

### 1.6. Znane ograniczenia
- Baner cookies jest rozpoznawany po typowych napisach przycisków i popularnych systemach zgód – na nietypowych stronach może zostać na zrzucie (zawsze z ostrzeżeniem w `warnings`).
- Crawling wielu podstron (sekcja 1.7) idzie po linkach `<a href>`, a z opcją `use_sitemap` także po `sitemap.xml`.

### 1.7. Crawling wielu podstron: `crawl.json` (sprint 2, mapa witryny – sprint 3)
Crawler z opcją `--crawl` (albo `SiteCrawler` z kodu) zapisuje w folderze witryny migawki odwiedzonych stron (format jak wyżej) i plik `crawl.json` – listę stron z wynikiem crawlowania. Instrukcja: [crawler.md](crawler.md).

```json
{
  "schema_version": "1.1",
  "start_url": "https://www.wasilkow.pl/",
  "site_url": "https://www.wasilkow.pl/",
  "started_at": "2026-11-26T18:04:29+00:00",
  "finished_at": "2026-11-26T18:06:49+00:00",
  "stop_reason": "limit_stron",
  "options": {"max_depth": 2, "max_pages": 20, "delay_s": 1.0, "time_budget_s": null,
              "save_snapshots": true, "follow_error_pages": false, "use_sitemap": true, "sitemap_max_urls": 500},
  "summary": {"ok": 20, "blad": 0, "pominieta": 0, "nie_odwiedzone": 116,
              "zablokowane_robots": 0, "dokumenty": 2, "max_glebokosc": 1, "z_sitemap": 3},
  "pages": [
    {"url": "https://www.wasilkow.pl/", "depth": 0, "found_on": null, "status": "ok",
     "final_url": "https://www.wasilkow.pl/", "http_status": 200, "title": "Strona Główna - Urząd Miejski w Wasilkowie",
     "snapshot": "wasilkow-pl", "new_links": 132, "render_ms": 14329, "reason": null, "warnings": ["..."]}
  ],
  "not_visited": [{"url": "https://www.wasilkow.pl/pl/dla-turystow/", "depth": 1, "reason": "limit stron"}],
  "blocked_by_robots": [],
  "documents": ["https://www.wasilkow.pl/..."],
  "sitemap": {
    "files": [{"url": "https://www.wasilkow.pl/sitemap.xml", "status": "ok", "urls": 212, "error": null}],
    "urls": 212, "documents": 4, "dodane_do_kolejki": 85,
    "pominiete": {"inna_witryna": 0, "robots": 0, "ponad_limit": 0, "nieprawidlowy_adres": 0},
    "warnings": []
  }
}
```

| Pole | Znaczenie |
|---|---|
| `site_url` | Witryna, którą crawlowano – zwykle równa `start_url`; inna, gdy strona startowa przekierowuje na inną witrynę (np. `gmina.pl` -> `bip.gmina.pl`). Format pliku się nie zmienia (pole doszło w sprincie 2, `schema_version` bez zmian). |
| `stop_reason` | `kolejka_pusta` (odwiedzono wszystko w limicie głębokości), `limit_stron`, `limit_czasu`, `strona_startowa_niedostepna`, `dosc_adresow` (sprint 3, `enough_urls`: znaleziono dość adresów do skanu, dalszych stron nie wczytywano). Strona startowa jest wczytywana zawsze, także przy limicie czasu. |
| `pages[].status` | `ok` – strona wczytana (także z HTTP ≥ 400 – wtedy jej linków nie śledzimy); `blad` – nie udało się wczytać (timeout, plik zamiast strony); `pominieta` – świadomie pominięta (robots.txt, przekierowanie poza witrynę albo na już odwiedzoną stronę). Powód w `reason`. |
| `pages[].depth` / `found_on` | Głębokość (0 = strona startowa) i strona, na której znaleziono link. |
| `pages[].snapshot` | Nazwa folderu migawki w tym samym folderze co `crawl.json` (`null` przy `--no-snapshots` albo gdy strona nie jest `ok`). |
| `not_visited` | Adresy znalezione, ale nieodwiedzone (limit stron, czasu albo `dosc_adresow`) – dalsza część witryny: `{url, depth, found_on, reason}` (`found_on` od wersji 1.1). |
| `blocked_by_robots`, `documents` | Linki wewnętrzne zablokowane w robots.txt i linki do dokumentów (PDF, DOCX…) z całej przejrzanej części witryny (i z mapy witryny). |
| `sitemap` | Sprint 3, `schema_version` 1.1: odczyt map witryny (`use_sitemap`); `null` – nie czytano. `files[].status`: `ok`, `brak` (404 albo strona HTML zamiast mapy – to nie błąd), `blad`, `zablokowany` (robots.txt), `pominiety` (ponad limit plików). `dodane_do_kolejki` – adresy z mapy, których nie było w linkach strony startowej. Strony odwiedzone dzięki mapie mają `found_on: "sitemap.xml"` i głębokość 1; ich liczba to `summary.z_sitemap`. `warnings` – wszystko, co audytor powinien wiedzieć o mapie: błąd pliku (także nieprzewidziany), pusta mapa, wpisy bez `<loc>`, nieprawidłowe adresy, adresy wyłącznie innej witryny (np. stara domena urzędu), przekroczony limit. Błąd mapy nigdy nie przerywa crawlowania. Wersja 1.1 tylko dokłada pola – czytniki wersji 1.0 działają bez zmian. |

Lista podstron do skanu to strony `ok` z `http_status` < 400 – w kodzie `CrawlResult.page_urls()`.


## 2. Format wyniku audytu (axe-core, AI i heurystyki)
Każdy wykryty problem – niezależnie od tego, czy znalazł go axe-core, model AI czy własna heurystyka (np. test fokusu) – ma ten sam format (`Problem`). Problemy jednej podstrony trafiają do pliku `wynik.json` (`WynikStrony`) obok plików migawki. Kod: `src/audytor/wyniki/format.py`, zapis w bazie: [model-danych.md](model-danych.md).

```python
from audytor.wyniki import Problem, WynikStrony, zapisz_wynik, wczytaj_wynik
```

### 2.1. Pojedynczy problem (`Problem`)
| Pole | Typ | Znaczenie |
|---|---|---|
| `id` | string | Stały identyfikator (16 znaków hex) liczony z `url_podstrony`, `zrodlo`, `regula`, `selektor`. Ten sam problem w kolejnym skanie ma ten sam `id`. Liczy się sam – nie trzeba go podawać. |
| `url_podstrony` | string | `final_url` z migawki. |
| `zrodlo` | `"axe"` \| `"ai"` \| `"heurystyka"` | Kto wykrył problem – patrz 2.4. |
| `regula` | string | Id reguły axe (np. `image-alt`, `color-contrast`) albo testu AI. Proponowane nazwy testów AI: `ai-alt-tekst` (F9), `ai-cel-linku` (F10), `ai-naglowki` (F11), `ai-komunikaty-bledow` (F12), `ai-kontrast-obraz` (F13), `ai-fokus` (F8). |
| `kryteria_wcag` | lista stringów | Np. `["1.1.1"]`. **Lista**, bo jedna reguła może dotyczyć kilku kryteriów (np. `link-name` → `2.4.4` i `4.1.2`). Format `zasada.wytyczna.kryterium`. |
| `poziom_wcag` | `"A"` \| `"AA"` \| `"AAA"` \| null | Poziom kryterium; null dla reguł spoza WCAG. |
| `status` | `"blad"` \| `"do_weryfikacji"` \| `"odrzucony"` | `blad` – pewny błąd; `do_weryfikacji` – wymaga oceny człowieka; `odrzucony` – audytor uznał za fałszywy alarm. |
| `waga` | `"krytyczna"` \| `"powazna"` \| `"umiarkowana"` \| `"drobna"` \| null | Wpływ na użytkownika (odpowiedniki `impact` z axe: critical, serious, moderate, minor). |
| `selektor` | string | Selektor CSS elementu; `""` = cała strona. Element w iframe/shadow DOM: części rozdzielone ` >>> `. |
| `fragment_html` | string | Kod elementu, obcinany do 2000 znaków. |
| `opis` | string | Krótki opis problemu (po polsku). |
| `szczegoly` | string | Co dokładnie jest nie tak i jak poprawić. |
| `link_pomocy` | string \| null | Dokumentacja reguły. |
| `poziom_pewnosci` | float 0–1 \| null | AI i heurystyki: pewność oceny. axe: `1.0` dla błędów, `null` dla `do_weryfikacji`. |
| `uzasadnienie` | string \| null | Uzasadnienie oceny modelu AI (heurystyka – opcjonalnie). |
| `wykryto` | string | Czas wykrycia, ISO 8601 UTC. |

### 2.2. Plik `wynik.json` (`WynikStrony`)
```json
{
  "schema_version": "1.0",
  "url": "https://gmina-testowa.pl/",
  "requested_url": "https://gmina-testowa.pl",
  "http_status": 200,
  "sprawdzono": "2026-11-07T12:03:29+00:00",
  "narzedzia": {"audytor": "0.1.0", "axe-core": "4.12.1"},
  "migawka": "gmina-testowa-pl",
  "podsumowanie": {
    "liczba_problemow": 2,
    "wg_statusu": {"blad": 1, "do_weryfikacji": 1, "odrzucony": 0},
    "wg_wagi": {"krytyczna": 1, "powazna": 1, "umiarkowana": 0, "drobna": 0},
    "wg_zrodla": {"axe": 1, "ai": 1}
  },
  "ostrzezenia": [],
  "blad": null,
  "problemy": [
    {
      "id": "0b112c937ee80ff3",
      "url_podstrony": "https://gmina-testowa.pl/",
      "zrodlo": "axe",
      "regula": "image-alt",
      "kryteria_wcag": ["1.1.1"],
      "poziom_wcag": "A",
      "status": "blad",
      "waga": "krytyczna",
      "selektor": "img[src=\"a.png\"]",
      "fragment_html": "<img src=\"a.png\">",
      "opis": "Obrazy muszą mieć tekst alternatywny.",
      "szczegoly": "Napraw następujące elementy:\n  Element nie ma atrybutu alt. ...",
      "link_pomocy": "https://dequeuniversity.com/rules/axe/4.12/image-alt?application=axeAPI",
      "poziom_pewnosci": 1.0,
      "uzasadnienie": null,
      "wykryto": "2026-11-07T12:03:29+00:00"
    },
    {
      "id": "5b85f116bd688c95",
      "url_podstrony": "https://gmina-testowa.pl/",
      "zrodlo": "ai",
      "regula": "ai-alt-tekst",
      "kryteria_wcag": ["1.1.1"],
      "poziom_wcag": "A",
      "status": "do_weryfikacji",
      "waga": "powazna",
      "selektor": "img[src=\"herb.png\"]",
      "fragment_html": "<img src=\"herb.png\" alt=\"zdjęcie\">",
      "opis": "Tekst alternatywny nie opisuje obrazu.",
      "szczegoly": "Proponowany alt: „Herb gminy: złoty jeleń na czerwonym tle”.",
      "link_pomocy": null,
      "poziom_pewnosci": 0.82,
      "uzasadnienie": "Alt „zdjęcie” jest ogólnikowy; obraz przedstawia herb.",
      "wykryto": "2026-11-07T12:04:10+00:00"
    }
  ]
}
```
Pole `podsumowanie` jest wyliczane przy zapisie – przy odczycie się go nie podaje. Drugi problem to przykład, jak wynik modułu AI (osoba 3) wpisuje się w ten sam format.

### 2.3. Mapowanie wyników axe-core
Kod: `src/audytor/axe/mapowanie.py` (`axe_na_problemy`).

| axe-core | Wspólny format |
|---|---|
| jeden element (`node`) w regule | jeden `Problem` |
| `violations` | `status: "blad"`, `poziom_pewnosci: 1.0` |
| `incomplete` (axe nie umie rozstrzygnąć, np. tekst na obrazku tła) | `status: "do_weryfikacji"`, `poziom_pewnosci: null` |
| tag `wcag111`, `wcag1410` | `kryteria_wcag: ["1.1.1"]`, `["1.4.10"]` |
| tag `wcag2a` / `wcag21aa` | `poziom_wcag: "A"` / `"AA"` |
| `impact` critical / serious / moderate / minor | `waga` krytyczna / powazna / umiarkowana / drobna |
| `help`, `failureSummary`, `helpUrl` | `opis`, `szczegoly`, `link_pomocy` (komunikaty po polsku – tłumaczenie axe-core `pl`) |
| `target` | `selektor` |

Zakres reguł: tagi `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` (WCAG 2.0/2.1, poziomy A i AA). Wyniki `passes` i `inapplicable` nie są zapisywane.

### 2.4. Źródła wyników: axe, AI, heurystyka (decyzja ze sprintu 2)
| `zrodlo` | Kiedy | Przykłady |
|---|---|---|
| `"axe"` | Reguła axe-core. | `image-alt`, `color-contrast` |
| `"ai"` | Ocenę wydaje **model** (językowy lub wizyjny) – ocenia sens treści. | ocena altu (F9), cel linku (F10), kontrast na obrazie (F13) |
| `"heurystyka"` | Własne reguły **bez modelu** – deterministyczne, powtarzalne. | test fokusu – porównanie zrzutów (F8), tryb AI „same reguły” w CI (F9), sprawdzenia deklaracji (F18) |

Dlaczego osobne źródło: raport i audytor muszą wiedzieć, czy ocenę wydał model (może „zmyślać”, zależy od wersji
modelu i promptu), czy powtarzalna reguła. Heurystyka nie wymaga też GPU ani klucza API, więc działa w CI.

Zasady dla `"ai"`:
- `status: "do_weryfikacji"` – wyniki AI nigdy nie są twardymi błędami (definicja projektu).
- `poziom_pewnosci` obowiązkowy (0–1), `uzasadnienie` – krótko, po polsku.
- Gdy model uzna, że element jest w porządku, **nie** tworzymy problemu.
- `selektor` – ten sam co w wyniku axe dla tego elementu, jeśli to możliwe; ułatwi łączenie wyników w raporcie.

Zasady dla `"heurystyka"`:
- `poziom_pewnosci` obowiązkowy (0–1) – jak bardzo reguła jest pewna (np. fokus: brak zmiany 0.9, słaba zmiana 0.6).
- `status: "do_weryfikacji"` domyślnie. `"blad"` tylko wtedy, gdy reguła jest jednoznaczna i zespół to uzgodni
  (np. brak deklaracji dostępności na stronie podmiotu publicznego).
- Moduł AI w trybie bez modelu („same reguły”) zapisuje wyniki jako `"heurystyka"`, nie `"ai"` – ta sama `regula`,
  inne źródło, więc i inny `id` (wyniki z modelem i bez modelu się nie nadpisują).

### 2.5. Wersjonowanie
`schema_version` jak w migawkach: zmiana niekompatybilna = podbicie pierwszej cyfry i informacja dla zespołu. `wczytaj_wynik` odrzuca pliki z inną główną wersją.

| Wersja | Zmiana |
|---|---|
| 1.0 | Sprint 1. |
| 1.1 | Sprint 2: źródło `"heurystyka"`; pole `blad` w `WynikStrony` – podstrona **nie** została sprawdzona (np. `"Pominięto zgodnie z robots.txt – …"`), wtedy `problemy` jest puste. Pliki 1.0 wczytują się bez zmian. |

### 2.6. Wyniki fokusu i deklaracji
Pełne wyniki tych testów nie mieszczą się w formacie `Problem` (kroki Tab, mapa fokusu; adres deklaracji,
identyfikatory a11y-*), więc w bazie mają własne tabele (migracja 0002, [model-danych.md](model-danych.md)):
- **fokus** – `WynikFokusu.to_dict()` (osoba 4) przy podstronie: `audytor.db.zapisz_wynik_fokusu(sesja, podstrona, wynik)`.
  Problemy z `wynik["problemy"]` trafiają też do zwykłej listy problemów podstrony (`zrodlo: "heurystyka"`).
- **deklaracja** – `DeclarationResult.to_dict()` (osoba 5) przy skanie: `audytor.db.zapisz_wynik_deklaracji(sesja, skan, wynik)`.
  Wynik walidatora F18 (v2 od sprintu 3) jest w `wynik["walidacja"]` – format: [deklaracja.md](deklaracja.md#walidator-f18).
  Worker zapisuje go sam (`audytor.deklaracja.sprawdz_deklaracje`).

### 2.7. Podsumowanie witryny: problemy z szablonu strony (sprint 3)
Ten sam błąd w nagłówku, menu czy stopce występuje na każdej podstronie. Podsumowanie skanu łączy takie powtórzenia
w **grupy szablonu**, żeby raport pokazał je raz („na 18 z 20 podstron”), a nie 20 razy. Problemy w bazie i w
`wynik.json` się nie zmieniają – to dodatkowy widok. Kod: `src/audytor/wyniki/szablon.py` (`podsumuj_witryne`),
dla skanu z bazy `audytor.db.podsumowanie_witryny(skan)`, w API: `GET /skany/{id}/wyniki` → pole `podsumowanie`.

Problem jest „z szablonu”, gdy ta sama reguła (i źródło) na tym samym elemencie występuje na co najmniej połowie
sprawdzonych podstron, ale nie mniej niż na 2 (`prog_stron`). Ten sam element: ten sam selektor CSS **albo** ten sam
kod HTML elementu (bez różnic w białych znakach i oznaczeniu aktywnej pozycji menu – `aria-current`, klasy
`active`, `current`…). Pomijane są podstrony z `blad` i problemy `odrzucony`.

```json
{
  "liczba_podstron": 5,
  "prog_stron": 3,
  "problemy": {"razem": 309, "z_szablonu": 23, "unikalne": 286, "po_zgrupowaniu": 291},
  "szablon": [
    {"zrodlo": "axe", "regula": "image-alt", "opis": "Obrazy muszą mieć tekst alternatywny.",
     "kryteria_wcag": ["1.1.1"], "poziom_wcag": "A", "waga": "krytyczna", "status": "blad",
     "selektor": ".YouTubeLogo > img", "fragment_html": "<img src=\"/projects/www_wasilkow/img/youtube_icon.png\">",
     "link_pomocy": "https://dequeuniversity.com/rules/axe/4.12/image-alt?application=axeAPI&lang=pl",
     "liczba_stron": 5, "udzial": 1.0, "strony": ["https://www.wasilkow.pl/", "..."], "klucze": ["…", "…"]}
  ],
  "podstrony": [{"url": "https://www.wasilkow.pl/surfer/index/login", "problemy": 6, "z_szablonu": 5, "unikalne": 1}]
}
```

| Pole | Znaczenie |
|---|---|
| `problemy.razem` / `z_szablonu` / `unikalne` | Wszystkie wystąpienia problemów na sprawdzonych podstronach / te w grupach szablonu / reszta. |
| `problemy.po_zgrupowaniu` | Ile pozycji ma raport, gdy każda grupa szablonu to jedna pozycja: `len(szablon) + unikalne`. |
| `szablon[]` | Grupy od najpoważniejszej wagi, potem od największej liczby podstron. `waga` – najpoważniejsza z wystąpień, `status` – `blad`, jeśli choć raz był błędem. `klucze` – `id` problemów z grupy (do zaznaczenia ich w raporcie). |
| `podstrony[]` | Dla każdej sprawdzonej podstrony: ile problemów ma, ile z nich to szablon, ile własnych. |
