# Moduł AI – cel linku (F10, kryterium 2.4.4)

Osoba 3: Tomasz Chodorowski. Sprint 3. Kod: `src/audytor/ai/linki.py`, krok workera `src/audytor/worker/kroki/linki.py`.

## Co sprawdzamy
WCAG 2.4.4 „Cel łącza (w kontekście)” (poziom A): z nazwy linku **razem z kontekstem dostępnym programowo**
(zdanie, akapit, element listy, komórka tabeli, nagłówek sekcji) da się zrozumieć, dokąd link prowadzi.
Ogólna nazwa („Więcej”) nie jest więc błędem sama w sobie – błędem jest dopiero wtedy, gdy kontekst nie wyjaśnia celu.
(Wymóg „nazwa sama wystarcza” to 2.4.9, poziom AAA – poza zakresem.)

## Architektura – jak w ocenie altu (F9)
1. **Linki z migawki** (`dom.html`): nazwa dostępna w uproszczeniu – `aria-label` → `aria-labelledby` → tekst linku
   (z altami obrazów w środku) → `title`; kontekst = tekst najbliższego przodka bez tekstu linku (gdy ma > 600
   znaków – to już nie kontekst, tylko pół strony); nagłówek = ostatni `h1`–`h6` przed linkiem.
2. **Pomijane:** linki bez nazwy (axe-core `link-name`), ukryte (`aria-hidden`), linki, których nazwa pochodzi tylko
   z altu obrazu (ocenia je F9 – bez podwójnych problemów), powtórzenia (ta sama nazwa, adres, kontekst).
3. **Reguły (bez modelu):**

| Kategoria | Przykład | Werdykt |
|---|---|---|
| `sam_symbol` | „»”, „>”, „…” | błąd |
| `nazwa_pliku` | „regulamin_2026.pdf” | błąd |
| `adres_url` | „www.cerkiewwasilkow.pl” | do weryfikacji (czytnik czyta adres znak po znaku) |
| `ogolny_bez_kontekstu` | „Więcej” bez tekstu obok i bez nagłówka | błąd |
| `ok` | każda nieogólna nazwa | OK |

   Ogólne nazwy: lista `OGOLNE` („więcej”, „czytaj dalej”, „sprawdź”, „zobacz wszystkie”, „kliknij tutaj”…) oraz
   „N komentarzy”.
4. **Model** (Bielik, prompt `linki-v1`) – tylko ogólna nazwa **z kontekstem**. Kategorie: `ok_z_kontekstem` (OK),
   `niejasny` (błąd), `niepewne` (do weryfikacji). Adres docelowy jest w prompcie tylko pomocniczo – czytnik ekranu
   go nie czyta, więc nie jest kontekstem.
5. **Pewność (F15)** – jak w altach: gdy model zgłasza problem, pytamy jeszcze `alt_potwierdzenia` razy; pewność =
   odsetek zgodnych. Pojedyncza, niepotwierdzona odpowiedź z problemem ma pewność 0,5 → „do weryfikacji”.
6. **Wynik:** `regula: "ai-cel-linku"`, `kryteria_wcag: ["2.4.4"]`, `poziom_wcag: "A"`, status zawsze
   `do_weryfikacji`, `zrodlo` `"ai"` albo `"heurystyka"`, waga `powazna` (błąd) / `umiarkowana`.

## W skanie
Krok `linki` (po `alt`, przed `fokus`). Ten sam przełącznik modelu co alty (`alt_model` / `AUDYTOR_AI_W_SKANIE`),
można go nadpisać `linki_model`. Limit `linki_max` (domyślnie 20) ogólnych linków na podstronę do modelu.
Wyłączenie dla jednego skanu: `"pomin_kroki": ["linki"]`.

## Migawki zespołu (reguły, 13.12.2026)

| Migawka | Linki z nazwą | Do modelu | Problemy z reguł |
|---|---|---|---|
| wasilkow-pl | 164 (+43 z samym obrazem → F9) | 0 | 0 |
| gov-pl | 94 | 0 | 0 |
| bialystok-pl | 52 (+2 z samym obrazem) | 1 („Zobacz wszystkie” pod „Wiadomości”) | 0 |
| pb-edu-pl | 449 (+1) | 0 | 0 |
| x-kom-pl | 374 (+194) | 55 (głównie „Sprawdź” i „N komentarzy”) | 0 |
| wasilkow-pl_galeria-cerkiew | 109 (+5) | 0 | 1 (`adres_url`) |

Wniosek: na stronach urzędów ogólne nazwy są rzadkie – większość pracy robią reguły, model jest potrzebny głównie
na stronach komercyjnych (x-kom). 30 linków-obrazów z nazwą pliku na wasilkow.pl zgłasza już F9.

## Zestaw testowy i ewaluacja
`tests/data/linki/linki_testy.jsonl` – 20 przykładów: 6 dla reguł, 14 dla modelu (7 OK, 7 błędnych).
```
python -m audytor.ai ewaluacja-linkow tests/data/linki/linki_testy.jsonl --bez-modelu      # reguły: 6/6
python -m audytor.ai ewaluacja-linkow tests/data/linki/linki_testy.jsonl --csv docs/wyniki/linki_wyniki_v1.csv
python -m audytor.ai ewaluacja-linkow tests/data/linki/linki_testy.jsonl --potwierdzenia 2
```
**Wynik z Bielikiem (13.12.2026, RTX 3070, prompt `linki-v1`, `--potwierdzenia 2`):** trafność 19/20, AI 13/14,
wykryte 11/11, 0 pominiętych, 1 fałszywy alarm – „Zobacz wszystkie” pod nagłówkiem „Wiadomości” (model 3/3 razy
„niejasny”: pewność ze zgodności mierzy stabilność, nie poprawność). Średnio 14,6 s na link z problemem (3 zapytania).
Wyniki: [`docs/wyniki/linki_wyniki_v1.csv`](wyniki/linki_wyniki_v1.csv). Bez potwierdzeń: AI 6/14 – model miał
dobrą kategorię w 13/14, ale pojedyncza odpowiedź z problemem idzie do weryfikacji (pewność 0,5).

## Ograniczenia
- Nazwa dostępna liczona w uproszczeniu (bez CSS – tekst ukryty wizualnie klasą `sr-only` jest liczony, ale tekst
  ukryty `display:none` z arkusza też). Dokładną nazwę liczy przeglądarka – ewentualnie w kolejnym sprincie z axe.
- Kontekst z nagłówka sekcji to tylko ostatni nagłówek przed linkiem – nie sprawdzamy, czy link jest w tej sekcji.
- Lista `OGOLNE` jest ręczna – do uzupełnienia o przypadki z prawdziwych stron.
