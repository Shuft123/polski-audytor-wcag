# Formularze testowe – komunikaty błędów (pod F12, sprint 4)

Przygotowane w sprincie 3 przez osobę 5, dla modułu oceny komunikatów błędów formularzy (F12, sprint 4).
Każdy plik to mały formularz „gminny” po polsku, w stanie **po błędnym wysłaniu** – komunikaty są już w HTML,
więc wystarczy wczytać stronę. Wyjątek: `06-…` – komunikaty dopisuje skrypt po kliknięciu `#wyslij`
(test w przeglądarce, komunikat o stanie – WCAG 4.1.3).

| Plik | Czego dotyczy | Kryteria WCAG |
|---|---|---|
| `01-poprawny-kontakt.html` | wzorzec – nic do zgłoszenia | – |
| `02-blad-tylko-kolorem.html` | błąd sygnalizowany tylko czerwoną ramką | 3.3.1, 1.4.1 |
| `03-komunikat-niepowiazany.html` | ogólny komunikat bez wskazania pola | 3.3.1, 3.3.3, 1.3.1 |
| `04-placeholder-zamiast-etykiety.html` | placeholder zamiast etykiety | 4.1.2, 3.3.2 |
| `05-ogolny-komunikat.html` | „Nieprawidłowa wartość” bez podpowiedzi | 3.3.3 |
| `06-komunikat-bez-ogloszenia.html` | komunikaty bez `role="alert"` / `aria-live` | 4.1.3, 3.3.1 |
| `07-komunikaty-po-angielsku.html` | komunikaty w innym języku niż strona | 3.1.2, 3.3.3 |
| `08-platnosc-bez-potwierdzenia.html` | płatność bez podsumowania i potwierdzenia | 3.3.4 |

Oczekiwane wyniki (pole, kryterium, opis, czym wykrywać: `axe` / `reguly` / `ai` / `reczne`) –
[`oczekiwane.json`](oczekiwane.json). Spójność plików z tą listą sprawdza `tests/deklaracja/test_formularze.py`.

Podgląd w przeglądarce: `python -m http.server -d tests/data/formularze 8091`, potem http://127.0.0.1:8091/.
