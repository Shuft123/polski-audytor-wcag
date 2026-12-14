# Wspólny serwer modelu przez Tailscale (osoby 3 i 4)

Model (Ollama) działa na jednym komputerze z mocną kartą – **serwerze**. Pozostali (laptop na uczelni, osoba 4)
łączą się z nim przez [Tailscale](https://tailscale.com): prywatną sieć tylko między naszymi urządzeniami.
Ollama nie jest wystawiona do internetu, a kod nie wymaga zmian – zmienia się tylko adres.

```
laptop na uczelni ─┐
                   ├── Tailscale (szyfrowane, prywatne) ──> serwer: Ollama :11434 (Bielik, Gemma 3)
laptop osoby 4 ────┘
```

Rozwiązanie tymczasowe (demo, sprinty semestru 1). Docelowo: backend niezależny od naszych komputerów
(PLGrid LLM Lab) – wtedy zmienia się tylko `AUDYTOR_AI_URL` / `--base-url` i klucz.

## 1. Serwer (Windows, raz)

**Ollama i modele**
1. Zainstaluj Ollamę: <https://ollama.com/download/windows>.
2. Pobierz modele (PowerShell):
   ```
   ollama pull SpeakLeash/bielik-11b-v3.0-instruct:Q4_K_M
   ollama pull gemma3:4b
   ```
3. Pozwól Ollamie przyjmować połączenia spoza tego komputera i trzymać model w pamięci dłużej:
   ```
   setx OLLAMA_HOST 0.0.0.0:11434
   setx OLLAMA_KEEP_ALIVE 30m
   ```
   Potem **zamknij Ollamę** (ikona w zasobniku → Quit) i uruchom ją ponownie – zmienne czyta tylko przy starcie.

**Zapora – port 11434 tylko dla sieci Tailscale** (PowerShell **jako administrator**):
```
New-NetFirewallRule -DisplayName "Ollama (tylko Tailscale)" -Direction Inbound -Protocol TCP `
  -LocalPort 11434 -RemoteAddress 100.64.0.0/10 -Action Allow
```
`100.64.0.0/10` to adresy Tailscale – inne urządzenia z sieci domowej czy publicznej nie dostaną się do Ollamy.
Jeśli Windows przy pierwszym starcie Ollamy pytał o dostęp i zezwoliłeś dla sieci publicznych, sprawdź
w „Zapora Windows Defender → Zezwalaj aplikacji…”, czy Ollama nie jest otwarta dla wszystkich.

**Tailscale**
1. Zainstaluj: <https://tailscale.com/download/windows>, zaloguj się (konto Google/GitHub/Microsoft).
2. Sprawdź adres serwera: `tailscale ip -4` (np. `100.101.102.103`) – albo w aplikacji / panelu
   <https://login.tailscale.com/admin/machines>.

**Komputer nie może zasypiać**, gdy ma służyć jako serwer: Ustawienia → System → Zasilanie → Uśpienie: „Nigdy”
(przy zasilaniu sieciowym), albo `powercfg /change standby-timeout-ac 0`.

## 2. Udostępnienie serwera osobie 4 (raz)

1. Osoba 4 zakłada **własne** darmowe konto Tailscale i instaluje aplikację.
2. Właściciel serwera: panel <https://login.tailscale.com/admin/machines> → przy serwerze `…` → **Share** →
   link albo e-mail osoby 4. Udostępnia to tylko ten jeden komputer, nie całą sieć właściciela.
3. Osoba 4 akceptuje zaproszenie – serwer pojawia się na liście jej urządzeń. Łączy się po adresie `100.x.y.z`.

## 3. Klient (laptop – Windows, macOS, Linux)

1. Zainstaluj Tailscale i zaloguj się (na laptopie właściciela – to samo konto co na serwerze).
2. Test połączenia (przeglądarka albo terminal) – powinna przyjść lista modeli:
   ```
   curl http://100.101.102.103:11434/api/tags
   ```
3. Ustaw adres w `.env` (wzór: `.env.example`) albo w terminalu:
   ```
   AUDYTOR_AI_URL=http://100.101.102.103:11434/v1
   ```
   - PowerShell: `$env:AUDYTOR_AI_URL = "http://100.101.102.103:11434/v1"`
   - macOS / Linux: `export AUDYTOR_AI_URL=http://100.101.102.103:11434/v1`
4. Sprawdzenie od strony audytora (osoba 3):
   ```
   python -m audytor.ai sprawdz
   ```
   Skrypt modelu wizyjnego (osoba 4) przyjmuje adres w parametrze:
   ```
   python scripts/test_modelu_wizyjnego.py --model gemma3:4b --base-url http://100.101.102.103:11434/v1
   ```

### Worker w Dockerze

Adres `localhost` w kontenerze oznacza sam kontener, dlatego `docker compose` ma osobną zmienną. W pliku `.env`:
```
DOCKER_AI_URL=http://100.101.102.103:11434/v1
AUDYTOR_AI_W_SKANIE=1
AUDYTOR_AI_WIZJA_W_SKANIE=1
```
Bez `DOCKER_AI_URL` worker szuka Ollamy na komputerze, na którym działa Docker (`host.docker.internal`).

## 4. Przed demo

- Dzień wcześniej: `python -m audytor.ai sprawdz` z laptopa przez Tailscale (na tej samej sieci co na uczelni,
  np. eduroam albo hotspot z telefonu, jeśli eduroam blokuje Tailscale).
- Tuż przed pokazem: `python -m audytor.ai sprawdz` jeszcze raz – ładuje model do pamięci karty (rozgrzewka).
- **Pamięć karty (8 GB):** Bielik (~6,7 GB) i Gemma 3 4B (~3,3 GB) nie mieszczą się razem. Ollama sama
  wyładowuje jeden i ładuje drugi, ale zmiana kosztuje kilkanaście sekund – na pokazie osoby 3 i 4 po kolei,
  nie na przemian; przed swoją częścią rozgrzewka.
- **Plan awaryjny** (padł prąd/internet w domu, Tailscale nie działa na sieci uczelni):
  - wyniki z modelem przygotowane wcześniej: `wynik.json` z `audytor-ai-alt` i wynik ewaluacji (`--csv`);
  - na żywo tryb bez modelu: `audytor-ai-alt <migawka> --bez-modelu` – działa wszędzie, bez sieci.

## Najczęstsze problemy

| Objaw | Przyczyna / rozwiązanie |
|---|---|
| `sprawdz`: brak połączenia, `curl` wisi | Tailscale wyłączony na którymś komputerze; serwer uśpiony; brak reguły zapory |
| `curl` z serwera działa na `localhost`, z laptopa nie | Ollama słucha tylko na localhost – `OLLAMA_HOST` nieustawiony albo Ollama nie zrestartowana |
| `Nie ma modelu …` | Nazwa modelu inna niż na serwerze – `ollama list` na serwerze, popraw `AUDYTOR_AI_MODEL` |
| Pierwsza odpowiedź trwa > 20 s | Ładowanie modelu do karty – normalne raz; potem kilka sekund |
| Działa w domu, na uczelni nie | Sieć uczelni blokuje Tailscale – hotspot z telefonu |
