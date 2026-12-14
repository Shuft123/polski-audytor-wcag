# AI: analiza wizyjna i fokus – sprinty 1–3

Notatka ze sprintu 1. Osoba 4: Miłosz Michalski. Funkcjonalności: F8 (test fokusu), przygotowanie pod F13 (kontrast na obrazach) i pod `obraz_opis` w F9.

Zakres z planu sprintu:
1. wybór i test modelu wizyjnego na ok. 10 zrzutach ekranu,
2. prototyp przechodzenia stroną klawiszem Tab z zapisem zrzutu aktywnego elementu,
3. wstępna decyzja, jak mierzyć widoczność fokusu i kontrast na obrazach.

Pliki:
- moduł testu fokusu: [`src/audytor/fokus/`](../src/audytor/fokus/) (`tab.py` – przeglądarka, `pomiar.py` – porównanie zrzutów, `cli.py`),
- testy: [`tests/fokus/`](../tests/fokus/) (pomiar bez przeglądarki + 3 strony testowe w Chromium),
- test modelu wizyjnego: [`scripts/test_modelu_wizyjnego.py`](../scripts/test_modelu_wizyjnego.py).

## 1. Test fokusu (F8, WCAG 2.4.7)

### Uruchomienie
```powershell
python -m audytor.fokus https://pb.edu.pl/                    # albo: audytor-fokus https://pb.edu.pl/
python -m audytor.fokus https://www.gov.pl/ --max-krokow 40 --out wyniki/fokus
```
Wynik w `wyniki/fokus/<strona>/` (folder jest w `.gitignore`):
- `fokus.json` – kroki w kolejności Tab, pomiary, problemy w formacie wspólnego modelu wyniku,
- `kroki/NN_porownanie.png` – obraz [bez fokusu | z fokusem | zmienione piksele na czerwono],
- `mapa-fokusu.png` – zrzut całej strony z ponumerowaną kolejnością Tab (kolor ramki = werdykt). Przyda się też do oceny kolejności fokusu (2.4.3) przez człowieka albo model wizyjny.

Z innych modułów (na tej samej otwartej stronie co crawler i axe-core, zgodnie z kontraktem danych, sekcja 1.5):
```python
from audytor.crawler import Renderer
from audytor.fokus import przejdz_tabem

with Renderer() as renderer:
    with renderer.open("https://pb.edu.pl/") as opened:
        wynik_fokusu = przejdz_tabem(opened.page, url=opened.final_url, max_krokow=60)
        wynik_fokusu.problemy   # lista słowników w formacie audytor.wyniki.Problem (F7)
```

### Jak mierzymy widoczność fokusu (decyzja wstępna)
Dla każdego naciśnięcia Tab:
1. odczytujemy aktywny element (`document.activeElement`, także w shadow DOM): selektor, rola, nazwa, położenie, styl `outline`/`box-shadow`,
2. robimy zrzut obszaru elementu + 10 px marginesu **z fokusem**,
3. zdejmujemy fokus (`blur()`), robimy zrzut **tego samego obszaru bez fokusu** i oddajemy fokus,
4. porównujemy zrzuty piksel po pikselu:
   - **zmienione piksele** – różnica kanału > 24 (odsiewa antyaliasing),
   - **kontrastowe piksele** – zmiana koloru o kontraście ≥ 3:1 (wzór WCAG na kontrast; próg 3:1 bierzemy z WCAG 2.2, kryteria 2.4.11/2.4.13, bo 2.4.7 w WCAG 2.1 nie podaje liczby),
   - **wskaźnik** = kontrastowe piksele / obwód elementu. Wskaźnik 1,0 ≈ jednopikselowa, kontrastowa ramka dookoła.

Dlaczego zrzuty, a nie odczyt CSS: styl `outline` w CSS nie mówi, czy obwódkę widać. Na pb.edu.pl pole „Szukaj” ma `outline: 3px solid`, ale w kolorze tła nagłówka. Z kolei kafelki slajdera mają obwódkę ucinaną przez `overflow: hidden` rodzica. Oba przypadki wykrywa dopiero porównanie zrzutów.

| Werdykt | Warunek | Problem w wyniku | Pewność |
|---|---|---|---|
| `ok` | wskaźnik ≥ 1,0 | – | – |
| `slaby` | jest zmiana, ale wskaźnik < 1,0 | `fokus-slabo-widoczny` (2.4.7, umiarkowana) | 0,6 |
| `brak` | żaden piksel się nie zmienił | `fokus-niewidoczny` (2.4.7, poważna) | 0,9 |
| `niewidoczny` | element ma zerowy rozmiar albo leży poza ekranem | `fokus-poza-ekranem` (2.4.7, umiarkowana) | 0,5 |
| `zgubiony` | Tab przeniósł fokus na `<body>`, a następny Tab wrócił na stronę | `fokus-zgubiony` (2.4.7, poważna) | 0,7 |
| – | 3 kolejne Taby na tym samym elemencie | `fokus-pulapka` (2.1.2, krytyczna) | 0,7 |

Wszystkie problemy mają status `do_weryfikacji` – zgodnie z założeniem projektu wynik heurystyki/AI ocenia człowiek.

### Wyniki na żywych stronach (13.11.2026, pierwsze 40 elementów)
| Strona | Widoczny | Słaby | Brak | Poza ekranem | Zgubiony |
|---|---|---|---|---|---|
| pb.edu.pl | 26 | 10 | 4 | 0 | 0 |
| gov.pl | 40 | 0 | 0 | 0 | 0 |
| bialystok.pl | 23 | 7 | 9 | 1 | 0 |
| wasilkow.pl | 5 | 15 | 15 | 0 | 5 |

Sprawdzone ręcznie na obrazach porównania:
- pb.edu.pl, pole „Szukaj” – `brak`: obwódka w kolorze tła, prawdziwy problem,
- pb.edu.pl, kafelek slajdera – `brak`: obwódka ucięta przez kontener, prawdziwy problem,
- wasilkow.pl, przyciski zmiany czcionki – `slaby`: cienka, jasnoniebieska ramka na białym tle,
- wasilkow.pl, menu główne – `zgubiony`: Tab z pozycji menu wchodzi w ukryte podmenu i fokus znika.

Czas: ok. 0,9 s na element (dwa zrzuty + pauzy na animacje) plus renderowanie strony; 30 elementów na pb.edu.pl razem z renderowaniem trwało 35 s. Do sprintu 4 warto przyspieszyć (krótsza pauza, równoległe strony).

### Znane ograniczenia
- `blur()` może uruchomić skrypty strony (np. zamknąć menu) – wtedy zrzut „bez fokusu” różni się nie tylko fokusem. Zdarza się rzadko, wynik i tak idzie do weryfikacji.
- Karuzele i animacje JS zmieniają obraz między zrzutami (fałszywa „zmiana”). CSS-owe animacje wyłącza Playwright (`animations="disabled"`).
- Wskaźnik fokusu rysowany dalej niż 10 px od elementu (np. podświetlenie całego wiersza) nie jest widoczny w wycinku → możliwy fałszywy `brak`.
- Nie wchodzimy do `iframe` (fokus na samym `iframe` jest odnotowany, jego wnętrze nie).
- Nie wykrywamy elementu zasłoniętego przez przyklejony nagłówek (to kryterium 2.4.11 z WCAG 2.2, poza naszym zakresem 2.1).
- Kolejność fokusu (2.4.3) oceniamy tylko pośrednio – przez `mapa-fokusu.png`.

## 2. Model wizyjny

### Do czego potrzebujemy modelu wizyjnego
1. **Opis obrazu dla oceny altu (F9, osoba 3):** moduł Tomka ma parametr `obraz_opis` – bez niego nie da się ocenić, czy alt pasuje do obrazu.
2. **Tekst na obrazach (F13):** znaleźć napisy wtopione w grafiki i ich położenie.
3. **Pomocniczo:** baner cookies, mapa fokusu (2.4.3), ogólny opis strony do raportu.

### Kandydaci
Ograniczenie sprzętowe: lokalny GPU RTX 2060 6 GB (Gemma 3 4B działa, Qwen2.5-VL nie – patrz wyniki); Colab T4 15 GB (jak Bielik u osoby 3).

| Model | Uruchomienie | Rozmiar (Q4) | Uwagi |
|---|---|---|---|
| Qwen2.5-VL 3B | Ollama `qwen2.5vl:3b` | ok. 3 GB | mieści się w 6 GB, mocny w OCR |
| Gemma 3 4B | Ollama `gemma3:4b` | ok. 3,3 GB | mieści się w 6 GB, dobra wielojęzyczność |
| Qwen2.5-VL 7B | Ollama `qwen2.5vl:7b` | ok. 6 GB | lokalnie na granicy pamięci; na Colab T4 bez problemu |
| model komercyjny przez API | API zgodne z OpenAI | – | punkt odniesienia jakości; potrzebny i tak w F16 |

### Test na 10 zrzutach
Zrzuty: 5 migawek zespołu × (pierwszy ekran po zamknięciu banera + ekran z banerem cookies). Każdy zrzut dostaje 3 zadania (prompty po polsku, odpowiedź w JSON): `opis`, `tekst` (teksty na obrazach + czytelność), `baner` (czy jest baner cookies i czy ma przycisk odrzucenia). Zadanie `baner` sprawdzamy automatycznie z `meta.json`, `opis` i `tekst` oceniamy ręcznie w kolumnie `ocena_reczna`.

```powershell
ollama pull gemma3:4b
python scripts/test_modelu_wizyjnego.py --model gemma3:4b
# tylko CPU (np. gdy model zwraca śmieci na GPU):
python scripts/test_modelu_wizyjnego.py --model qwen2.5vl:3b --cpu --timeout 600
```

### Wyniki: Qwen2.5-VL 3B (14.11.2026)
Szczegóły z oceną ręczną: [`docs/wyniki/wizja_qwen2.5vl_3b_cpu.csv`](wyniki/wizja_qwen2.5vl_3b_cpu.csv).

**Na GPU (RTX 2060) model nie działa:** przy każdym zrzucie zwraca ciąg „@@@@…”, a Ollama przerywa generowanie („token repeat limit reached”). Sam tekst bez obrazu działa, wyłączenie flash attention nie pomaga. Najpewniej to problem obliczeń fp16 na kartach serii RTX 20xx (Turing). Test przeprowadziliśmy więc na **CPU** (`--cpu`).

| Zadanie | Wynik | Komentarz |
|---|---|---|
| `opis` | **9/10** trafnych | rozpoznaje stronę i jej główną treść; 1 opis ze zmyśleniem („Biały Stok”, „deportacje”); w 2 przypadkach przepisał z promptu `typ_strony: "urząd\|uczelnia"` |
| `tekst` (tekst na obrazach) | **0/10** | zawsze pusta lista, choć w zadaniu `opis` sam cytuje napisy z grafik (np. „Black Weeks … -70%” na x-kom.pl) – nie radzi sobie z zadaniem, a nie z odczytem |
| `baner` (baner cookies) | **6/10** = tylko przypadki z banerem | zawsze odpowiada „jest baner” i przepisuje przykładowe napisy przycisków z promptu; prawdziwe napisy odczytał tylko raz (x-kom.pl) |
| poprawny JSON | 20/30 | `tekst` zwraca listę zamiast obiektu; część odpowiedzi w bloku \`\`\`json (parser to obsługuje) |

| Parametr | Wartość |
|---|---|
| Rozmiar modelu | 3,2 GB (Q4), w pamięci ok. 2,8 GB |
| Czas na CPU | ok. 65 s na pierwsze zapytanie do zrzutu (kodowanie obrazu), 3–5 s na kolejne pytania o ten sam zrzut |
| Koszt | 0 zł (lokalnie); na CPU za wolno do skanowania wielu podstron |

### Wyniki: Gemma 3 4B (14.11.2026)
Szczegóły z oceną ręczną: [`docs/wyniki/wizja_gemma3_4b.csv`](wyniki/wizja_gemma3_4b.csv). Te same prompty, te same zrzuty, **na GPU** (RTX 2060) bez problemów.

| Zadanie | Wynik | Komentarz |
|---|---|---|
| `opis` | **7/10** | rozpoznaje typ strony i treść, ale przekręca nazwy własne: „Gmina Wiszków” (2×), zmyślony „Serwis Przyszłości Polski” na gov.pl |
| `tekst` (tekst na obrazach) | **8/10** | znajduje napisy z grafik (plakat na pb.edu.pl, banery x-kom.pl i wasilkow.pl, zdjęcie na bialystok.pl); błędy OCR („Raby do -70%”, „60 UU ZU Z”) i mieszanie z tekstem HTML (menu, treść banera cookies) |
| ocena czytelności | **niespójna** | ten sam napis na bialystok.pl raz „nieczytelny – niski kontrast”, raz „czytelny” |
| `baner` (baner cookies) | **9/10** | poprawnie mówi „nie ma banera” na 4 z 5 ekranów bez banera; poprawnie wykrywa brak przycisku odrzucenia na wasilkow.pl; 1 fałszywy alarm (x-kom.pl, zmyślone przyciski) |
| poprawny JSON | **30/30** | odpowiedzi w bloku \`\`\`json – parser to obsługuje |

| Parametr | Wartość |
|---|---|
| Rozmiar modelu | 3,4 GB (Q4), w pamięci GPU ok. 4,0 GB (kontekst 4096) |
| Czas na GPU | średnio **5,4 s** na zapytanie (4,2–8,7 s); strona z 30 obrazami ≈ 3 min na jedno pytanie na obraz |
| Koszt | 0 zł (lokalnie, karta 6 GB wystarcza) |

### Porównanie i decyzja wstępna
| | Qwen2.5-VL 3B | Gemma 3 4B |
|---|---|---|
| działa na RTX 2060 | nie (tylko CPU, ~65 s) | tak (~5 s) |
| opis strony | 9/10 | 7/10 (przekręca nazwy własne) |
| tekst na obrazach | 0/10 | 8/10 |
| baner cookies | 6/10 (zawsze „tak”) | 9/10 |
| poprawny JSON | 20/30 | 30/30 |

- **Wybór na sprint 2: Gemma 3 4B lokalnie przez Ollamę** – jedyny z testowanych, który działa na naszym sprzęcie i wykonuje wszystkie 3 zadania. Do sprawdzenia w sprincie 2 na Colab T4: Qwen2.5-VL 7B, oraz model komercyjny przez API jako punkt odniesienia (skrypt obsługuje oba bez zmian).
- **Qwen2.5-VL 3B odrzucamy:** nie działa na RTX 2060, a na CPU nie wykonuje zadań wymagających precyzji (pusta lista tekstów, zawsze „jest baner”).
- **Opis obrazu (`obraz_opis` dla F9):** Gemma się nadaje, ale nazw własnych z jej opisu nie wolno traktować jako pewnych („Wiszków”). Ocena altu powinna porównywać treść obrazu, a nie nazwy.
- **Tekst na obrazach (F13): model znajduje napisy, ale kontrastu nie liczy.** Ten sam napis raz uznał za czytelny, raz nie, a odczyt bywa przekręcony. Model wskazuje kandydatów, kontrast liczy kod (sekcja 3), a do odczytu napisów porównamy jeszcze OCR z językiem polskim (np. Tesseract, PaddleOCR).
- **Model miesza tekst z obrazów ze zwykłym tekstem HTML.** W F13 trzeba podawać mu wycinki samych obrazów z DOM (`<img>`, `background-image`), a nie cały zrzut.
- **Prompty nie mogą zawierać przykładowych odpowiedzi** („Odrzuć”, „urząd|uczelnia”) – mały model je przepisuje. To ta sama lekcja co u osoby 3 (v2 promptu altu).

## 3. Kontrast tekstu na obrazach (F13) – decyzja wstępna
Modele wizyjne źle podają liczby (np. współczynnik kontrastu), za to dobrze czytają tekst i wskazują jego położenie. Dlatego dzielimy pracę:
1. **Kandydaci z DOM:** elementy `<img>`, `background-image`, `<svg>` i `<canvas>` z położeniem na zrzucie (obrazy bez napisów odpadają szybko).
2. **Model wizyjny:** dla wycinka zrzutu z obrazem zwraca napisy i ich prostokąty (`bbox`).
3. **Kod liczy kontrast:** w prostokącie napisu dzielimy piksele na 2 grupy kolorów (k-means, k=2) → kolor tekstu i tła → wzór WCAG (4,5:1 dla zwykłego tekstu, 3:1 dla dużego). Dla tła zdjęciowego bierzemy najgorszy fragment (np. 10. percentyl), nie średnią.
4. Wynik zawsze `do_weryfikacji`, kryterium 1.4.3, pewność z jakości dopasowania 2 grup kolorów.

Funkcje `kontrast()` i `luminancja()` z `audytor.fokus.pomiar` wykorzystamy także tutaj.

## 4. Sprint 2: test fokusu w przebiegu skanu (F8)

Krok workera `src/audytor/worker/kroki/fokus.py` (punkt podpięcia z PR #25). Po axe-core strona startowa
jest otwierana na nowo we wspólnej przeglądarce skanu (ten sam limit tempa i robots.txt) i przechodzona Tabem.

| Co | Jak |
|---|---|
| Które podstrony | tylko startowa – menu i stopka powtarzają się na podstronach, a Tab trwa ok. 1 s na element |
| Limit kroków | `parametry["fokus_max_krokow"]` w `POST /skany` (domyślnie 40, maks. 200), przycinany do czasu, który został ze skanu: `(pozostało − 20 s) / 1 s`; mniej niż 5 kroków – krok pomijany z ostrzeżeniem |
| Wyłączenie | `"parametry": {"pomin_kroki": ["fokus"]}` |
| Baza | tabela `wynik_fokusu` (kroki, podsumowanie, limit, mapa) + problemy w tabeli `problem` (źródło `heurystyka`) |
| Pliki (folder podstrony) | `mapa-fokusu.jpg` – kolejność Tab, kolor = werdykt; `fokus/NN_porownanie.png` – tylko elementy z problemem (ścieżka w `kroki[].plik_porownania`) |
| `wynik.json` | problemy fokusu są też w wyniku podstrony – raport i API czytają jedno źródło |

Przykład:
```bash
curl -X POST localhost:8000/skany -H "Content-Type: application/json"      -d '{"url": "https://pb.edu.pl/", "parametry": {"fokus_max_krokow": 60}}'
```

Testy (bez internetu i modelu): `tests/backend/test_krok_fokus.py` (limit, pomijanie) i
`tests/backend/test_krok_fokus_browser.py` (cały przebieg workera na lokalnej stronie: baza, pliki, `wynik.json`).

## 5. Sprint 2: format opisu obrazu dla oceny altu (uzgodnienie osób 3 i 4)

Moduł `src/audytor/wizja/` (model domyślny: Gemma 3 4B przez Ollamę, zmienne `AUDYTOR_WIZJA_*`).

```python
from audytor.wizja import KlientOpenAIWizja, opisz_obraz, zrzut_elementu

png = zrzut_elementu(opened.page, obraz.selektor)          # wycinek <img> z żywej strony
opis = opisz_obraz(png, KlientOpenAIWizja())                # None: obraz < 16 px albo model nie odpowiedział
ocen_alt(obraz.alt, obraz.kontekst, obraz.src, obraz.w_linku,
         obraz_opis=opis.do_promptu() if opis else None, ...)
```

| Pole `OpisObrazu` | Znaczenie |
|---|---|
| `opis` | 1–2 zdania po polsku: co obraz przedstawia; dla ikony – narysowany przedmiot |
| `teksty` | napisy widoczne na obrazie, dosłownie (maks. 10) |
| `do_promptu()` | tekst dla `obraz_opis`: `„<opis>. Tekst na obrazie: „…”.”` albo `„<opis>. Na obrazie nie ma tekstu.”` |

Zasady:
- **Nazwy własne z opisu są niepewne** (sprint 1: „Wiszków” zamiast „Wasilków”) – prompt zabrania zgadywania
  nazw, których nie widać jako tekst, a ocena altu porównuje treść, nie nazwy.
- **Prompt bez przykładowych odpowiedzi** – mały model je przepisuje (wniosek ze sprintu 1).
- Brak opisu (`None`) nie blokuje oceny – `ocen_alt` działa wtedy jak w sprincie 1.
- Kiedy wołać model wizyjny (koszt ~5 s na obraz): tylko dla obrazów, których reguły nie rozstrzygnęły
  i które mają niepusty alt – decyzja w kroku `alt` (osoba 3), sprint 3.

## 6. Sprint 2: Qwen2.5-VL 7B i model komercyjny

### Wyniki: Qwen2.5-VL 7B (29.11.2026, lokalnie)
Szczegóły z oceną ręczną: [`docs/wyniki/wizja_qwen2.5vl_7b.csv`](wyniki/wizja_qwen2.5vl_7b.csv). Ten sam skrypt i prompty
co w sprincie 1. Zestaw urósł o 5 nowych migawek ze sprintu 2 (deklaracje, formularze, galeria) – porównanie z modelami
ze sprintu 1 liczymy na tych samych 10 zrzutach, nowe zrzuty osobno.

Na RTX 2060 (6 GB) model nie mieści się w całości: Ollama dzieli go **43% CPU / 57% GPU** – i w tym trybie, inaczej
niż Qwen 3B na samym GPU, odpowiada poprawnie (bez „@@@@”).

| | Qwen2.5-VL 3B (CPU) | Gemma 3 4B (GPU) | **Qwen2.5-VL 7B (CPU+GPU)** |
|---|---|---|---|
| opis strony | 9/10 | 7/10 | **10/10** – bez przekręconych nazw (poprawnie „Wasilków”) |
| tekst na obrazach | 0/10 | 8/10 | **7/10** – dokładniejszy odczyt, ale częściej pomija napisy (gov.pl) |
| baner cookies (zgodny z meta) | 6/10 | 9/10 | **10/10**, nowe migawki 10/10 |
| przycisk odrzucenia | – | poprawnie „brak” na wasilkow.pl | **błąd** – na wasilkow.pl „jest”, przyciski przepisane z promptu |
| poprawny JSON | 20/30 | 30/30 | **30/30** (60/60 z nowymi) |
| czas na zapytanie | ~65 s | 5,4 s | **8,9 s** (5–36 s; długie listy tekstów wolniej) |
| pamięć | 2,8 GB RAM | 4,0 GB VRAM | 5,9 GB (część w RAM) |

Wnioski:
- **Qwen 7B jest najlepszy w opisie obrazu** – ważne dla `obraz_opis` (ocena altu), bo nie zmyśla nazw własnych.
  Gemma zostaje domyślna dla szybkości (5 s vs 9 s); `AUDYTOR_WIZJA_MODEL=qwen2.5vl:7b` przełącza bez zmian w kodzie.
  Na serwerze osoby 3 (RTX 3070, 8 GB) Qwen 7B zmieści się cały na GPU – do sprawdzenia przez Tailscale.
- **Ocena czytelności nadal niespójna** także w 7B („czytelny: true” razem z „jasny tekst na jasnym tle”) –
  potwierdza decyzję z sekcji 3: kontrast liczy kod.
- **Przepisywanie przykładów z promptu** dotyczy też 7B (napisy przycisków) – prompt testu ze sprintu 1 zostaje bez
  zmian dla porównywalności, ale w module `audytor.wizja` prompt jest już bez przykładowych odpowiedzi.

Model komercyjny i Qwen 7B na T4: notatnik [`notebooks/F8_modele_wizyjne_colab.ipynb`](../notebooks/F8_modele_wizyjne_colab.ipynb)
(klucz API w Sekretach Colaba, nie w notatniku). Wyniku modelu komercyjnego jeszcze nie ma – wymaga klucza API.

## 7. Sprint 3: czy alt pasuje do obrazu (F9)

Włączane parametrem skanu `alt_wizja` (domyślnie wyłączone), najwyżej `alt_max_wizja` nowych obrazów na podstronę
(domyślnie 10). Kod: `worker/kroki/opisy.py` (woła go krok `alt`) i `audytor/wizja/opisywacz.py`.

1. **Pytanie wprost** – model wizyjny dostaje obraz i alt: czy alt opisuje to, co widać? „Nie” daje od razu problem
   „alt nie pasuje do obrazu” z uzasadnieniem, co jest na obrazie; pewność 0,8, status „do weryfikacji”.
   Działa też bez modelu tekstowego (`alt_model: false`). **Ikony w linkach** (krótszy bok poniżej 100 px) pomijamy:
   ich alt mówi, co robi link, więc model odrzucał poprawne alty („f” to nie „Facebook”, 2 z 7).
2. **Pozostałe alty** ocenia model tekstowy (Bielik) razem z opisem obrazu (sekcja 5). Obrazy **w linkach** idą do
   Bielika bez opisu: z opisem ocenia wygląd zamiast celu linku (na wasilkow.pl zastrzeżenia do 6 z 16 poprawnych
   altów, bez opisu do 1 z 16).

Odpowiedzi modelu wizyjnego, opisy i pomiar kosztu są w `opisy-obrazow.json` w folderze podstrony.

| Zabezpieczenie | Po co |
|---|---|
| Cache (wspólny z ocenami tekstu, `AUDYTOR_AI_CACHE`) | klucz = zawartość pliku obrazu + model + prompt; powtórny skan nie pyta żadnego modelu |
| Limit liczy tylko nowe obrazy | obrazy z cache są darmowe, więc kolejny skan dochodzi do dalszych obrazów |
| Po 2 błędach z rzędu model jest wyłączany do końca skanu | wyłączony serwer to 2 × limit czasu, a nie × liczba obrazów |
| Najpierw wszystkie pytania do Gemmy, potem Bielik | na karcie 8 GB oba modele się nie mieszczą – jedno przełączenie na podstronę |

### Ewaluacja (14.12.2026, wspólny serwer)
Zestaw `tests/data/alt/alt_obrazy.jsonl`: 13 obrazów z migawek, każdy z altem pasującym i niepasującym, w tym 8 „prawie
pasujących” (np. wnętrze cerkwi opisane jako widok z ulicy). Uruchomienie: `python scripts/test_alt_obraz.py`,
wyniki: [`docs/wyniki/alt_obraz_sprint3.csv`](wyniki/alt_obraz_sprint3.csv).

| Sposób | Niepasujące zakwestionowane | w tym z właściwym powodem | Fałszywe alarmy |
|---|---|---|---|
| Bielik bez opisu obrazu | 6/13 | 0 | 3/13 |
| Bielik z opisem Gemmy | 13/13 | 2 | 2/13 |
| Gemma pytana wprost | 6/13 | 6 | 0/13 |
| **Skan (wprost, potem Bielik z opisem)** | **13/13** | **7** | **2/13** |

- **Wyniki się wahają.** Gemma pytana wprost wykryła w kolejnych przebiegach 8, 8, 9 i 6 z 13 – zawsze bez fałszywego
  alarmu. Qwen2.5-VL 7B: 11/13, też bez fałszywych alarmów, ale lokalnie ok. 2 razy wolniej.
- **Odrzucona wersja pytania** („znajdź sprzeczność”): 12–13/13, ale 3–6 fałszywych alarmów na 13.
- **Gemma nie zastąpi Bielika** w roli modelu tekstowego: z opisem obrazu zakwestionowała 10 z 13 poprawnych altów.
- Zestaw nie ma obrazów w linkach. Na stronie startowej wasilkow.pl, gdzie jest ich większość, pytanie wprost dało
  1 fałszywy alarm („Przejdź na stronę Regulaminu Monitoringu miejskiego” na grafice z kamerą), a Bielik 2.
- Zestaw jest mały, a fałszywe alty wymyśliliśmy sami. To sprawdzenie metody, nie skuteczność na prawdziwych stronach.

### Czas i koszt na podstronę
Prawdziwy skan 5 podstron wasilkow.pl przez worker, oba modele na wspólnym serwerze (Gemma 3 4B i Bielik 11B na karcie
8 GB, przez Tailscale): `python scripts/pomiar_skanu.py <adresy>`. Czas kroku `alt` obejmuje ponowne wczytanie strony
(ok. 5 s) i przełączenie modeli.

| Podstrona | `alt`: pierwszy skan | `alt`: powtórny skan | Gemma: zapytania, czas, tokeny | `fokus` |
|---|---|---|---|---|
| startowa (10 nowych obrazów) | 149 s | 27 s (7 kolejnych obrazów) | 11, 17 s, 6051 | 19 s, 40 elementów |
| deklaracja dostępności | 33 s | 5 s | 6, 9 s, 2956 | 12 s, 15 nowych, 16 pominiętych |
| formularz logowania | 5 s | 5 s | 0 (z cache) | 7 s, 4 nowe, 11 pominiętych |
| wyszukiwarka | 6 s | 5 s | 0 (z cache) | 13 s, 17 nowych, 14 pominiętych |
| cerkiew (szablon jak deklaracja) | 31 s | 5 s | 3, 6 s, 1444 | pominięta |
| **cały skan** | **311 s** | **137 s** | | |

- **Najdroższy jest Bielik**, a nie model wizyjny: Gemma odpowiada w 1–2 s, a na stronie startowej zajęła 17 ze 149 s.
- **Skan 5 podstron mieści się w budżecie 480 s, ale 20 podstron z nowymi obrazami już nie** – tryb „witryna” z modelami
  wymaga paczek (kolejka F4). Podstrony bez nowych obrazów kosztują ok. 5 s.
- **Koszt** na własnym serwerze to tylko prąd. Do przeliczenia na model komercyjny: ok. 550 tokenów na zapytanie o obraz.
- Na wasilkow.pl model nie znalazł altu, który naprawdę nie pasuje do obrazu. Prawdziwe błędy to głównie nazwy plików
  jako alt („002.jpg”), które wykrywają reguły.
- Fokus na podstronach znalazł problemy, których strona startowa nie pokazuje, np. niewidoczny fokus przycisku
  logowania i słabo widoczny fokus pól wyszukiwarki.

## 8. Sprint 3: test fokusu w trybie „witryna” (F8)

Przy `"tryb": "witryna"` test obejmuje stronę startową i do 3 podstron **o innym szablonie** (`fokus_max_podstron`,
domyślnie 4 razem ze startową; 1 = tylko startowa). Lista podstron bez trybu „witryna” działa jak w sprincie 2.
Kod: `audytor/fokus/witryna.py`, krok `worker/kroki/fokus.py`.

- **Wybór podstron.** Szablon = zbiór rodzajów elementów HTML (tag, typ pola, klasy) bez treści. Dwie strony o podobieństwie
  (indeks Jaccarda) co najmniej 0,8 mają ten sam szablon. Na migawkach wasilkow.pl dwa artykuły mają 0,90, a różne
  szablony najwyżej 0,62.
- **Pomijanie znanych elementów.** Podstrona wasilkow.pl ma ok. 120 elementów, z czego 5–30 nowych. Bez pomijania 40 kroków
  skończyłoby się w menu. Tab idzie po kolei, ale elementy zbadane na innych stronach przechodzi bez zrzutów
  i bez zużywania limitu. Tak samo pomijane są kolejne elementy o tym samym wyglądzie, gdy 3 takie dały już ten sam
  werdykt – na podstronach raport pokazuje więc przykłady, a nie wszystkie wystąpienia.
- **Stan skanu** w `skan-<id>/fokus-witryna.json`, a nie w pamięci: kolejna paczka może trafić do innego procesu workera.
  Ponowiona podstrona nie liczy samej siebie jako zbadanej.
- W `podsumowanie` podstrony jest `pominiete_znane`.

## Do uzgodnienia
- **Z osobą 2 (model danych, F7) – ustalone w sprincie 2:** test fokusu to `zrodlo: "heurystyka"` (porównanie pikseli, bez modelu AI) – patrz [kontrakt danych, sekcja 2.4](kontrakt-danych.md). Pełny wynik testu (kroki, podsumowanie, mapa fokusu) trafia do tabeli `wynik_fokusu` (migracja 0002, [model-danych.md](model-danych.md)), a problemy – do tabeli `problem`.
- **Z osobą 3 (AI tekst, F9) – ustalone w sprincie 2:** format `obraz_opis` – sekcja 5 (`OpisObrazu.do_promptu()`). Podpięte w kroku `alt` w sprincie 3 – sekcja 7.
- **Z osobą 6 (backend) – zrobione w sprincie 2:** test fokusu jest krokiem workera z limitem kroków (sekcja 4).
- **Z osobą 6 (API):** mapa fokusu jest w JPEG (`mapa-fokusu.jpg`, mniejsza niż PNG przy stronach do 15 000 px) – w opisie endpointu `/mapa-fokusu` warto dopisać `image/jpeg`.
