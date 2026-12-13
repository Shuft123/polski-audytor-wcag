# Moduł crawlera (`audytor.crawler`)

Osoba 1, sprinty 1–2. Funkcjonalności: F3 (renderowanie JS, DOM, zrzuty), F2 (robots.txt, tempo zapytań), F1 w wersji okrojonej (linki wewnętrzne z jednej strony).
Format wyników: [kontrakt-danych.md, sekcja 1](kontrakt-danych.md#1-format-migawki-strony-crawler---reszta).

## Instalacja (jednorazowo)

Wymagany Python 3.11+. W głównym folderze repozytorium:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m playwright install chromium
```

Jeśli PowerShell blokuje `Activate.ps1`, można pominąć aktywację i wywoływać Pythona wprost: `.\.venv\Scripts\python.exe -m ...`.

## Uruchamianie

```powershell
# jedna strona -> tests/data/snapshots/pb-edu-pl/
python -m audytor.crawler https://pb.edu.pl/

# kilka stron, własny folder wyjściowy
python -m audytor.crawler https://pb.edu.pl/ https://www.gov.pl/ --out wyniki

# adresy z pliku (jak migawki testowe w repo)
python -m audytor.crawler --urls-file tests/data/strony-testowe.txt --jpeg --no-mhtml

# pełne migawki z kopią offline (MHTML) do pracy lokalnej – poza repozytorium
python -m audytor.crawler --urls-file tests/data/strony-testowe.txt --out migawki-lokalne
```

Po `pip install -e .` działa też krótsza komenda `audytor-crawl ...`.

| Opcja | Domyślnie | Opis |
|---|---|---|
| `--out DIR` | `tests/data/snapshots` | folder wyjściowy |
| `--name NAZWA` | z adresu | nazwa folderu migawki (tylko przy jednym adresie) |
| `--urls-file PLIK` | – | adresy z pliku, jeden w linii, `#` = komentarz |
| `--delay S` | `1` | pauza między stronami tej samej witryny; jeśli robots.txt ma `Crawl-delay`, brana jest większa wartość |
| `--timeout S` | `30` | limit wczytania strony |
| `--viewport WxH` | `1366x768` | rozmiar okna przeglądarki |
| `--max-height PX` | `15000` | maks. wysokość zrzutu; dłuższe strony są przycinane |
| `--jpeg` | PNG | zrzut w JPEG (kilka razy mniejszy) |
| `--no-mhtml` | zapisuje | bez kopii offline `page.mhtml` |
| `--no-scroll` | przewija | nie przewijaj strony (obrazki „lazy” mogą się nie wczytać) |
| `--ignore-robots` | sprawdza | pomija robots.txt – **tylko dla własnych stron testowych** |
| `--keep-cookie-banner` | zamyka | nie zamykaj banera cookies (gdy audytujemy sam baner) |
| `--headed` | ukryta | pokazuje okno przeglądarki (przydatne przy debugowaniu) |
| `--channel msedge` / `chrome` | Chromium z Playwrighta | używa Edge'a lub Chrome'a zainstalowanego w systemie (obejście, gdy pełny Chromium z Playwrighta nie startuje – patrz niżej) |

Kod wyjścia: `0` – wszystkie strony zapisane, `1` – co najmniej jedna pominięta lub z błędem, `2` – złe argumenty, `3` – nie udało się uruchomić przeglądarki.

## Jak to działa

1. Adres jest normalizowany i sprawdzany w robots.txt (RFC 9309: 4xx = brak ograniczeń, 5xx/brak połączenia = nie skanujemy). Crawler przedstawia się jako `PolskiAudytorWCAG/<wersja>` i respektuje reguły dla tej nazwy oraz `*`.
2. Chromium (Playwright) otwiera stronę, czeka na `load`, potem do 5 s na wyciszenie sieci, przewija stronę (obrazki „lazy”) i odczekuje 1 s.
3. Baner cookies: przez maks. 2 s szukany jest baner zgody (część stron pokazuje go z opóźnieniem albo dopiero po przewinięciu). Jeśli jest, zapisywany jest zrzut okna z banerem, a baner zamykany przyciskiem **odrzucenia / tylko niezbędne** – nigdy „akceptuj wszystkie”. Przycisk rozpoznawany jest po identyfikatorach popularnych systemów zgód (OneTrust, Cookiebot, Didomi, CookieYes…) albo po napisie („Odrzuć”, „Odrzucam niewymagane”, „Akceptuję wymagane”, „Tylko niezbędne”…) i tylko wewnątrz elementu, który mówi o cookies/prywatności. Szczegóły: `src/audytor/crawler/cookies.py`.
4. Zapisywane są: DOM z dopisanym `<base href>`, zrzut całej strony, opcjonalnie MHTML, oraz `meta.json` z linkami wewnętrznymi (podzielonymi na dozwolone/zablokowane przez robots.txt), linkami do dokumentów i wynikiem obsługi banera.
5. Błąd jednej strony nie przerywa pozostałych – jest wypisywany, a kod wyjścia to `1`.

Crawling wielu podstron opisuje sekcja [Crawling wielu podstron](#crawling-wielu-podstron-sprint-2-f1-v1--f2).

## Crawling wielu podstron (sprint 2, F1 v1 + F2)

Z opcją `--crawl` crawler przechodzi witrynę od podanej strony po linkach wewnętrznych:

```powershell
# do 20 podstron, głębokość 2 -> wyniki/crawl/wasilkow-pl/ (folder poza repozytorium)
python -m audytor.crawler https://www.wasilkow.pl/ --crawl --depth 2 --max-pages 20 --jpeg --no-mhtml

# tylko lista podstron (crawl.json), bez migawek – kilka razy szybciej
python -m audytor.crawler https://www.wasilkow.pl/ --crawl --max-pages 50 --no-snapshots
```

| Opcja | Domyślnie | Opis |
|---|---|---|
| `--crawl` | wyłączone | przejdź witrynę od podanej strony |
| `--depth N` | `2` | głębokość: `0` = tylko strona startowa, `1` = + linki z niej, `2` = + linki z tamtych… (maks. 10) |
| `--max-pages N` | `20` | ile stron najwyżej odwiedzić, łącznie ze startową i nieudanymi (maks. 500) |
| `--max-time S` | bez limitu | limit czasu crawlowania |
| `--no-snapshots` | migawki | tylko `crawl.json` z listą podstron |
| `--sitemap` | wyłączone | dołóż adresy z mapy witryny (`sitemap.xml`) – opis niżej |
| `--fast` | wyłączone | szybkie odkrywanie: jak `--no-snapshots`, a do tego bez obrazków, czcionek, multimediów i przewijania |
| `--delay S` | `1` | pauza między stronami tej samej witryny (albo `Crawl-delay` z robots.txt, jeśli większy) |

Wynik: folder `--out`/`<witryna>/` (domyślnie `wyniki/crawl/`, jest w `.gitignore`) z migawką każdej strony
(ten sam format co zawsze) i plikiem **`crawl.json`** – format w [kontrakcie danych, sekcja 1.7](kontrakt-danych.md).

**Zasady:**
- Kolejność **wszerz** (BFS): najpierw strona startowa, potem wszystkie jej linki, potem ich linki itd.
- **Tylko ta sama witryna:** `www.` bez znaczenia, poddomeny (np. `bip.gmina.pl`) to inne witryny.
- **Deduplikacja:** adresy bez `#…`, bez parametrów śledzących (`utm_*`, `fbclid`, `gclid`…), a `http://`/`https://`
  i z `www.`/bez `www.` to ta sama strona; po wczytaniu także adres końcowy – dwa linki przekierowujące na tę samą stronę
  dają jedną stronę.
- **Strona startowa przekierowuje na inną witrynę** (np. stara domena urzędu -> nowa, `gmina.pl` -> `bip.gmina.pl`):
  crawlowana jest witryna docelowa (`site_url` w `crawl.json`, ostrzeżenie przy stronie startowej).
- **robots.txt dla każdej podstrony:** linki zablokowane nie trafiają do kolejki (lista w `crawl.json`), a do
  zablokowanej strony nie jest wysyłane żadne zapytanie. Strona startowa zablokowana = koniec crawlowania.
- **Limit tempa (F2):** między stronami tej samej witryny `--delay` albo `Crawl-delay`, jeśli większy.
- **Błąd jednej strony nie przerywa crawlowania** (timeout, plik zamiast strony, przekierowanie poza witrynę).
  Linków ze stron z kodem HTTP ≥ 400 nie śledzimy.
- Kod wyjścia: `0` – crawl wykonany (nawet gdy część podstron miała błędy), `1` – strona startowa niedostępna.

### Mapa witryny i szybkie odkrywanie (sprint 3)

Tryb „witryna” (skan całej małej witryny w tle) najpierw **odkrywa podstrony**, a dopiero potem je skanuje.
Do odkrywania wystarczą linki, więc:

```powershell
# lista podstron jak najszybciej + adresy z mapy witryny
python -m audytor.crawler https://www.wasilkow.pl/ --crawl --fast --sitemap --max-pages 20
```

- **`--fast`** – Renderer z `discovery_options()`: przeglądarka nie pobiera obrazków, czcionek ani multimediów,
  nie przewija strony, nie zamyka banera cookies i krócej czeka na wyciszenie sieci. JavaScript i CSS działają,
  więc menu budowane skryptem dalej daje linki. Bez migawek (zrzut byłby bez obrazków) – tylko `crawl.json`.
- **`--sitemap`** – po stronie startowej crawler czyta mapę witryny: adresy z wierszy `Sitemap:` w robots.txt, a gdy
  ich nie ma – `/sitemap.xml`. Obsługuje indeks map (`<sitemapindex>`), pliki `.xml.gz` i mapę tekstową.
  Adresy z mapy trafiają do kolejki **po** linkach ze strony startowej, z głębokością 1 i `found_on: "sitemap.xml"`
  – uzupełniają to, do czego nie prowadzi żaden link (stare aktualności, strony spoza menu). Dalej obowiązują te same
  zasady: ta sama witryna, robots.txt, limit stron i tempa (każdy plik mapy to też zapytanie z pauzą).
  Dokumenty (PDF, DOC…) z mapy trafiają do `documents`. Limity: 500 adresów, 10 plików mapy, 10 MB na plik.
- **Nietypowe i zepsute mapy:** mapę owiniętą w dodatkowy element (np. `<xml><urlset>…` na wasilkow.pl) czytamy
  normalnie. Brak mapy (404 albo strona HTML zamiast mapy) to nie błąd. Każdy inny problem – zepsuty plik, nieznany
  format, pusta mapa, wpisy bez `<loc>`, nieprawidłowe adresy, adresy tylko innej witryny, a także błąd
  nieprzewidziany – daje ostrzeżenie w `crawl.json` (`sitemap.warnings`) i w terminalu, a crawlowanie idzie dalej
  po linkach. Mapa jest dodatkiem: nigdy nie przerywa pracy, ale też nigdy nie zawodzi po cichu.
- Przy `--depth 0` mapy nie czytamy (tylko strona startowa).

**Z kodu** (np. worker w sprincie 3 – lista podstron do skanu, axe w tej samej sesji przeglądarki):

```python
from audytor.crawler import Renderer, SiteCrawler, CrawlOptions

with Renderer() as renderer:
    crawler = SiteCrawler(renderer, CrawlOptions(max_depth=2, max_pages=20, save_snapshots=False))
    wynik = crawler.crawl("https://www.wasilkow.pl/")
    wynik.page_urls()          # sprawdzone podstrony (HTTP < 400), np. do parametry["podstrony"] skanu

# szybkie odkrywanie z mapą witryny (tryb „witryna”) – wspólny limit tempa ze skanem
import time
from audytor.crawler import RateLimiter, discovery_options

with Renderer(discovery_options()) as renderer:
    limiter = RateLimiter(1.0, clock=time.time)          # zegar ścienny – czas przenoszony przez bazę
    opcje = CrawlOptions(max_depth=2, max_pages=20, save_snapshots=False, use_sitemap=True)
    wynik = SiteCrawler(renderer, opcje, limiter=limiter).crawl("https://www.wasilkow.pl/", out_dir=folder_skanu)
    wynik.to_dict()            # -> audytor.db.zapisz_odkrywanie(sesja, skan, ...) – podstrony „oczekuje”

    # albo od razu axe/fokus na każdej stronie, bez ponownego renderowania:
    crawler.crawl("https://www.wasilkow.pl/", on_page=lambda opened, strona: uruchom_axe(opened.page))
```

## Odkrywanie podstron w skanie witryny (sprint 3, `worker/odkrywanie.py`)

Pierwszy krok skanu w trybie „witryna” (`{"tryb": "witryna", "glebokosc": 2, "max_podstron": 20}`). Zadanie
kolejki (osoba 6) woła zwykłą funkcję, bez Celery:

```python
from audytor.worker.odkrywanie import OdkrywanieNieudane, odkryj_podstrony

try:
    liczba = odkryj_podstrony(sesje, skan_id, ustawienia)   # nowe podstrony „oczekuje” w bazie
except OdkrywanieNieudane as exc:
    skan.opis_bledu = str(exc)                               # opis po polsku, np. „Strona startowa … zablokowana w robots.txt”
```

| Co | Jak |
|---|---|
| Parametry | `glebokosc` (domyślnie 2, 0–5), `max_podstron` (domyślnie 20, 1–50, ze stroną startową). Złe wartości są przycinane, `podstrony` pomijane. |
| Przeglądarka | `renderer_odkrywania` – `discovery_options()`: bez migawek, obrazków, czcionek i przewijania. Mapa witryny zawsze włączona. |
| Ile stron wczytuje | Tylko tyle, ile trzeba, żeby znać `max_podstron` adresów (`enough_urls`). Na typowej witrynie gminy wystarcza sama strona startowa – reszta adresów to linki z niej, bez wczytywania (skan i tak otworzy każdą podstronę). |
| Kolejność podstron | Strona startowa, linki z niej, linki z kolejnych stron (wszerz), na końcu adresy z mapy witryny. |
| Zapis | `wyniki/skan-<id>/crawl.json` (pełny wynik) i baza przez `zapisz_odkrywanie`: podstrony `oczekuje` z głębokością i stroną z linkiem, `skan.dokumenty`, `skan.odkrywanie` (podsumowanie: `site_url`, `stop_reason`, `wybrane`, mapa witryny), `skan.ostatnie_zapytanie`. |
| Limit czasu | `budzet_s` albo `ustawienia.odkrywanie_s` (AUDYTOR_ODKRYWANIE_S), domyślnie 120 s. Po jego upływie – to, co już odkryte (`stop_reason: limit_czasu`), nie wyjątek. Crawler sprawdza czas między stronami, więc może go przekroczyć o czas wczytania jednej strony – limit zadania kolejki powinien mieć zapas. |
| Ponowne wywołanie | Bezpieczne (kolejka z acks_late): znane adresy pomijane, łącznie najwyżej `max_podstron` podstron, `crawl.json` nadpisywany. |
| Błędy | `OdkrywanieNieudane`: strona startowa niedostępna, z błędem HTTP (np. 404 – zwykle literówka w adresie), zablokowana w robots.txt, robots.txt nieosiągalny, przeglądarka nie wstała, brak skanu. Statusu skanu funkcja nie zmienia. |
| Przekierowanie startowej | Na inną witrynę (np. `gmina.pl` -> `bip.gmina.pl`): crawlowana jest witryna docelowa, `skan.odkrywanie["site_url"]` ją wskazuje, a `ostatnie_zapytanie` dotyczy jej hosta. |

**Ograniczenie (do zrobienia w kolejnym sprincie):** podstrony to próba „najbliższych” stron – głównie z menu
strony startowej – a nie próba reprezentatywna w rozumieniu WCAG-EM (strony kluczowe, po jednej z każdego typu
szablonu, strony losowe). Dobór próby będzie osobnym krokiem po odkrywaniu; zapis podstron się nie zmieni.

## Użycie z innych modułów

```python
from audytor.crawler import Renderer, RenderOptions, save_snapshot

with Renderer(RenderOptions(screenshot_type="jpeg")) as renderer:
    # a) tylko migawka
    snapshot = renderer.render("https://pb.edu.pl/")
    save_snapshot(snapshot, "wyniki")

    # b) żywa strona, np. dla axe-core (osoba 2) albo testu fokusu (osoba 4)
    with renderer.open("https://pb.edu.pl/") as opened:
        page = opened.page                    # playwright.sync_api.Page
        ...                                   # uruchom axe / naciskaj Tab
        snapshot = renderer.capture(opened)   # migawka z tej samej sesji
```

Wyjątki: `RobotsDisallowedError` (strona zablokowana w robots.txt), `RenderError` (nie udało się otworzyć strony).

Odczyt gotowej migawki: `audytor.crawler.load_meta("tests/data/snapshots/gov-pl")`.

## Testy

```powershell
python -m pytest                    # wszystkie testy (ok. 20 s)
python -m pytest -m "not browser"   # tylko testy bez przeglądarki (np. w CI bez Chromium)
```

- `tests/crawler/test_crawl.py` – crawling wielu podstron: limit tempa (zegar podmieniony w teście), parametry śledzące,
  a w przeglądarce cała lokalna witryna z pułapkami (przekierowania, duplikaty, link poza witrynę, plik do pobrania,
  strona 404, robots.txt, limity głębokości i liczby stron, `Crawl-delay`, hak `on_page`, tryb `--crawl`).
- `tests/crawler/test_links.py`, `test_robots.py`, `test_snapshot.py`, `test_cookies.py` – logika bez sieci i bez przeglądarki (m.in. które napisy przycisków są uznawane za „odrzuć”).
- `tests/crawler/test_render_browser.py` – cały przebieg w prawdziwym Chromium na lokalnym serwerze HTTP (bez internetu): robots.txt, CLI, banery cookies (odrzucenie, baner bez opcji odrzucenia, baner z opóźnieniem, przycisk „Odrzuć” poza banerem). Pomijany automatycznie, gdy Chromium nie jest zainstalowany.

Do CI (osoba 6): przed testami potrzebne `python -m playwright install --with-deps chromium`, inaczej testy `browser` zostaną pominięte.

## Rozwiązywanie problemów

- **`Executable doesn't exist ...`** – brak przeglądarki: `python -m playwright install chromium`.
- **`--headed` nie startuje** (np. `spawn UNKNOWN`, w dzienniku zdarzeń Windows błąd SideBySide), a bez `--headed` wszystko działa – tryb bez okna używa osobnej, lżejszej przeglądarki (`chromium_headless_shell`). Obejście: `--headed --channel msedge`.
- **Kod wyjścia `3`** – przeglądarka w ogóle się nie uruchomiła; komunikat podpowiada, co zrobić.
- **U asystenta AI (np. Claude z Desktop Commanderem) testy przechodzą, a w Twoim terminalu nie** – aplikacja ze Sklepu Microsoft ma prywatną kopię `AppData\Local`, więc przeglądarki zainstalowane z jej poziomu są niewidoczne dla zwykłego terminala. Zainstaluj je we własnym terminalu: `.\.venv\Scripts\python.exe -m playwright install chromium`.

## Znane ograniczenia

- Baner cookies bez opcji odrzucenia (np. wasilkow.pl – tylko „Akceptuję”) zostaje na zrzucie; nietypowe banery mogą nie zostać rozpoznane. Zawsze jest wtedy ostrzeżenie w `warnings`.
- Crawling idzie po linkach `<a href>` (i opcjonalnie `sitemap.xml`) – nie widzi linków tworzonych dopiero po
  kliknięciu (menu rozwijane JS-em zwykle i tak ma linki w DOM-ie).
- Każda podstrona to nowa sesja przeglądarki, więc baner cookies jest zamykany na każdej stronie od nowa
  (około 5–7 s na stronę). Kolejka skanów w tle i ponawianie – sprint 3 (F4).
- Poddomeny (np. `bip.gmina.pl`) traktowane są jako osobne witryny.
- Niektóre strony zgłaszają absurdalną wysokość (np. bialystok.pl z otwartym banerem: ponad 33 mln px) – zrzut jest wtedy przycinany do `--max-height`.
