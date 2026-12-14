# Moduł AI – ocena tekstu alternatywnego (F9, kryterium 1.1.1)

Osoba 3: Tomasz Chodorowski. Sprint 1: prototyp w notebooku. Sprint 2: moduł `src/audytor/ai/`.
Sprint 3: ocena w każdym skanie (krok workera), pewność ze zgodności odpowiedzi i cache (F15), opis obrazu
od osoby 4. Cel linku (F10): [ai-cel-linku.md](ai-cel-linku.md).

## Sprint 3: ocena altów w skanie (krok `alt`), F15

**Krok workera** `src/audytor/worker/kroki/alt.py` – po axe-core na każdej podstronie, na DOM z migawki
(bez ponownego wczytania strony):
1. obrazy z `dom.html`; pomijane: ukryte, bez atrybutu alt (zgłasza axe-core `image-alt`), powtórzenia;
2. reguły – zawsze, także bez modelu (wyniki `"heurystyka"`);
3. reszta do modelu, jeśli jest włączony – najwyżej `alt_max_obrazow` na podstronę i tylko, gdy do końca
   budżetu skanu zostało > 90 s (czas na fokus i kolejne podstrony); nieocenione obrazy → ostrzeżenie podstrony;
4. błąd modelu nie tworzy problemu; po 2 błędach z rzędu (Ollama wyłączona, Tailscale nie działa) model jest
   wyłączany do końca skanu – reszta podstron na samych regułach, zamiast czekać na timeout przy każdym obrazie.

**Włączanie** – parametry skanu mają pierwszeństwo przed zmiennymi środowiskowymi:

| Parametr skanu (`parametry`) | Zmienna | Domyślnie | Znaczenie |
|---|---|---|---|
| `alt_model` | `AUDYTOR_AI_W_SKANIE` | `false` | ocena modelem (wyłączona = same reguły, jak w CI i domyślnym docker-compose) |
| `alt_max_obrazow` | – | 20 | ile obrazów na podstronę może trafić do modelu (maks. 200) |
| `alt_potwierdzenia` | – | 2 | dodatkowe zapytania, gdy model zgłasza problem (0–4) |
| `alt_wizja` | `AUDYTOR_AI_WIZJA_W_SKANIE` | `false` | opis obrazu modelem wizyjnym osoby 4 (tylko z `alt_model`) |
| `alt_max_wizja` | – | 10 | ile obrazów na podstronę dostaje opis (maks. 50) |
| – | `AUDYTOR_AI_CACHE` | (pamięć) | plik SQLite cache ocen, np. `wyniki/ai-cache.sqlite` |

Przykład – skan z modelem na serwerze przez Tailscale (worker z `AUDYTOR_AI_URL=http://100.98.93.75:11434/v1`):
```
curl -X POST http://localhost:8000/skany -H "Content-Type: application/json" -d "{\"url\": \"https://www.wasilkow.pl/\", \"parametry\": {\"alt_model\": true}}"
```

**Pewność (F15).** Liczba wpisywana przez model była zawsze 1.0, więc w skanie jej nie używamy. Zamiast niej:
pierwsze zapytanie z niską temperaturą; **gdy model zgłasza problem**, pytamy jeszcze `alt_potwierdzenia` razy
z temperaturą 0,7. Kategoria = większość odpowiedzi, `poziom_pewnosci` = odsetek zgodnych (nieudane zapytania
liczą się jako niezgodne). Poniżej 0,6 błąd zamienia się w „do weryfikacji”, a gdy większość mówi „ok”,
problem znika – potwierdzenia **odcinają część fałszywych alarmów**. Obrazy ocenione jako poprawne kosztują
jedno zapytanie (i tak nie tworzą problemu), więc koszt rośnie tylko dla zgłoszonych obrazów.
Pomiar na zestawie: `python -m audytor.ai ewaluacja tests/data/alt/alt_testy.jsonl --potwierdzenia 2`.

**Cache (F15)** `audytor.ai.cache`: klucz = rodzaj oceny + wersja promptu + model + pełny prompt + liczba potwierdzeń.
Logo, stopka i menu powtarzają się na każdej podstronie – model ocenia je raz na skan (i raz na kolejne skany,
jeśli ustawiono `AUDYTOR_AI_CACHE`). Zmiana promptu albo modelu = nowy klucz. Do cache trafiają tylko pełne oceny – bez błędu modelu i bez
nieudanych potwierdzeń (inaczej zaniżona pewność po chwilowej awarii serwera zostałaby na stałe; recenzja PR #45).
Wyniki z cache nie zużywają limitów `alt_max_obrazow` / `linki_max` ani budżetu czasu – kolejne skany tej samej
witryny oceniają kolejne obrazy. Limit czasu zadania Celery (`SoftTimeLimitExceeded`) przerywa ocenę od razu.

**Model wizyjny (osoba 4).** Przy `alt_wizja` krok otwiera stronę raz na podstronę (`ctx.otworz`, ten sam limit tempa)
i dla obrazów, których reguły nie rozstrzygnęły, pyta model wizyjny, czy alt pasuje do obrazu. „Nie” od razu tworzy
problem, pozostałe obrazy dostają opis → `obraz_opis` w prompcie ([ai-wizja-fokus.md, sekcja 7](ai-wizja-fokus.md)).
Sprawdzane są: niepusty alt (czy pasuje do obrazu?) i pusty alt **poza linkiem** (dekoracja czy treść? – uzgodnione
w recenzji PR #31). Pusty alt w linku rozstrzygają reguły po tekście linku. Uwaga: `zrzut_elementu` pobiera plik
obrazu przez `page.request.get` – poza limitem tempa; dlatego limit `alt_max_wizja`.
Ewaluacja z prawdziwymi opisami (sprint 3): Bielik kwestionuje 13/13 niepasujących altów, ale kategorię
`niezgodny_z_obrazem` wybiera w 2–3, zwykle daje `zbyt_ogolny` – do poprawy w prompcie v4.

**Karta 8 GB:** Bielik (6,7 GB) i Gemma (3,3 GB) się wymieniają , więc najpierw
padają wszystkie pytania do Gemmy, a potem do Bielika: jedno przełączenie na podstronę zamiast jednego na obraz.


## Moduł w repo (sprint 2)
```
pip install -e ".[ai]"                                              # biblioteka openai (tylko z modelem)
audytor-ai-alt tests/data/snapshots/wasilkow-pl --bez-modelu        # same reguły – bez GPU, działa w CI
audytor-ai-alt tests/data/snapshots/wasilkow-pl                     # z modelem (zmienne AUDYTOR_AI_*)
python -m audytor.ai ewaluacja tests/data/alt/alt_testy.jsonl --csv docs/wyniki/alt_wyniki.csv
python -m audytor.ai sprawdz                                       # test połączenia z modelem / rozgrzewka
```
Model na innym komputerze (np. na uczelni przez Tailscale): [ai-zdalny-model.md](ai-zdalny-model.md).
Wynik: `wyniki-ai/<migawka>/wynik.json` we wspólnym formacie (kontrakt danych, sekcja 2).

| Plik | Co robi |
|---|---|
| `ai/alt.py` | `ocen_alt`, reguły, prompt v3 (bez zmian względem notebooka), parsowanie odpowiedzi |
| `ai/klient.py` | `KlientOpenAI` – dowolny backend z API zgodnym z OpenAI; ustawienia ze zmiennych środowiskowych |
| `ai/obrazy.py` | obrazy z `dom.html` migawki: alt (brak / pusty), selektor CSS, fragment HTML, link, tekst wokół |
| `ai/mapowanie.py` | `WynikAlt` → `Problem` (kontrakt 2.4), `ocen_migawke` |
| `ai/ewaluacja.py` | trafność na zestawie JSONL (to samo, co sekcja 6 notebooka) |
| `ai/sprawdz.py` | test połączenia z backendem: lista modeli, jedno zapytanie z czasem |

**Backend modelu** (domyślnie lokalna Ollama):

| Zmienna | Domyślnie |
|---|---|
| `AUDYTOR_AI_URL` | `http://localhost:11434/v1` |
| `AUDYTOR_AI_MODEL` | `SpeakLeash/bielik-11b-v3.0-instruct:Q4_K_M` |
| `AUDYTOR_AI_KLUCZ` | `ollama` |
| `AUDYTOR_AI_TEMPERATURA` | `0.1` |
| `AUDYTOR_AI_TIMEOUT_S` | `120` |

**Zasady zapisu wyniku (kontrakt 2.4):**
- `regula: "ai-alt-tekst"`, `kryteria_wcag: ["1.1.1"]`, `poziom_wcag: "A"`, `status` zawsze `"do_weryfikacji"`.
- Ocena modelu → `zrodlo: "ai"`, reguła → `"heurystyka"`. Obrazy ocenione jako poprawne nie tworzą problemu.
- Werdykt modułu przechodzi na `waga`: `blad` → `powazna`; link bez sensownej nazwy (pusty alt albo nazwa pliku
  jako jedyna treść linku) → `krytyczna`; `do_weryfikacji` → `umiarkowana`.
- **Brak atrybutu alt jest domyślnie pomijany**, bo zgłasza go axe-core (`image-alt`) – bez duplikatów w raporcie
  (`--z-brakiem-alt` włącza).
- Pomijane: obrazy z `aria-hidden="true"` / `role="presentation"` i powtórzenia (ten sam alt, src i link).

**Nowa reguła względem notebooka:** pusty alt w linku, który ma własną nazwę (tekst, `aria-label`, alt innego
obrazu) → poprawny; pusty alt jako jedyna treść linku → `pusty_informacyjny`. Na migawkach z repo rozstrzyga to
bez modelu m.in. 51 pustych altów w linkach na gov.pl.

**Pewność (eksperyment do F15):** `--proby N` pyta model N razy (temperatura 0,7), a pewność to odsetek odpowiedzi
zgodnych z najczęstszą kategorią – zamiast liczby wpisanej przez model.

**Sprawdzenie po przeniesieniu (29.11, lokalnie):** Ollama na Windows, RTX 3070 8 GB, ten sam model i prompt v3.
- Trafność AI **14/14**, ogółem 17/18 (jedyna różnica to zamierzona „Lupa”), wykryte 11/11, 0 fałszywych alarmów –
  identycznie jak w notebooku. Wyniki: [`docs/wyniki/alt_wyniki_sprint2.csv`](wyniki/alt_wyniki_sprint2.csv).
- Czas: średnio **7,6 s** na obraz przy rozgrzanym modelu (Colab T4: 4,2–4,7 s). Przy kontekście 4096 model zajmuje 7,7 GB i nie mieści się
  cały w 8 GB VRAM (19% CPU / 81% GPU). Do poprawy: `OLLAMA_CONTEXT_LENGTH=2048`, `OLLAMA_FLASH_ATTENTION=1`,
  `OLLAMA_KV_CACHE_TYPE=q8_0` – prompt ma ok. 600 tokenów.
- Pewność zwracana przez model: znowu **1.0 we wszystkich 14 przypadkach** – problem do F15 potwierdzony.
- Pierwsze zapytanie (wczytanie modelu z dysku do karty): ok. 80 s – przed demo rozgrzewka `python -m audytor.ai sprawdz`.

**Pierwszy przebieg na prawdziwej stronie (wasilkow-pl, 29.11):** 23 obrazy do modelu, 181 s. Model zgłosił 5 problemów,
z czego tylko 2 dotyczyły realnego błędu:
- alt `810350877_…_n (1).jpeg` (2×) – nazwa pliku z Facebooka; reguła nie znała nawiasów „(1)” → **poprawiona reguła**,
  model dostał przypadek i błędnie uznał alt za pusty;
- logo UE z altem „Unia Europejska Funduszu Rozwoju Regionalnego” – model twierdził, że alt jest **pusty** (halucynacja)
  → **nowe zabezpieczenie w kodzie**: kategoria `pusty_*` przy niepustym alcie = odpowiedź niespójna → `niepewne`;
- „Wejdź na e-usługi i poradnik interesanta…” w linku – poprawny alt uznany za `wyglad_zamiast_funkcji` (fałszywy alarm,
  ta sama „przestrzelona” kategoria co w v2);
- „Informacja dla osób z niepełnosprawnościami – baner i link do strony” – przypadek graniczny (alt zawiera słowo „baner”).

Wniosek: 100% na zestawie syntetycznym ≠ jakość na prawdziwych stronach. Następny krok to oznaczenie
`alt_migawki.jsonl` i strojenie promptu (v4) na prawdziwych danych; pomysł: przekazywać modelowi `tekst_linku`
(teraz go nie widzi, a w obu fałszywych alarmach link miał własny tekst).

**Prawdziwe dane:** `tests/data/alt/alt_migawki.jsonl` – 117 altów z migawek zespołu, których reguły nie
rozstrzygają (z x-kom.pl losowe 15). Pole `oczekiwany` jest puste – do oznaczenia; ewaluacja pomija nieoznaczone.

## Sprint 1 – prototyp w notebooku

Pliki ze sprintu 1:
- notebook z modułem i ewaluacją: [`notebooks/F9_ocena_alt_colab.ipynb`](../notebooks/F9_ocena_alt_colab.ipynb) (Google Colab, GPU T4)
- zestaw testowy: [`tests/data/alt/alt_testy.jsonl`](../tests/data/alt/alt_testy.jsonl)
- wyniki wersji v3: [`docs/wyniki/alt_wyniki_v3.csv`](wyniki/alt_wyniki_v3.csv)

## Model i uruchomienie
- **Model:** Bielik-11B-v3.0-Instruct (SpeakLeash), kwantyzacja Q4_K_M (~6,7 GB).
- **Uruchomienie:** Ollama na Google Colab (GPU T4, 15 GB VRAM), API zgodne z OpenAI, `temperature=0.1`.
- **Wymienny backend:** zmiana `base_url` i nazwy modelu przełącza na lokalną Ollamę, PLGrid LLM Lab, CloudFerro Sherlock lub model komercyjny (przyda się w F16).

## Interfejs modułu
```python
ocen_alt(alt, kontekst="", src="", w_linku=False, obraz_opis=None) -> WynikAlt
# WynikAlt: werdykt (ok | blad | do_weryfikacji), kategoria, pewnosc, uzasadnienie,
#           zrodlo (reguła | ai), kryterium ("1.1.1")
```
- `alt=None` oznacza brak atrybutu (zawsze błąd), a `alt=""` pusty alt (może być poprawny).
- `obraz_opis` jest przygotowany na wynik modelu wizyjnego (osoba 4).

## Architektura oceny
1. **Reguły (bez modelu):** brak atrybutu alt, alt będący nazwą pliku, słowa-wypełniacze („zdjęcie”, „grafika”) oraz nazwa ikony w linku/przycisku („lupa”, która trafia do weryfikacji).
2. **Model:** dostaje tylko przypadki, których reguły nie rozstrzygają. Zwraca kategorię problemu (np. `zbyt_ogolny`, `wyglad_zamiast_funkcji`), a werdykt wylicza kod.

## Wyniki
Zestaw: 18 przykładów (4 rozstrzygnięte regułami, 14 przez model). 4 z nich dodano po strojeniu promptu, więc model ich wcześniej nie widział.

| Wersja promptu | Trafność AI | Pominięte problemy | Fałszywe alarmy |
|---|---|---|---|
| v1 – bazowy | 86% (6/7) | 1 („Lupa” uznana za OK) | 0 |
| v2 – kategoria „wygląd zamiast funkcji” | 80% (8/10) | 0 | 2 (zbyt agresywna) |
| v3 – pytanie kontrolne + przykłady poprawnych altów | 100% (14/14) | 0 | 0 |

- **Wykrywanie problemów (v3):** 11/11, 0 fałszywych alarmów, identyczne werdykty w 2 przebiegach.
- **Jedyna niezgodność:** „Lupa” dostaje `do_weryfikacji` zamiast `blad`. To zamierzone, bo reguła ikon tylko sygnalizuje problem człowiekowi.
- **Pomyłki w trakcie strojenia:** w v1 opis wyglądu ikony uznawany za opis funkcji, w v2 odwrotnie: poprawne alty bez czasownika uznawane za błąd.

## Wydajność i koszt
- **Czas:** 3,7–6,3 s (średnio ~4,2–4,7 s) na obraz oceniany przez model.
  - Strona z 30 obrazami zajmuje ≈ 2–2,5 min.
  - Strona główna x-kom.pl (337 obrazów) zajęłaby ≈ 25 min bez filtrowania. Konieczne jest więc odsiewanie regułami, pomijanie pustych altów w linkach z tekstem i cache (F15).
- **Koszt:** Colab jest darmowy, ale sesja wygasa, więc nie nadaje się jako stały backend. Docelowo: PLGrid LLM Lab, CloudFerro Sherlock lub własny GPU.
- **Sprzęt:** Q4_K_M ~6,7 GB VRAM, Q8_0 ~12 GB VRAM.

## Wnioski i ryzyka
- **Pewność zwracana przez model jest bezużyteczna w obecnej formie:** model zwrócił `1.0` we wszystkich 14 przypadkach. Próg „pewność < 0,6 → do weryfikacji” nigdy nie zadziała. Do F15 trzeba ustalić inne źródło pewności (np. zgodność kilku odpowiedzi).
- **Zestaw testowy jest syntetyczny.** 100% oznacza „prompt działa na przypadkach wzorcowych”, a nie skuteczność na prawdziwych stronach. Następny krok to oznaczenie altów z migawek zespołu (`tests/data/snapshots`). W migawkach są m.in.:
  - nazwy plików jako alt („Wasilków-029.jpg”);
  - opis wyglądu ikony w linku („Ikona z przekreślonym uchem…”);
  - obrazy tekstu w linkach;
  - 51 pustych altów w linkach na gov.pl.
- **Bez opisu obrazu nie da się ocenić, czy alt pasuje do obrazu.** Potrzebna jest integracja z modelem wizyjnym (osoba 4).
- **Każda zmiana promptu wymaga pełnej ewaluacji z kontrprzykładami**, bo v2 „przestrzeliła”.
- **Brak atrybutu (`None`) i pusty alt (`""`) muszą być rozróżnialne** w kontrakcie danych i w bazie. CSV gubi tę różnicę.

## Do uzgodnienia
- **Z osobą 2 (model danych):** mapowanie pól `werdykt` → `status`, `pewnosc` → `poziom_pewnosci`, `kryterium` → `kryterium_wcag`. Moduł musi też dostarczać `selektor`, `fragment_html` i `url_podstrony`, więc potrzebny jest ekstraktor obrazów z migawki.
- **Z osobą 1 (crawler):** element nadrzędny obrazu (`a`, `button`, `figure`) i tekst linku.
- ~~Następny sprint: przeniesienie modułu z notebooka do `src/audytor/ai/` z testami jednostkowymi.~~ Zrobione w sprincie 2.
