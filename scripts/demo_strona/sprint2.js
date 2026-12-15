/* Strona pokazowa – zakładki sprintu 2 (po jednej na osobę). Korzysta z pomocników ze strona.html:
   $, esc, liczba, ostrzezenia, obraz, ustawStatus, ZNACZEK_STATUSU, ZNACZEK_WAGI, WERDYKT_FOKUSU. */
"use strict";

window.sprint = 2;
const zakladki2 = [...document.querySelectorAll("#zakladki-s2 [role=tab]")];
let aktywna2 = "crawl";
let trwa2 = false;
let ostatniCrawl = null;     // wynik ostatniego crawlingu – adresy dla osób 2 i 6, pliki PDF

const NAPIS_PRZYCISKU = {crawl: "Crawluj witrynę", lista: "Skanuj podstrony", alt: "Oceń alty",
                         fokus: "Testuj fokus", deklaracja: "Sprawdź deklarację", backend: "Zleć skan przez API"};

/* ---------- przełącznik sprintów ---------- */
function pokazSprint(nr) {
  window.sprint = nr;
  document.querySelectorAll("[data-sprint]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.sprint) === nr)));
  $("#widok-s1").hidden = nr !== 1;
  $("#widok-s2").hidden = nr !== 2;
  if ($("#widok-s3")) $("#widok-s3").hidden = nr !== 3;
  ustawStatus("");
  if (nr === 1) pokaz(aktywna);
  else if (nr === 2) pokaz2(aktywna2);
  else window.pokaz3?.();
}
document.querySelectorAll("[data-sprint]").forEach((b) => b.addEventListener("click", () => pokazSprint(Number(b.dataset.sprint))));

/* ---------- zakładki sprintu 2 (klawiatura: strzałki, Home, End) ---------- */
function pokaz2(nazwa, fokus) {
  aktywna2 = nazwa;
  for (const t of zakladki2) {
    const ta = t.id === "tab2-" + nazwa;
    t.setAttribute("aria-selected", ta);
    t.tabIndex = ta ? 0 : -1;
    $("#" + t.getAttribute("aria-controls")).hidden = !ta;
    if (ta && fokus) t.focus();
  }
  $("#uruchom").textContent = NAPIS_PRZYCISKU[nazwa];
  if (nazwa === "fokus" && !$("#wynik2-wizja").innerHTML) wczytajModeleWizyjne();
  if (nazwa === "deklaracja" && !$("#s2-przyklad").options.length) wczytajPrzyklady();
}
zakladki2.forEach((t, i) => {
  t.addEventListener("click", () => pokaz2(t.id.slice(5)));
  t.addEventListener("keydown", (e) => {
    const n = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: zakladki2.length - 1}[e.key];
    if (n === undefined) return;
    e.preventDefault();
    pokaz2(zakladki2[(n + zakladki2.length) % zakladki2.length].id.slice(5), true);
  });
});

/* ---------- uruchamianie: zadanie w tle + odpytywanie o postęp ---------- */
const czekaj = (ms) => new Promise((r) => setTimeout(r, ms));
const liczbaPola = (sel, dom) => Number($(sel).value) || dom;
const linie = (sel) => $(sel).value.split(/\s+/).map((x) => x.trim()).filter(Boolean);

async function zapytanie(adres, opcje) {
  const odp = await fetch(adres, opcje);
  const dane = await odp.json().catch(() => ({}));
  if (!odp.ok) {
    const opis = Array.isArray(dane.detail) ? dane.detail.map((d) => d.msg).join("; ") : dane.detail;
    throw new Error(opis || `Błąd serwera (HTTP ${odp.status})`);
  }
  return dane;
}
const post = (adres, dane) => zapytanie(adres, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(dane)});

function zablokuj(tak) {
  trwa2 = tak;
  document.querySelectorAll("#formularz button, [role=tab], [data-sprint], #widok-s2 form button").forEach((b) => b.disabled = tak);
}

function pokazPostep(z, cel) {
  const log = `<div class="postep" aria-hidden="true">${esc(z.postep.join("\n"))}</div>`;
  ustawStatus(`Trwa… ${z.czas_s} s`, true);
  if (z.akcja === "crawl" && z.czesciowe.length) cel.innerHTML = log + tabelaCrawla(z.czesciowe);
  else cel.innerHTML = log;
}

async function wykonajZadanie(adres, dane, cel, widok) {
  const {id} = await post(adres, dane);
  for (;;) {
    await czekaj(1000);
    const z = await zapytanie(`/api/s2/zadania/${id}`);
    if (z.stan === "trwa") { pokazPostep(z, cel); continue; }
    if (z.stan === "blad") throw new Error(z.blad);
    cel.innerHTML = widok(z.wynik);
    ustawStatus(`Gotowe w ${z.czas_s} s.` + (z.wynik.uwagi ? " " + esc(z.wynik.uwagi.join(" ")) : ""));
    return z.wynik;
  }
}

async function uruchomS2(akcja = aktywna2, zadanieWlasne = null) {
  if (trwa2) return;
  const url = $("#url").value.trim();
  if (!zadanieWlasne && !/^https?:\/\/\S+$/i.test(url)) {
    ustawStatus('<div class="komunikat blad">Podaj pełny adres zaczynający się od http:// lub https://</div>');
    $("#url").focus();
    return;
  }
  zablokuj(true);
  ustawStatus("Uruchamiam…", true);
  try {
    if (zadanieWlasne) await zadanieWlasne();
    else if (akcja === "crawl") {
      ostatniCrawl = await wykonajZadanie("/api/s2/crawl", {url, glebokosc: liczbaPola("#s2-glebokosc", 1),
        max_stron: liczbaPola("#s2-max-stron", 8), max_czas_s: liczbaPola("#s2-max-czas", 120)}, $("#wynik2-crawl"), htmlCrawl);
      uzupelnijPdf();
    } else if (akcja === "lista") {
      await wykonajZadanie("/api/s2/lista", {url, podstrony: linie("#s2-podstrony"),
        max_podstron: liczbaPola("#s2-max-podstron", 5)}, $("#wynik2-lista"), htmlLista);
    } else if (akcja === "alt") {
      await wykonajZadanie("/api/s2/alt", {url}, $("#wynik2-alt"), htmlAlty);
    } else if (akcja === "fokus") {
      await wykonajZadanie("/api/s2/fokus", {url, max_krokow: liczbaPola("#s2-max-krokow", 30)}, $("#wynik2-fokus"), htmlFokus2);
    } else if (akcja === "deklaracja") {
      await wykonajZadanie("/api/s2/deklaracja", {url}, $("#wynik2-deklaracja"), (d) => htmlDeklaracja2(d.wynik));
    } else if (akcja === "backend") {
      await skanPrzezApi(url);
    }
  } catch (err) {
    ustawStatus(`<div class="komunikat blad"><strong>Nie udało się:</strong> ${esc(err.message)}</div>`);
  } finally {
    zablokuj(false);
  }
}

/* ---------- osoba 1: crawling ---------- */
const STATUS_STRONY = {ok: ["sprawdzona", "z-ok"], blad: ["błąd", "z-blad"], pominieta: ["pominięta", "z-neutral"]};
const POWOD_STOPU = {kolejka_pusta: "przeszedł wszystkie znalezione strony", limit_stron: "osiągnięty limit stron",
                     limit_czasu: "osiągnięty limit czasu", strona_startowa_niedostepna: "strona startowa niedostępna"};

function tabelaCrawla(strony) {
  const wiersze = strony.map((p, i) => {
    const [st, kl] = STATUS_STRONY[p.status] || [p.status, "z-neutral"];
    return `<tr><td>${i + 1}</td>
      <td>${p.zrzut ? `<a href="${esc(p.zrzut)}" target="_blank" rel="noopener"><img class="miniatura" src="${esc(p.zrzut)}" alt="Zrzut: ${esc(p.title || p.url)}"></a>` : "–"}</td>
      <td><strong>${esc(p.title || "")}</strong><br><a href="${esc(p.final_url || p.url)}" target="_blank" rel="noopener">${esc(p.url)}</a>
        ${p.found_on ? `<br><small>znaleziona na: ${esc(p.found_on)}</small>` : ""}
        ${(p.warnings || []).map((w) => `<br><small class="znaczek z-uwaga">${esc(w)}</small>`).join("")}
        ${p.reason ? `<br><small>${esc(p.reason)}</small>` : ""}</td>
      <td>${esc(p.depth)}</td><td><span class="znaczek ${kl}">${esc(st)}</span></td>
      <td>${p.http_status >= 400 ? `<span class="znaczek z-blad">${esc(p.http_status)}</span>` : esc(p.http_status ?? "–")}</td>
      <td>${esc(p.new_links ?? "–")}</td><td>${p.render_ms != null ? esc(Math.round(p.render_ms / 100) / 10) + " s" : "–"}</td></tr>`;
  }).join("");
  return `<div class="przewijana" tabindex="0" role="region" aria-label="Odwiedzone strony"><table>
    <caption class="sr">Strony odwiedzone przez crawler, w kolejności</caption>
    <thead><tr><th scope="col">Nr</th><th scope="col">Zrzut</th><th scope="col">Strona</th><th scope="col">Głębokość</th>
      <th scope="col">Status</th><th scope="col">HTTP</th><th scope="col">Nowe linki</th><th scope="col">Czas</th></tr></thead>
    <tbody>${wiersze}</tbody></table></div>`;
}

const listaAdresow = (tytul, adresy) => adresy.length ? `<details><summary>${esc(tytul)} (${adresy.length})</summary>
  <ul class="linki" tabindex="0">${adresy.map((u) => `<li>${esc(typeof u === "string" ? u : u.url || JSON.stringify(u))}</li>`).join("")}</ul></details>` : "";

function htmlCrawl(d) {
  const p = d.podsumowanie;
  return `
    <ul class="liczby" aria-label="Podsumowanie crawlingu">
      ${liczba(p.ok, "stron sprawdzonych")}
      ${liczba(p.blad, "z błędem")}
      ${liczba(p.max_glebokosc, "maks. głębokość")}
      ${liczba(p.nie_odwiedzone, "znalezione, nieodwiedzone")}
      ${liczba(p.zablokowane_robots, "zablokowane w robots.txt")}
      ${liczba(p.dokumenty, "dokumenty PDF/DOC")}
    </ul>
    <p>Zakończenie: <strong>${esc(POWOD_STOPU[d.stop_reason] || d.stop_reason)}</strong>.
      Witryna: <code>${esc(d.site_url || d.start_url)}</code>. Migawki i <code>crawl.json</code>: <code>${esc(d.folder)}</code>
      ${d.crawl_json ? ` – <a href="${esc(d.crawl_json)}" target="_blank" rel="noopener">otwórz crawl.json</a>` : ""}.</p>
    ${tabelaCrawla(d.strony_z_zrzutami)}
    ${listaAdresow("Znalezione, ale nieodwiedzone (limit)", d.not_visited || [])}
    ${listaAdresow("Zablokowane przez robots.txt – nie odwiedzane", d.blocked_by_robots || [])}
    ${listaAdresow("Dokumenty PDF/DOC – do osobnego audytu", d.documents || [])}
    <p class="opis">Adresy z tego crawlingu można wstawić w zakładkach osób 2 i 6.</p>`;
}

function adresyZCrawla() {
  if (!ostatniCrawl) return [];
  const start = ostatniCrawl.strony_z_zrzutami.find((p) => p.status === "ok");
  return ostatniCrawl.strony_z_zrzutami.filter((p) => p.status === "ok" && p !== start && (p.http_status || 200) < 400)
    .map((p) => p.final_url || p.url);
}
function wstawZCrawla(pole) {
  const adresy = adresyZCrawla();
  if (!adresy.length) {
    ustawStatus('<div class="komunikat uwaga">Najpierw uruchom crawling w zakładce osoby 1 (z głębokością co najmniej 1).</div>');
    return;
  }
  $(pole).value = adresy.join("\n");
  ustawStatus(`Wstawiono ${adresy.length} adresów z crawlingu.`);
}
$("#s2-z-crawla").addEventListener("click", () => wstawZCrawla("#s2-podstrony"));
$("#s2-backend-z-crawla").addEventListener("click", () => wstawZCrawla("#s2-backend-podstrony"));

function uzupelnijPdf() {
  const pdfy = (ostatniCrawl?.documents || []).map((d) => typeof d === "string" ? d : d.url).filter((u) => /\.pdf(\?|$)/i.test(u || ""));
  $("#s2-pdf-lista").innerHTML = pdfy.map((u) => `<option value="${esc(u)}"></option>`).join("");
  if (pdfy.length && !$("#s2-pdf-url").value) $("#s2-pdf-url").value = pdfy[0];
}

/* ---------- osoba 2: skan listy podstron, rozpoznanie PDF ---------- */
function htmlLista(d) {
  const wiersze = d.strony.map((s, i) => {
    const pod = s.podsumowanie || {wg_statusu: {}, wg_wagi: {}};
    return `<tr><td>${i + 1}</td>
      <td>${s.zrzut ? `<a href="${esc(s.zrzut)}" target="_blank" rel="noopener"><img class="miniatura" src="${esc(s.zrzut)}" alt="Zrzut podstrony ${esc(s.url)}"></a>` : "–"}</td>
      <td><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.url)}</a>
        ${s.blad ? `<br><span class="znaczek z-blad">błąd</span> ${esc(s.blad)}` : ""}
        ${s.wynik_json ? `<br><a class="znaczek z-neutral" href="${esc(s.wynik_json)}" target="_blank" rel="noopener">wynik.json</a>` : ""}</td>
      <td>${s.blad ? "–" : esc(s.http_status)}</td>
      <td>${s.blad ? "–" : esc(pod.liczba_problemow)}</td><td>${s.blad ? "–" : esc(pod.wg_statusu.blad)}</td>
      <td>${s.blad ? "–" : esc(pod.wg_statusu.do_weryfikacji)}</td><td>${s.blad ? "–" : esc(pod.wg_wagi.krytyczna)}</td></tr>`;
  }).join("");
  const suma = d.strony.reduce((a, s) => a + (s.problemy || []).length, 0);
  const zBledem = d.strony.filter((s) => s.blad).length;
  return `
    <ul class="liczby" aria-label="Podsumowanie skanu listy">
      ${liczba(d.adresy.length, "podstron w skanie")}
      ${liczba(d.pominiete.length, "pominiętych z listy")}
      ${liczba(zBledem, "podstron z błędem")}
      ${liczba(suma, "problemów razem")}
    </ul>
    ${d.pominiete.length ? `<div class="komunikat uwaga"><strong>Pominięte adresy:</strong><br>${d.pominiete.map(esc).join("<br>")}</div>` : ""}
    <div class="przewijana" tabindex="0" role="region" aria-label="Wyniki podstron"><table>
      <caption class="sr">Wyniki axe-core dla każdej podstrony</caption>
      <thead><tr><th scope="col">Nr</th><th scope="col">Zrzut</th><th scope="col">Podstrona</th><th scope="col">HTTP</th>
        <th scope="col">Problemy</th><th scope="col">Błędy</th><th scope="col">Do weryfikacji</th><th scope="col">Krytyczne</th></tr></thead>
      <tbody>${wiersze}</tbody></table></div>
    <p>Wyniki (<code>wynik.json</code> każdej podstrony): <code>${esc(d.folder)}</code>.</p>`;
}

const OPIS_PDF = {otagowany: "Otagowany (struktura dla czytnika ekranu)", bez_suspects: "Bez podejrzanych tagów (Suspects)",
  metadane_xmp: "Metadane XMP", tytul: "Tytuł dokumentu", wyswietla_tytul: "Wyświetla tytuł zamiast nazwy pliku",
  jezyk: "Język dokumentu", alt_ilustracji: "Ilustracje mają tekst alternatywny", identyfikator_pdfua: "Oznaczenie PDF/UA",
  tekst_nie_skan: "Tekst, a nie skan (każda strona ma warstwę tekstu)"};

function htmlPdf(d) {
  const sz = d.szczegoly || {};
  const wiersze = Object.entries(d.sprawdzenia).map(([k, ok]) => `<tr><td>${esc(OPIS_PDF[k] || k)}</td>
    <td>${ok ? '<span class="znaczek z-ok">tak</span>' : '<span class="znaczek z-blad">nie</span>'}</td>
    <td>${esc((d.reguly[k] || []).join(" · "))}</td></tr>`).join("");
  const zle = Object.values(d.sprawdzenia).filter((v) => !v).length;
  return `
    <ul class="liczby" aria-label="Podsumowanie PDF">
      ${liczba(`${Object.keys(d.sprawdzenia).length - zle}/${Object.keys(d.sprawdzenia).length}`, "sprawdzeń spełnionych")}
      ${liczba(sz.strony ?? "?", "stron")}
      ${liczba(sz.figury ?? "?", "ilustracji")}
      ${liczba(`${d.rozmiar_kb} KB`, "rozmiar")}
    </ul>
    <table><caption>Sprawdzenia dostępności PDF – <a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.url)}</a></caption>
      <thead><tr><th scope="col">Sprawdzenie</th><th scope="col">Wynik</th><th scope="col">Reguła PDF/UA · WCAG</th></tr></thead>
      <tbody>${wiersze}</tbody></table>
    <p>Język: ${esc(sz.lang || "brak")}, ilustracje bez altu: ${esc(sz.figury_bez_alt ?? "?")}, strony bez tekstu: ${esc(sz.strony_bez_tekstu ?? "?")}.</p>`;
}

$("#s2-pdf-formularz").addEventListener("submit", (e) => {
  e.preventDefault();
  const url = $("#s2-pdf-url").value.trim();
  uruchomS2("pdf", async () => {
    if (!/^https?:\/\/\S+$/i.test(url)) throw new Error("Podaj adres pliku PDF (http:// lub https://).");
    await wykonajZadanie("/api/s2/pdf", {url}, $("#wynik2-pdf"), htmlPdf);
  });
});

/* ---------- osoba 3: moduł oceny altów ---------- */
const WERDYKT_ALTU = {ok: ["w porządku", "z-ok"], blad: ["błąd", "z-blad"], do_weryfikacji: ["do weryfikacji", "z-uwaga"],
                      nieocenione: ["reguły nie rozstrzygają", "z-neutral"]};

function htmlAlty(d) {
  const ile = (w) => d.obrazy.filter((o) => (o.ocena?.werdykt || "ukryty") === w).length;
  const wiersze = d.obrazy.map((o) => {
    const [t, kl] = o.ukryty ? ["ukryty (aria-hidden)", "z-neutral"] : (WERDYKT_ALTU[o.ocena.werdykt] || [o.ocena.werdykt, "z-neutral"]);
    return `<tr data-werdykt="${esc(o.ocena?.werdykt || "ukryty")}">
      <td>${o.src ? `<img class="miniatura-obrazu" src="${esc(o.src)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : "–"}</td>
      <td>${o.alt === null ? '<em>(brak atrybutu)</em>' : o.alt === "" ? '<em>(pusty)</em>' : esc(o.alt)}
        ${o.w_linku ? `<br><small>w linku: ${o.tekst_linku ? esc(o.tekst_linku) : "<em>bez innego tekstu</em>"}</small>` : ""}</td>
      <td><span class="znaczek ${kl}">${esc(t)}</span>${o.ocena && o.ocena.werdykt !== "nieocenione" ? `<br><small>${esc(o.ocena.kategoria)}</small>` : ""}</td>
      <td>${esc(o.ocena?.uzasadnienie || "")}${o.problem ? `<br><small>→ problem: ${esc(o.problem.opis)} (${esc(o.problem.zrodlo)}, waga ${esc(o.problem.waga)})</small>` : ""}</td>
      <td><small>${esc(o.kontekst)}</small></td></tr>`;
  }).join("");
  return `
    <ul class="liczby" aria-label="Podsumowanie oceny altów">
      ${liczba(d.obrazy.length, "obrazów na stronie")}
      ${liczba(ile("blad"), "błędy")}
      ${liczba(ile("do_weryfikacji"), "do weryfikacji")}
      ${liczba(ile("ok"), "w porządku")}
      ${liczba(ile("nieocenione"), "dla modelu (sprint 3)")}
    </ul>
    <p>Strona: <a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.url)}</a>. Problemy trafiają do wspólnego
      formatu jako <code>ai-alt-tekst</code>, status „do weryfikacji”, źródło „heurystyka” (reguły) albo „ai” (model).</p>
    <div class="przewijana" tabindex="0" role="region" aria-label="Ocena obrazów"><table>
      <caption class="sr">Obrazy na stronie i ocena ich tekstu alternatywnego</caption>
      <thead><tr><th scope="col">Obraz</th><th scope="col">Alt</th><th scope="col">Ocena</th><th scope="col">Uzasadnienie</th><th scope="col">Kontekst</th></tr></thead>
      <tbody>${wiersze || '<tr><td colspan="5">Brak obrazów na stronie.</td></tr>'}</tbody></table></div>
    ${htmlModelAlt(d.wyniki_modelu)}`;
}

function htmlModelAlt(m) {
  if (!m) return "";
  const wiersze = m.wiersze.map((x) => `<tr><td>${x.alt ? esc(x.alt) : "<em>(brak / pusty)</em>"}</td><td>${esc(x.kontekst)}</td>
    <td>${esc(x.oczekiwany)}</td><td>${esc(x.werdykt)}</td><td>${x.zrodlo === "ai" ? esc(x.model || "model") : "reguła"}</td>
    <td>${x.trafiony === "True" ? '<span class="znaczek z-ok">tak</span>' : '<span class="znaczek z-blad">nie</span>'}</td>
    <td>${esc(x.uzasadnienie)}</td></tr>`).join("");
  return `<div class="sekcja"><h3>Wyniki z modelem językowym (zapisane, Colab)</h3>
    <ul class="liczby" aria-label="Wyniki modelu">
      ${liczba(`${m.trafionych}/${m.przykladow}`, "zgodnych z oczekiwanym")}
      ${liczba(`${m.model_trafil}/${m.model_ocenil}`, "trafień modelu")}
    </ul>
    <p>Model: ${esc(m.modele.join(", ") || "–")}. Plik: <code>${esc(m.plik)}</code>.</p>
    <details><summary>Pokaż przykłady (${m.przykladow})</summary>
    <div class="przewijana" tabindex="0" role="region" aria-label="Wyniki modelu – przykłady"><table>
      <caption class="sr">Przykłady oceny altu modelem</caption>
      <thead><tr><th scope="col">Alt</th><th scope="col">Kontekst</th><th scope="col">Oczekiwany</th><th scope="col">Werdykt</th>
        <th scope="col">Kto ocenił</th><th scope="col">Trafiony</th><th scope="col">Uzasadnienie</th></tr></thead>
      <tbody>${wiersze}</tbody></table></div></details></div>`;
}

/* ---------- osoba 4: fokus w skanie, modele wizyjne ---------- */
function htmlFokus2(d) {
  const w = d.wynik, p = w.podsumowanie;
  const problemy = w.problemy.map((x) => {
    const krok = w.kroki.find((k) => k.selektor === x.selektor);
    return `<tr><td><span class="znaczek ${ZNACZEK_WAGI[x.waga] || "z-neutral"}">${esc(x.waga || "–")}</span></td>
      <td>${esc(x.opis)}<br><code>${esc(x.selektor)}</code>
        <br><small>źródło: ${esc(x.zrodlo)}, status: ${esc(x.status)}, pewność: ${esc(x.poziom_pewnosci ?? "–")}</small></td>
      <td>${krok?.porownanie ? `<a href="${esc(krok.porownanie)}" target="_blank" rel="noopener"><img class="miniatura" src="${esc(krok.porownanie)}" alt="Porównanie: element bez fokusu i z fokusem"></a>` : "–"}</td></tr>`;
  }).join("");
  return `
    ${ostrzezenia(w.ostrzezenia)}
    <ul class="liczby" aria-label="Podsumowanie testu fokusu">
      ${liczba(p.kroki, "elementów (Tab)")}
      ${liczba(p.ok, "fokus widoczny")}
      ${liczba(p.slaby, "fokus słaby")}
      ${liczba(p.brak, "brak fokusu")}
      ${liczba(w.problemy.length, "problemy (wspólny format)")}
    </ul>
    <p>Zakończenie: ${esc(w.zakonczenie)}.</p>
    <div class="siatka">
      <div>${obraz(d.mapa, "Mapa kolejności fokusu", "Mapa fokusu: numer = kolejność Tab, kolor = werdykt")}</div>
      <div>${problemy ? `<div class="przewijana" tabindex="0" role="region" aria-label="Problemy z fokusem"><table>
        <caption>Problemy – zrzuty porównania tylko dla nich (tryb skanu)</caption>
        <thead><tr><th scope="col">Waga</th><th scope="col">Problem</th><th scope="col">Porównanie</th></tr></thead>
        <tbody>${problemy}</tbody></table></div>` : "<p>Brak problemów z widocznością fokusu.</p>"}</div>
    </div>`;
}

async function wczytajModeleWizyjne() {
  const cel = $("#wynik2-wizja");
  try {
    const d = await zapytanie("/api/s2/modele-wizyjne");
    const proc = (v) => v == null ? "–" : `${Math.round(v * 100)}%`;
    const wiersze = d.modele.map((m) => `<tr><th scope="row">${esc(m.model)}</th><td>${esc(m.prob)}</td>
      <td>${esc(m.sredni_czas_s ?? "–")} s</td><td>${proc(m.poprawny_json)}</td><td>${proc(m.ocena_reczna)}</td>
      <td>${Object.entries(m.wg_zadania).map(([k, v]) => `${esc(k)}: ${esc(v.sredni_czas_s ?? "–")} s, ${proc(v.ocena_reczna)}`).join("<br>")}</td></tr>`).join("");
    const przyklady = d.modele.map((m) => `<details><summary>Przykładowe odpowiedzi – ${esc(m.model)}</summary>
      <ul>${m.przyklady.map((p) => `<li><strong>${esc(p.zrzut)} / ${esc(p.zadanie)}</strong> (${esc(p.czas_s)} s): <code>${esc(p.odpowiedz)}</code>
        ${p.uwagi ? `<br><em>${esc(p.uwagi)}</em>` : ""}</li>`).join("")}</ul></details>`).join("");
    cel.innerHTML = `<div class="przewijana" tabindex="0" role="region" aria-label="Porównanie modeli wizyjnych"><table>
      <caption class="sr">Porównanie modeli wizyjnych</caption>
      <thead><tr><th scope="col">Model</th><th scope="col">Prób</th><th scope="col">Średni czas</th><th scope="col">Poprawny JSON</th>
        <th scope="col">Ocena ręczna</th><th scope="col">Według zadania</th></tr></thead>
      <tbody>${wiersze}</tbody></table></div>${przyklady}`;
  } catch (err) {
    cel.innerHTML = `<div class="komunikat blad">${esc(err.message)}</div>`;
  }
}

/* ---------- osoba 5: walidator deklaracji ---------- */
const OCENA_DEKL = {zgodna: ["zgodna", "z-ok"], z_uwagami: ["z uwagami", "z-uwaga"], niezgodna: ["niezgodna", "z-blad"]};
const WYNIK_SPR = {ok: ["ok", "z-ok"], blad: ["błąd", "z-blad"], ostrzezenie: ["ostrzeżenie", "z-uwaga"],
                   nie_dotyczy: ["nie dotyczy", "z-neutral"]};
const KOLEJNOSC_SPR = {blad: 0, ostrzezenie: 1};
const slowa = (x) => String(x ?? "").replaceAll("_", " ");

function htmlWalidacji(v) {
  if (!v) return "<p>Walidacji nie wykonano (tryb bez sieci).</p>";
  if (v.wykonano === false) return `<div class="komunikat uwaga">Walidacji nie wykonano: ${esc(v.powod)}</div>`;
  const [ocena, kl] = OCENA_DEKL[v.ocena] || [v.ocena, "z-neutral"];
  const posortowane = [...v.sprawdzenia].sort((a, b) => (KOLEJNOSC_SPR[a.wynik] ?? 2) - (KOLEJNOSC_SPR[b.wynik] ?? 2));
  const wiersze = posortowane.map((s) => {
    const [t, k] = WYNIK_SPR[s.wynik] || [s.wynik, "z-neutral"];
    return `<tr data-wynik="${esc(s.wynik)}"><td><code>${esc(s.kod)}</code></td><td>${esc(s.wymog)}</td>
      <td><span class="znaczek ${k}">${esc(t)}</span></td><td>${esc(s.szczegoly)}</td></tr>`;
  }).join("");
  return `
    <p>Ocena deklaracji: <span class="znaczek ${kl}">${esc(ocena)}</span>
      – struktura: <strong>${esc(slowa(v.struktura))}</strong>, stan zgodności podany w deklaracji: <strong>${esc(slowa(v.stan_zgodnosci) || "nie ustalono")}</strong>
      (walidator ${esc(v.wersja_walidatora)}, warunki ${esc(v.wersja_warunkow)}).</p>
    <ul class="liczby" aria-label="Podsumowanie walidacji">
      ${liczba(v.sprawdzenia.length, "sprawdzeń")}
      ${liczba(v.liczba_bledow, "błędy")}
      ${liczba(v.liczba_ostrzezen, "ostrzeżenia")}
    </ul>
    <div class="przewijana" tabindex="0" role="region" aria-label="Sprawdzenia deklaracji"><table>
      <caption>Sprawdzenia (najpierw błędy i ostrzeżenia)</caption>
      <thead><tr><th scope="col">Kod</th><th scope="col">Wymóg</th><th scope="col">Wynik</th><th scope="col">Szczegóły</th></tr></thead>
      <tbody>${wiersze}</tbody></table></div>`;
}

function htmlDeklaracja2(w) {
  return `
    ${ostrzezenia(w.warnings)}
    <p>${w.found ? '<span class="znaczek z-ok">Znaleziono deklarację</span>' : '<span class="znaczek z-blad">Nie znaleziono deklaracji</span>'}
      ${w.declaration_url ? ` <a href="${esc(w.declaration_url)}" target="_blank" rel="noopener">${esc(w.declaration_url)}</a>` : ""}
      <br><small>Metoda: ${esc(w.method)}, pewność ${esc(w.confidence)}, stan: ${esc(w.status)}, identyfikatorów a11y-*: ${(w.a11y_ids || []).length}</small></p>
    ${htmlWalidacji(w.walidacja)}`;
}

async function wczytajPrzyklady() {
  try {
    const lista = await zapytanie("/api/s2/deklaracje-przyklady");
    $("#s2-przyklad").innerHTML = lista.map((p) => `<option value="${p.nr}">${esc(p.nazwa)} – oczekiwana: ${esc(p.ocena)}</option>`).join("");
  } catch (err) {
    ustawStatus(`<div class="komunikat blad">${esc(err.message)}</div>`);
  }
}
$("#s2-przyklad-formularz").addEventListener("submit", (e) => {
  e.preventDefault();
  uruchomS2("deklaracja", async () => {
    const d = await zapytanie(`/api/s2/deklaracje-przyklady/${$("#s2-przyklad").value}`);
    const [oc] = OCENA_DEKL[d.przyklad.walidacja.ocena] || [d.przyklad.walidacja.ocena];
    $("#wynik2-deklaracja").innerHTML = `
      <p>Przykład: <strong>${esc(d.przyklad.nazwa)}</strong> (${esc(d.przyklad.typ)}), plik <code>${esc(d.plik)}</code>,
        walidacja na dzień ${esc(d.data_walidacji)}.</p>
      <div class="komunikat ${d.zgodny ? "" : "blad"}" style="${d.zgodny ? "background:var(--ok-tlo);color:var(--ok);border:1px solid #9fd3ad" : ""}">
        Oczekiwana ocena: <strong>${esc(oc)}</strong> – walidator: <strong>${d.zgodny ? "zgodnie z oczekiwaną" : "INNA niż oczekiwana"}</strong>.
        ${d.przyklad.uwagi ? `<br><small>${esc(d.przyklad.uwagi)}</small>` : ""}</div>
      ${htmlWalidacji(d.wynik)}`;
    ustawStatus("Gotowe (bez sieci).");
  });
});

/* ---------- osoba 6: pełny skan przez API + worker ---------- */
const STATUS_SKANU = {oczekuje: ["oczekuje w kolejce", "z-neutral"], w_trakcie: ["w trakcie", "z-uwaga"],
                      zakonczony: ["zakończony", "z-ok"], blad: ["błąd", "z-blad"]};
const B = "/backend";

function htmlPodstronApi(skan, podstrony) {
  const [st, kl] = STATUS_SKANU[skan.status] || [skan.status, "z-neutral"];
  const wiersze = podstrony.map((p, i) => `<tr><td>${i + 1}</td>
    <td>${p.zrzut ? `<a href="${B}${esc(p.zrzut)}" target="_blank" rel="noopener"><img class="miniatura" src="${B}${esc(p.zrzut)}" alt="Zrzut podstrony ${esc(p.url)}"></a>` : "–"}</td>
    <td><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.url)}</a>${p.blad ? `<br><span class="znaczek z-blad">błąd</span> ${esc(p.blad)}` : ""}
      ${(p.ostrzezenia || []).map((w) => `<br><small class="znaczek z-uwaga">${esc(w)}</small>`).join("")}</td>
    <td>${esc(p.http_status ?? "–")}</td><td>${esc(p.liczba_problemow)}</td>
    <td>${p.test_fokusu ? (p.mapa_fokusu ? `<a href="${B}${esc(p.mapa_fokusu)}" target="_blank" rel="noopener">mapa fokusu</a>` : "tak") : "–"}</td></tr>`).join("");
  return `
    <p>Skan <strong>#${esc(skan.id)}</strong>: <span class="znaczek ${kl}">${esc(st)}</span>
      – przetworzono ${esc(skan.liczba_podstron)} z ${esc(skan.planowane_podstrony)} podstron, problemów: ${esc(skan.liczba_problemow)}.
      <a href="${B}/skany/${esc(skan.id)}" target="_blank" rel="noopener">GET /skany/${esc(skan.id)}</a> ·
      <a href="${B}/skany/${esc(skan.id)}/wyniki" target="_blank" rel="noopener">/wyniki (JSON)</a></p>
    ${skan.uwagi?.length ? `<div class="komunikat uwaga">${skan.uwagi.map(esc).join("<br>")}</div>` : ""}
    ${skan.opis_bledu ? `<div class="komunikat blad">${esc(skan.opis_bledu)}</div>` : ""}
    ${podstrony.length ? `<div class="przewijana" tabindex="0" role="region" aria-label="Podstrony skanu"><table>
      <caption class="sr">Podstrony skanu z API (GET /skany/{id}/podstrony)</caption>
      <thead><tr><th scope="col">Nr</th><th scope="col">Zrzut</th><th scope="col">Podstrona</th><th scope="col">HTTP</th>
        <th scope="col">Problemy</th><th scope="col">Test fokusu</th></tr></thead>
      <tbody>${wiersze}</tbody></table></div>` : ""}`;
}

function htmlWynikowApi(w) {
  const zrodla = {};
  for (const p of w.podstrony) for (const x of p.problemy || []) zrodla[x.zrodlo] = (zrodla[x.zrodlo] || 0) + 1;
  const fokus = w.podstrony.find((p) => p.fokus)?.fokus;
  const d = w.deklaracja;
  return `<div class="sekcja"><h3>Wyniki z API (GET /skany/{id}/wyniki)</h3>
    <ul class="liczby" aria-label="Problemy według źródła">
      ${Object.entries(zrodla).map(([k, v]) => liczba(v, `źródło: ${k}`)).join("") || liczba(0, "problemów")}
    </ul>
    ${fokus ? `<p><strong>Fokus</strong> (strona startowa, limit ${esc(fokus.limit_krokow)} kroków): widoczny ${esc(fokus.podsumowanie.ok)},
      słaby ${esc(fokus.podsumowanie.slaby)}, brak ${esc(fokus.podsumowanie.brak)} – ${esc(fokus.zakonczenie)}.</p>` : "<p>Test fokusu: nie wykonano.</p>"}
    ${d ? `<p><strong>Deklaracja</strong>: ${d.znaleziono ? `znaleziona – <a href="${esc(d.url_deklaracji)}" target="_blank" rel="noopener">${esc(d.url_deklaracji)}</a>` : "nie znaleziona"}
      (${esc(d.status)})${d.walidacja?.ocena ? `, walidacja: <span class="znaczek ${(OCENA_DEKL[d.walidacja.ocena] || [, "z-neutral"])[1]}">${esc(d.walidacja.ocena)}</span>
      (${esc(d.walidacja.liczba_bledow)} błędów, ${esc(d.walidacja.liczba_ostrzezen)} ostrzeżeń)` : ""}.</p>` : "<p>Deklaracja: nie sprawdzano.</p>"}
    </div>`;
}

async function skanPrzezApi(url) {
  const cel = $("#wynik2-backend");
  const pomin = [...document.querySelectorAll(".s2-pomin:checked")].map((c) => c.value);
  const skan0 = await post(`${B}/skany`, {url, podstrony: linie("#s2-backend-podstrony"),
    max_podstron: liczbaPola("#s2-backend-max", 3), pomin_kroki: pomin});
  const start = Date.now();
  for (;;) {
    await czekaj(1500);
    const [skan, podstrony] = await Promise.all([zapytanie(`${B}/skany/${skan0.id}`), zapytanie(`${B}/skany/${skan0.id}/podstrony`)]);
    cel.innerHTML = htmlPodstronApi(skan, podstrony);
    const s = Math.round((Date.now() - start) / 1000);
    if (skan.status === "zakonczony" || skan.status === "blad") {
      if (skan.status === "zakonczony") cel.innerHTML += htmlWynikowApi(await zapytanie(`${B}/skany/${skan0.id}/wyniki`));
      ustawStatus(`Skan #${skan0.id} ${skan.status === "blad" ? "zakończony błędem" : "zakończony"} po ${s} s.`);
      return;
    }
    ustawStatus(`Skan #${skan0.id}: ${(STATUS_SKANU[skan.status] || [skan.status])[0]} – ${skan.liczba_podstron}/${skan.planowane_podstrony} podstron, ${s} s`, true);
  }
}

if (!$("#widok-s3")) pokazSprint(2);       // ze stroną sprintu 3 widok wybiera sprint3.js
