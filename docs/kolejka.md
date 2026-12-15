# Kolejka skanów wielu podstron (F4) – przygotowanie w sprincie 2, wdrożenie w sprincie 3

Osoby 6 i 1. Sprint 2: propozycja; sprint 3: opis wdrożenia (sekcja niżej).

## Co jest gotowe po sprincie 2

| Element | Gdzie | Kto |
|---|---|---|
| Crawler wielu podstron: BFS, limity, robots.txt, deduplikacja, `crawl.json` | `audytor.crawler.crawl.SiteCrawler` | osoba 1 |
| Lista podstron dla skanu (start + podane, limit 50) | `audytor.skan.lista_podstron` | osoba 2 |
| Skan listy podstron w jednym zadaniu Celery, limit tempa, budżet 480 s | `audytor.worker.zadania.wykonaj_skan` | osoby 2, 6 |
| Kroki modułów na podstronie i na skanie (alt, linki, fokus, deklaracja) | `audytor.worker.kroki` | osoba 6 |
| API: `podstrony`, `max_podstron`, postęp (`planowane_podstrony`, `liczba_podstron`) | `POST /skany`, `GET /skany/{id}` | osoba 6 |

Ograniczenia obecnego modelu „jeden skan = jedno zadanie”:

- **Czas.** Cały skan musi zmieścić się w limicie zadania Celery (540 s). Przy pauzie 1 s i ok. 5 s
  na podstronę z krokami to ok. 50–80 podstron, a bez dzielenia nie da się więcej.
- **Brak ponawiania.** Padnięty worker (restart, brak pamięci w Chromium) oznacza skan od nowa
  (`acks_late`) albo `blad`.
- **Brak równoległości.** Jeden worker skanuje jedną witrynę po kolei, a pozostałe czekają na swoją kolej.

## Wdrożenie w sprincie 3 (tryb „witryna”)

```mermaid
flowchart LR
    API["POST /skany<br/>tryb: witryna"] --> Z0["audytor.skanuj_strone<br/>(wspólne wejście)"]
    Z0 --> O["audytor.odkryj_podstrony<br/>crawler + sitemap, bez axe (osoba 1)"]
    O -->|"podstrony: oczekuje"| P["audytor.skanuj_paczke<br/>do 5 podstron: render + axe + kroki"]
    P -->|"zostały podstrony"| P
    P --> Z["audytor.zakoncz_skan<br/>deklaracja, podsumowanie, status"]
```

Kod: `src/audytor/worker/kolejka.py` (logika w zwykłych funkcjach, zadania Celery tylko je wołają),
odkrywanie: `src/audytor/worker/odkrywanie.py` (osoba 1), zapis: `audytor.db` (osoba 2).

1. **Odkrywanie** (`odkryj_podstrony`) ustawia skan `w_trakcie` i woła crawler. Limit czasu:
   `AUDYTOR_ODKRYWANIE_S` (120 s), a limit zadania Celery jest o 60 s większy. Gdy strona startowa jest
   niedostępna (404, robots.txt, timeout) – skan `blad` z opisem po polsku i koniec łańcucha.
2. **Paczki** (`skanuj_paczke`) biorą do 5 następnych podstron (`oczekuje` albo przerwane `w_trakcie`) i sprawdzają je
   jak tryb listy: render + axe-core + kroki modułów (alt, linki, fokus). Każda podstrona trafia do bazy od razu.
   Paczka ma 300 s; podstrony, na które zabrakło czasu, wracają do `oczekuje`. Po paczce zadanie samo zleca
   następną albo `zakoncz_skan` – paczki jednej witryny idą więc po kolei.
3. **Zakończenie** (`zakoncz_skan`): kroki skanu (deklaracja – zwykle z migawki strony startowej, przeglądarka
   startuje tylko, gdy krok jej potrzebuje), **podsumowanie witryny zapisane raz** w `skan.podsumowanie`
   (migracja 0004; API liczy je na bieżąco tylko w trakcie skanu) i status: `zakonczony`, gdy choć jedna
   podstrona sprawdzona, inaczej `blad`.

Odporność (DoD sprintu 3):

| Sytuacja | Co się dzieje |
|---|---|
| Podstrona: timeout, robots.txt, wyjątek axe | podstrona `blad` z opisem, paczka idzie dalej |
| Podstrona zwraca HTTP ≥ 400 (np. 500 serwera, 404) | podstrona `blad` („Strona zwróciła błąd HTTP 500”), bez problemów axe ze strony błędu (uwaga z PR #46) – także w trybie listy |
| Cała paczka (przeglądarka nie wstała, baza chwilowo niedostępna, limit czasu zadania) | ponowienie po 15 s i 30 s; po 2 nieudanych ponowieniach podstrony paczki dostają `blad`, łańcuch idzie dalej |
| Padnięty worker | `acks_late` – zadanie wraca do kolejki, podstrony `w_trakcie` są brane jeszcze raz |
| To samo zadanie dostarczone drugi raz | każde zadanie sprawdza status skanu – po zakończeniu nic nie robi |

**Limit tempa.** Jeden `RateLimiter` na zadanie, a chwila ostatniego zapytania przechodzi między zadaniami przez
`skan.ostatnie_zapytanie` – pauza obowiązuje też między odkrywaniem a pierwszą paczką i między paczkami. Gdy
strona startowa przekierowała na inną witrynę (np. `gmina.pl` → `bip.gmina.pl`), pauza liczy się dla hosta
z `skan.odkrywanie["site_url"]` (uwaga z PR #44). Równolegle działają skany różnych witryn.

**Postęp w API.** `GET /skany/{id}`: `etap` (`odkrywanie` → `skanowanie` → `zakonczenie` → `koniec`),
`planowane_podstrony` = odkryte, `liczba_podstron` = sprawdzone, `dokumenty` (PDF/DOC z witryny), `uwagi`
(przekierowanie startowej, limit czasu odkrywania, adresy zablokowane w robots.txt). `GET /skany/{id}/podstrony`
pokazuje `status` każdej podstrony.

## Decyzje (uzgodnione z osobą 1)

- ✅ **Dwa przejścia** – odkrywanie, potem skan paczek (prostsze, ponawianie, postęp znany z góry). Jedno przejście
  (axe w haku `on_page` crawlera) – możliwa optymalizacja później.
- ✅ **Format listy** – `crawl.json` w folderze skanu do diagnostyki, w bazie podstrony `oczekuje`
  (migracja 0003, [model-danych.md](model-danych.md)).
- ✅ **Limity** – `glebokosc` 0–5 (domyślnie 2), `max_podstron` 1–50 (domyślnie 20, licząc startową).
- ✅ **Przekierowanie startowej na inną witrynę** – skan sprawdza witrynę docelową, `url_startowy` się nie zmienia,
  a API pokazuje to w `uwagi`.
- ✅ **Tryb „lista”** zostaje jednym zadaniem (`wykonaj_skan`) – bez zmian dla klientów ze sprintu 2.
- ❓ Wspólny limit tempa w Redisie (równoległe paczki jednej witryny) – nie w tym sprincie; łańcuch po kolei
  oszczędza małe serwery gmin.
