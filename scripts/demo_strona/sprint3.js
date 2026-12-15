/* Strona pokazowa – sprint 3: jeden skan witryny (tryb „witryna”) przez wbudowane API i zakładka dla każdej osoby.
   Korzysta z pomocników ze strona.html ($, esc, liczba, ostrzezenia, ustawStatus, ZNACZEK_*, WERDYKT_FOKUSU)
   i sprint2.js (zapytanie, post, czekaj, liczbaPola, zablokuj, htmlWalidacji, OCENA_DEKL, pokazSprint). */
"use strict";

const zakladki3 = [...document.querySelectorAll("#zakladki-s3 [role=tab]")];
const B3 = "/backend";
let aktywna3 = "odkrywanie";
let trwa3 = false;
let witrynyTestowe = [];
let ostatni3 = null;          // {skan, podstrony, wyniki, odkrywanie, zlecenie}

const ETAPY = [["oczekuje", "w kolejce"], ["odkrywanie", "odkrywanie podstron"], ["skanowanie", "skanowanie podstron"],
               ["zakonczenie", "zakończenie (deklaracja, podsumowanie)"], ["koniec", "koniec"]];
const STATUS_PODSTRONY = {oczekuje: ["oczekuje", "z-neutral"], w_trakcie: ["w trakcie", "z-uwaga"],
                          gotowa: ["gotowa", "z-ok"], blad: ["błąd", "z-blad"]};
const STOP_ODKRYWANIA = {dosc_adresow: "znalazł dość adresów – dalszych stron nie wczytywał",
                         kolejka_pusta: "przeszedł całą witrynę w limicie głębokości", limit_stron: "limit stron",
                         limit_czasu: "limit czasu", strona_startowa_niedostepna: "strona startowa niedostępna"};
const znaczek = (slownik, klucz) => { const [t, k] = slownik[klucz] || [klucz, "z-neutral"]; return `<span class="znaczek ${k}">${esc(t)}</span>`; };
const sciezka = (url) => { try { const u = new URL(url); return u.pathname + u.search; } catch { return url; } };
const tabela = (podpis, naglowki, wiersze, pusto = "Brak.") => `<div class="przewijana" tabindex="0" role="region" aria-label="${esc(podpis)}"><table>
  <caption>${esc(podpis)}</caption><thead><tr>${naglowki.map((n) => `<th scope="col">${esc(n)}</th>`).join("")}</tr></thead>
  <tbody>${wiersze.join("") || `<tr><td colspan="${naglowki.length}">${esc(pusto)}</td></tr>`}</tbody></table></div>`;

/* ---------- zakładki sprintu 3 ---------- */
function pokazZakladke3(nazwa = aktywna3, fokus) {
  aktywna3 = nazwa;
  for (const t of zakladki3) {
    const ta = t.id === "tab3-" + nazwa;
    t.setAttribute("aria-selected", ta);
    t.tabIndex = ta ? 0 : -1;
    $("#" + t.getAttribute("aria-controls")).hidden = !ta;
    if (ta && fokus) t.focus();
  }
  $("#uruchom").textContent = "Skanuj witrynę";
}
window.pokaz3 = () => pokazZakladke3(aktywna3);       // wołane przez pokazSprint(3) w sprint2.js
zakladki3.forEach((t, i) => {
  t.addEventListener("click", () => pokazZakladke3(t.id.slice(5)));
  t.addEventListener("keydown", (e) => {
    const n = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: zakladki3.length - 1}[e.key];
    if (n === undefined) return;
    e.preventDefault();
    pokazZakladke3(zakladki3[(n + zakladki3.length) % zakladki3.length].id.slice(5), true);
  });
});

/* ---------- lokalne witryny gmin (osoba 5) ---------- */
async function wczytajWitryny() {
  try {
    witrynyTestowe = await zapytanie("/api/s3/witryny-testowe");
    $("#s3-witryny").innerHTML = "Lokalne witryny gmin (osoba 5, bez internetu): " + witrynyTestowe.map((w, i) =>
      `<button type="button" class="lekki" data-witryna="${i}" title="${esc(w.opis)}">${esc(w.nazwa)}</button>`).join(" ")
      + " – albo dowolny adres w polu u góry.";
    $("#s3-witryny").querySelectorAll("[data-witryna]").forEach((b) => b.addEventListener("click", () => {
      $("#url").value = witrynyTestowe[Number(b.dataset.witryna)].url;
      ustawStatus(`Wybrano: ${esc(witrynyTestowe[Number(b.dataset.witryna)].nazwa)} – ${esc(witrynyTestowe[Number(b.dataset.witryna)].opis)}`);
    }));
  } catch (err) {
    $("#s3-witryny").textContent = `Lokalne witryny gmin niedostępne: ${err.message}`;
  }
}

/* ---------- skan witryny przez API ---------- */
function htmlPostepu(skan, podstrony) {
  const nr = ETAPY.findIndex(([e]) => e === skan.etap);
  const etapy = ETAPY.map(([e, opis], i) => `<li${i === nr ? ' aria-current="step"' : i < nr ? ' class="zrobiony"' : ""}>${esc(opis)}</li>`).join("");
  const wiersze = podstrony.map((p, i) => `<tr><td>${i + 1}</td><td>${znaczek(STATUS_PODSTRONY, p.status)}</td>
    <td><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(sciezka(p.url))}</a>${p.blad ? `<br><small>${esc(p.blad)}</small>` : ""}</td>
    <td>${p.sprawdzono ? esc(p.liczba_problemow) : "–"}</td><td>${p.test_fokusu ? "tak" : "–"}</td></tr>`);
  return `<p>Skan <strong>#${esc(skan.id)}</strong> (<code>POST /skany</code>, tryb „witryna”):
      przetworzono <strong>${esc(skan.liczba_podstron)}</strong> z ${esc(skan.planowane_podstrony)} podstron, problemów: ${esc(skan.liczba_problemow)}.</p>
    <ol class="etapy" aria-label="Etap skanu">${etapy}</ol>
    ${skan.opis_bledu ? `<div class="komunikat blad">${esc(skan.opis_bledu)}</div>` : ""}
    ${podstrony.length ? `<details${skan.etap === "koniec" ? "" : " open"}><summary>Podstrony w bazie (${podstrony.length}) – status na bieżąco</summary>
      ${tabela("Podstrony skanu (GET /skany/{id}/podstrony)", ["Nr", "Status", "Podstrona", "Problemy", "Fokus"], wiersze)}</details>` : ""}`;
}

async function uruchomS3() {
  if (trwa3) return;
  const url = $("#url").value.trim();
  if (!/^https?:\/\/\S+$/i.test(url)) {
    ustawStatus('<div class="komunikat blad">Podaj pełny adres zaczynający się od http:// lub https://</div>');
    $("#url").focus();
    return;
  }
  trwa3 = true;
  zablokuj(true);
  ustawStatus("Zlecam skan…", true);
  try {
    const zlecenie = {url, tryb: "witryna", glebokosc: liczbaPola("#s3-glebokosc", 2), max_podstron: liczbaPola("#s3-max", 8),
                      pomin_kroki: [...document.querySelectorAll(".s3-pomin:checked")].map((c) => c.value)};
    const skan0 = await post(`${B3}/skany`, zlecenie);
    const start = Date.now();
    let odkrywanieGotowe = false;
    for (;;) {
      await czekaj(1500);
      const [skan, podstrony] = await Promise.all([zapytanie(`${B3}/skany/${skan0.id}`), zapytanie(`${B3}/skany/${skan0.id}/podstrony`)]);
      $("#s3-postep").innerHTML = htmlPostepu(skan, podstrony);
      const s = Math.round((Date.now() - start) / 1000);
      if (!odkrywanieGotowe && podstrony.length && skan.etap !== "odkrywanie") {
        odkrywanieGotowe = true;           // wynik odkrywania jest już w bazie – pokaż go od razu
        const odkrywanie = await zapytanie(`/api/s3/odkrywanie/${skan0.id}`);
        $("#wynik3-odkrywanie").className = "";
        $("#wynik3-odkrywanie").innerHTML = htmlOdkrywania({skan, odkrywanie, zlecenie});
      }
      if (skan.status === "zakonczony" || skan.status === "blad") {
        const [wyniki, odkrywanie] = await Promise.all([
          skan.status === "zakonczony" ? zapytanie(`${B3}/skany/${skan0.id}/wyniki`) : null,
          zapytanie(`/api/s3/odkrywanie/${skan0.id}`)]);
        ostatni3 = {skan, podstrony, wyniki, odkrywanie, zlecenie, czas_s: s};
        pokazWyniki3();
        ustawStatus(`Skan #${skan0.id} ${skan.status === "blad" ? "zakończony błędem" : "zakończony"} po ${s} s – zobacz zakładki osób.`);
        return;
      }
      const etap = (ETAPY.find(([e]) => e === skan.etap) || [, skan.etap])[1];
      ustawStatus(`Skan #${skan0.id}: ${esc(etap)} – ${skan.liczba_podstron}/${skan.planowane_podstrony} podstron, ${s} s`, true);
    }
  } catch (err) {
    ustawStatus(`<div class="komunikat blad"><strong>Nie udało się:</strong> ${esc(err.message)}</div>`);
  } finally {
    trwa3 = false;
    zablokuj(false);
  }
}

function pokazWyniki3() {
  const d = ostatni3;
  const cele = {odkrywanie: htmlOdkrywania, szablon: htmlSzablonu, ai: htmlAi, fokus: htmlFokusu3, deklaracja: htmlDeklaracji3, kolejka: htmlKolejki};
  for (const [nazwa, f] of Object.entries(cele)) {
    const cel = $(`#wynik3-${nazwa}`);
    cel.className = "";
    try {
      cel.innerHTML = f(d);
    } catch (err) {
      cel.innerHTML = `<div class="komunikat blad">Nie udało się pokazać wyników: ${esc(err.message)}</div>`;
    }
  }
  podepnijRaport();
}

/* ---------- osoba 1: odkrywanie ---------- */
function htmlOdkrywania(d) {
  const o = d.odkrywanie, info = o.odkrywanie || {}, crawl = o.crawl || {};
  const wczytane = new Set((crawl.wczytane || []).map((p) => p.url));
  const czas = info.started_at && info.finished_at ? ((new Date(info.finished_at) - new Date(info.started_at)) / 1000).toFixed(1) : "?";
  const zMapy = o.podstrony.filter((p) => p.znaleziono_na === "sitemap.xml").length;
  const wiersze = o.podstrony.map((p, i) => `<tr><td>${i + 1}</td>
    <td><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(sciezka(p.url))}</a></td><td>${esc(p.glebokosc)}</td>
    <td>${p.znaleziono_na === "sitemap.xml" ? '<span class="znaczek z-uwaga">mapa witryny</span>' : p.znaleziono_na ? `link z ${esc(sciezka(p.znaleziono_na))}` : "strona startowa"}</td>
    <td>${wczytane.has(p.url) ? "tak" : '<span class="znaczek z-neutral">nie – z linku</span>'}</td>
    <td>${znaczek(STATUS_PODSTRONY, p.status)}${p.blad ? `<br><small>${esc(p.blad)}</small>` : ""}</td></tr>`);
  const sm = crawl.sitemap;
  const mapa = sm ? `<h3>Mapa witryny</h3>
    ${tabela("Pliki mapy witryny", ["Plik", "Status", "Adresów", "Błąd"], (sm.files || []).map((f) => `<tr><td>${esc(f.url)}</td>
      <td>${znaczek({ok: ["ok", "z-ok"], brak: ["brak mapy", "z-neutral"], blad: ["błąd", "z-blad"], zablokowany: ["robots.txt", "z-uwaga"], pominiety: ["ponad limit", "z-neutral"]}, f.status)}</td>
      <td>${esc(f.urls)}</td><td>${esc(f.error || "")}</td></tr>`), "Nie czytano mapy.")}
    ${ostrzezenia(sm.warnings)}` : "";
    const lokalna = witrynyTestowe.find((w) => d.zlecenie && d.zlecenie.url.startsWith(w.url));
  let zgodnosc = "";
  if (lokalna && lokalna.oczekiwane) {
    const ocz = new Set(lokalna.oczekiwane.podstrony.map((p) => new URL(p, lokalna.url).href));
    const jest = new Set(o.podstrony.map((p) => p.url));
    const brak = [...ocz].filter((u) => !jest.has(u)), nadmiar = [...jest].filter((u) => !ocz.has(u));
    zgodnosc = `<div class="komunikat ${brak.length || nadmiar.length ? "uwaga" : ""}" ${brak.length || nadmiar.length ? "" : 'style="background:var(--ok-tlo);color:var(--ok);border:1px solid #9fd3ad"'}>
      Witryna testowa „${esc(lokalna.nazwa)}”: oczekiwane podstrony ${ocz.size}, odkryte ${jest.size}
      ${brak.length || nadmiar.length ? `– różnice: ${[...brak.map((u) => "brak " + sciezka(u)), ...nadmiar.map((u) => "dodatkowo " + sciezka(u))].map(esc).join(", ")}. Wynik każdej podstrony w skanie – ostatnia kolumna tabeli.` : "– zgodnie z oczekiwanymi."}</div>`;
  }
  return `
    <ul class="liczby" aria-label="Podsumowanie odkrywania">
      ${liczba(o.podstrony.length, "podstron do skanu")}
      ${liczba(`${czas} s`, "czas odkrywania")}
      ${liczba(wczytane.size, "stron wczytanych")}
      ${liczba(zMapy, "z mapy witryny")}
      ${liczba((crawl.zablokowane_robots || []).length, "zablokowane w robots.txt")}
      ${liczba(o.dokumenty.length, "dokumenty PDF/DOC")}
    </ul>
    <p>Zakończenie: <strong>${esc(STOP_ODKRYWANIA[info.stop_reason] || info.stop_reason || "?")}</strong>.
      Znalezione, ale niewybrane (ponad limit): ${esc(crawl.nie_odwiedzone ?? "?")}.
      ${crawl.plik ? `<a href="${esc(crawl.plik)}" target="_blank" rel="noopener">crawl.json</a>` : ""}</p>
    ${zgodnosc}
    ${tabela("Odkryte podstrony – w kolejności skanu", ["Nr", "Podstrona", "Głębokość", "Skąd", "Wczytana przy odkrywaniu", "W skanie"], wiersze)}
    <p class="opis">Adres wzięty z linku bez wczytywania, który okaże się błędny (np. 404), skan oznacza jako podstronę
      z błędem – nic nie ginie po cichu. Kolejność to na razie najbliższe podstrony; reprezentatywna próba według
      WCAG-EM – kolejny sprint.</p>
    ${o.dokumenty.length ? `<details><summary>Dokumenty PDF/DOC (${o.dokumenty.length}) – do osobnego audytu</summary><ul class="linki">${o.dokumenty.map((u) => `<li>${esc(u)}</li>`).join("")}</ul></details>` : ""}
    ${mapa}`;
}

/* ---------- osoba 2: problemy z szablonu ---------- */
function htmlSzablonu(d) {
  if (!d.wyniki) return '<div class="komunikat uwaga">Skan zakończony błędem – brak podsumowania witryny.</div>';
  const p = d.wyniki.podsumowanie, pr = p.problemy;
  const grupy = p.szablon.map((g) => `<tr><td><span class="znaczek ${ZNACZEK_WAGI[g.waga] || "z-neutral"}">${esc(g.waga || "–")}</span></td>
    <td>${esc(g.opis)}<br><small><code>${esc(g.regula)}</code> · ${esc(g.zrodlo)} · WCAG ${esc((g.kryteria_wcag || []).join(", "))}</small></td>
    <td><strong>${esc(g.liczba_stron)} z ${esc(p.liczba_podstron)}</strong> (${Math.round(g.udzial * 100)}%)</td>
    <td><code>${esc(g.selektor)}</code></td></tr>`);
  const strony = p.podstrony.map((s) => `<tr><td><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(sciezka(s.url))}</a></td>
    <td>${esc(s.problemy)}</td><td>${esc(s.z_szablonu)}</td><td>${esc(s.unikalne)}</td></tr>`);
  const statusy = {};
  for (const x of d.podstrony) statusy[x.status] = (statusy[x.status] || 0) + 1;
  // Unikalne = problemy sprawdzonych podstron, których nie objęła żadna grupa szablonu (jak w podsumowaniu witryny).
  const wGrupach = new Set(p.szablon.flatMap((g) => g.klucze || []));
  const RANGA = {krytyczna: 0, powazna: 1, umiarkowana: 2, drobna: 3};
  const unikalne = d.wyniki.podstrony.filter((s) => !s.blad)
    .flatMap((s) => (s.problemy || []).filter((x) => x.status !== "odrzucony" && !wGrupach.has(x.id)).map((x) => ({...x, strona: s.url})))
    .sort((a, b) => (RANGA[a.waga] ?? 4) - (RANGA[b.waga] ?? 4));
  const wierszeUnikalnych = unikalne.map((x) => `<tr><td><span class="znaczek ${ZNACZEK_WAGI[x.waga] || "z-neutral"}">${esc(x.waga || "–")}</span></td>
    <td>${esc(x.opis)}<br><small><code>${esc(x.regula)}</code> · ${esc(x.zrodlo)}${(x.kryteria_wcag || []).length ? ` · WCAG ${esc(x.kryteria_wcag.join(", "))}` : ""}</small>
      ${x.fragment_html ? `<br><code>${esc(x.fragment_html.slice(0, 160))}</code>` : ""}</td>
    <td>${znaczek(ZNACZEK_STATUSU, x.status)}</td>
    <td><a href="${esc(x.strona)}" target="_blank" rel="noopener">${esc(sciezka(x.strona))}</a></td></tr>`);
  return `
    <ul class="liczby" aria-label="Problemy przed i po zgrupowaniu">
      ${liczba(pr.razem, "wystąpień problemów")}
      ${liczba(pr.z_szablonu, "z szablonu strony")}
      ${liczba(pr.unikalne, "właściwych dla treści")}
      ${liczba(pr.po_zgrupowaniu, "pozycji w raporcie po zgrupowaniu")}
    </ul>
    <p>Problem uznajemy za szablon, gdy występuje na co najmniej <strong>${esc(p.prog_stron)}</strong> z ${esc(p.liczba_podstron)} sprawdzonych podstron.
      Statusy podstron w bazie (migracja 0003): ${Object.entries(statusy).map(([k, v]) => `${znaczek(STATUS_PODSTRONY, k)} ${v}`).join(" ")}</p>
    ${tabela("Problemy z szablonu – jedna pozycja zamiast wielu", ["Waga", "Problem", "Na ilu podstronach", "Element"], grupy, "Brak problemów powtarzających się na wielu podstronach.")}
    ${tabela("Podstrony: ile problemów to szablon, a ile treść", ["Podstrona", "Problemy", "Z szablonu", "Unikalne"], strony)}
    ${tabela(`Problemy właściwe dla podstron – poza szablonem (${unikalne.length}), od najpoważniejszych`, ["Waga", "Problem", "Status", "Podstrona"],
      wierszeUnikalnych, "Brak – wszystkie problemy pochodzą z szablonu strony.")}`;
}

/* ---------- osoba 3: alty i cele linków ---------- */
const REGULY_AI = {"ai-alt-tekst": "alt obrazu", "ai-cel-linku": "cel linku"};
function htmlAi(d) {
  if (!d.wyniki) return '<div class="komunikat uwaga">Skan zakończony błędem – brak wyników.</div>';
  const problemy = d.wyniki.podstrony.flatMap((s) => (s.problemy || []).filter((x) => REGULY_AI[x.regula]).map((x) => ({...x, strona: s.url})));
  const ile = (r) => problemy.filter((x) => x.regula === r).length;
  const zrodla = {};
  for (const x of problemy) zrodla[x.zrodlo] = (zrodla[x.zrodlo] || 0) + 1;
  const wiersze = problemy.map((x) => `<tr><td>${esc(REGULY_AI[x.regula])}</td>
    <td>${esc(x.opis)}${x.fragment_html ? `<br><code>${esc(x.fragment_html.slice(0, 160))}</code>` : ""}</td>
    <td>${esc(x.zrodlo)}</td><td>${x.poziom_pewnosci != null ? esc(Math.round(x.poziom_pewnosci * 100) + "%") : "–"}</td>
    <td><a href="${esc(x.strona)}" target="_blank" rel="noopener">${esc(sciezka(x.strona))}</a></td></tr>`);
  return `
    <ul class="liczby" aria-label="Wyniki oceny altów i linków">
      ${liczba(ile("ai-alt-tekst"), "problemy z altami")}
      ${liczba(ile("ai-cel-linku"), "linki bez jasnego celu")}
      ${Object.entries(zrodla).map(([k, v]) => liczba(v, `źródło: ${k}`)).join("")}
    </ul>
    <p>Wszystkie mają status „do weryfikacji” – ocenę potwierdza audytor. Źródło „heurystyka” = reguła, „ai” = model.</p>
    ${tabela("Problemy z altami i celami linków na wszystkich podstronach", ["Rodzaj", "Problem", "Źródło", "Pewność", "Podstrona"], wiersze, "Nie znaleziono problemów z altami ani linkami.")}`;
}

/* ---------- osoba 4: fokus w witrynie ---------- */
function htmlFokusu3(d) {
  if (!d.wyniki) return '<div class="komunikat uwaga">Skan zakończony błędem – brak wyników.</div>';
  const strony = d.wyniki.podstrony;
  const zTestem = strony.filter((s) => s.fokus);
  const mapy = Object.fromEntries(d.podstrony.map((p) => [p.url, p.mapa_fokusu]));
  const wiersze = strony.map((s) => {
    const f = s.fokus;
    if (!f) return `<tr><td><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(sciezka(s.url))}</a></td>
      <td colspan="4">${s.blad || (s.http_status || 200) >= 400
        ? `<span class="znaczek z-blad">strona błędu</span> ${esc(s.blad || "HTTP " + s.http_status)} – fokus nie dotyczy`
        : '<span class="znaczek z-neutral">pominięta</span> szablon jak strony już zbadanej'}</td></tr>`;
    const p = f.podsumowanie || {};
    return `<tr><td><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(sciezka(s.url))}</a></td>
      <td>${esc(p.kroki ?? (f.kroki || []).length)} (limit ${esc(f.limit_krokow)})</td>
      <td>${znaczek(WERDYKT_FOKUSU, "ok")} ${esc(p.ok ?? 0)} ${znaczek(WERDYKT_FOKUSU, "slaby")} ${esc(p.slaby ?? 0)} ${znaczek(WERDYKT_FOKUSU, "brak")} ${esc(p.brak ?? 0)}</td>
      <td>${esc(f.zakonczenie)}</td>
      <td>${mapy[s.url] ? `<a href="${B3}${esc(mapy[s.url])}" target="_blank" rel="noopener">mapa fokusu</a>` : "–"}</td></tr>`;
  });
  return `
    <ul class="liczby" aria-label="Fokus w witrynie">
      ${liczba(strony.length, "sprawdzonych podstron")}
      ${liczba(zTestem.length, "z testem fokusu")}
      ${liczba(strony.filter((s) => !s.fokus && !s.blad && (s.http_status || 200) < 400).length, "pominiętych – ten sam szablon")}
    </ul>
    ${tabela("Test fokusu na podstronach", ["Podstrona", "Kroki Tab", "Werdykty", "Zakończenie", "Mapa"], wiersze)}`;
}

/* ---------- osoba 5: deklaracja v2 ---------- */
function htmlDeklaracji3(d) {
  if (!d.wyniki) return '<div class="komunikat uwaga">Skan zakończony błędem – brak wyników.</div>';
  const dk = d.wyniki.deklaracja;
  if (!dk) return "<p>Deklaracji nie sprawdzano (krok pominięty).</p>";
  return `
    ${ostrzezenia(dk.ostrzezenia)}
    <p>${dk.znaleziono ? '<span class="znaczek z-ok">Znaleziono deklarację</span>' : '<span class="znaczek z-blad">Nie znaleziono deklaracji</span>'}
      ${dk.url_deklaracji ? ` <a href="${esc(dk.url_deklaracji)}" target="_blank" rel="noopener">${esc(dk.url_deklaracji)}</a>` : ""}
      <br><small>Metoda: ${esc(dk.metoda)}, status: ${esc(dk.status)}, pewność ${esc(dk.pewnosc)}, identyfikatorów a11y-*: ${(dk.identyfikatory_a11y || []).length}</small></p>
    ${htmlWalidacji(dk.walidacja)}`;
}

/* ---------- osoba 6: kolejka, API, raport ---------- */
function htmlKolejki(d) {
  const s = d.skan;
  const czas = s.rozpoczeto && s.zakonczono ? Math.round((new Date(s.zakonczono) - new Date(s.rozpoczeto)) / 1000) : null;
  return `
    <ul class="liczby" aria-label="Przebieg skanu">
      ${liczba(s.planowane_podstrony, "podstron w skanie")}
      ${liczba(Math.ceil(s.planowane_podstrony / 5), "paczek po 5 podstron")}
      ${liczba(s.podstrony_z_bledem, "podstron z błędem")}
      ${liczba(czas != null ? `${czas} s` : "?", "czas skanu (od odkrywania)")}
    </ul>
    <p>Zlecenie: <code>POST /skany ${esc(JSON.stringify(d.zlecenie))}</code></p>
    <p>Wyniki z API: <a href="${B3}/skany/${esc(s.id)}" target="_blank" rel="noopener">GET /skany/${esc(s.id)}</a> ·
      <a href="${B3}/skany/${esc(s.id)}/podstrony" target="_blank" rel="noopener">/podstrony</a> ·
      <a href="${B3}/skany/${esc(s.id)}/wyniki" target="_blank" rel="noopener">/wyniki</a></p>
    ${s.uwagi?.length ? `<div class="komunikat uwaga">${s.uwagi.map(esc).join("<br>")}</div>` : ""}
    <p><button type="button" id="s3-raport" ${s.status === "zakonczony" ? "" : "disabled"}>Pobierz raport PDF</button>
      <span id="s3-raport-info" aria-live="polite"></span></p>`;
}

function podepnijRaport() {
  const b = $("#s3-raport");
  if (!b || !ostatni3) return;
  b.addEventListener("click", async () => {
    const info = $("#s3-raport-info");
    info.textContent = " Generuję…";
    try {
      const odp = await fetch(`${B3}/skany/${ostatni3.skan.id}/raport.pdf`);
      if (odp.status === 503) {
        info.textContent = " Generator PDF niedostępny na tym komputerze – WeasyPrint potrzebuje bibliotek GTK/Pango (w Dockerze działa).";
        return;
      }
      if (!odp.ok) throw new Error(`HTTP ${odp.status}`);
      const url = URL.createObjectURL(await odp.blob());
      const a = Object.assign(document.createElement("a"), {href: url, download: `raport-skan-${ostatni3.skan.id}.pdf`});
      document.body.append(a); a.click(); a.remove();
      info.textContent = " Pobrano.";
    } catch (err) {
      info.textContent = ` Nie udało się: ${err.message}`;
    }
  });
}

/* ---------- zapisane wyniki modeli i dane testowe ---------- */
async function wczytajZapisane() {
  try {
    const z = await zapytanie("/api/s3/zapisane");
    const l = z.linki;
    $("#zapisane3-ai").innerHTML = `<h3>Cel linku z modelem językowym (zapisane wyniki)</h3>
      <ul class="liczby" aria-label="Wyniki oceny linków">
        ${liczba(`${l.trafionych}/${l.przykladow}`, "zgodnych z oczekiwanym")}
        ${liczba(l.regula, "rozstrzygniętych regułą")}
      </ul>
      <p>Model: ${esc(l.model.join(", ") || "–")}. Plik: <code>${esc(l.plik)}</code>.</p>
      <details><summary>Przykłady (${l.przykladow})</summary>
      ${tabela("Ocena celu linku – przykłady", ["Nazwa linku", "Kontekst", "Oczekiwany", "Werdykt", "Kto", "Pewność", "Trafiony"],
        l.wiersze.map((w) => `<tr><td>${esc(w.nazwa) || "<em>(pusta)</em>"}</td><td>${esc(w.kontekst)}</td><td>${esc(w.oczekiwany)}</td>
          <td>${esc(w.werdykt)}</td><td>${w.zrodlo === "ai" ? "model" : "reguła"}</td><td>${esc(w.pewnosc)}</td>
          <td>${w.trafiony === "True" ? '<span class="znaczek z-ok">tak</span>' : '<span class="znaczek z-blad">nie</span>'}</td></tr>`))}</details>`;
    const a = z.alt_obraz;
    $("#zapisane3-wizja").innerHTML = `<h3>Czy alt pasuje do obrazu – model wizyjny (zapisane wyniki)</h3>
      <p>${esc(a.obrazow)} obrazów z migawek, każdy z altem pasującym i niepasującym (w tym „prawie pasującym”). Plik: <code>${esc(a.plik)}</code>.</p>
      ${tabela("Porównanie sposobów oceny", ["Sposób", "Niepasujące zakwestionowane", "Fałszywe alarmy"],
        a.metody.map((m) => `<tr><th scope="row">${esc(m.metoda)}</th><td>${esc(m.zakwestionowane)}/${esc(m.niepasujace)}</td><td>${esc(m.falszywe)}/${esc(m.pasujace)}</td></tr>`))}
      <details><summary>Szczegóły (${a.wiersze.length})</summary>
      ${tabela("Alt a obraz – szczegóły", ["Alt", "Pasuje", "Opis obrazu (model)", "Werdykt w skanie", "Uzasadnienie"],
        a.wiersze.map((w) => `<tr><td>${esc(w.alt)}</td><td>${w.pasuje === "True" ? "tak" : `nie${w.blad ? ` (${esc(w.blad)})` : ""}`}</td>
          <td><small>${esc(w.opis_obrazu)}</small></td><td>${esc(w.skan)}</td><td><small>${esc(w.uzasadnienie)}</small></td></tr>`))}</details>`;
    const f = z.formularze;
    $("#zapisane3-formularze").innerHTML = `<h3>Formularze testowe pod sprint 4 (komunikaty błędów)</h3>
      <p class="opis">${esc(f.opis)}</p>
      ${tabela("Formularze testowe i oczekiwane problemy", ["Formularz", "Oczekiwane problemy (WCAG)", "Uwagi"],
        f.lista.map((x) => `<tr><td><a href="/api/s3/formularz/${encodeURIComponent(x.plik)}" target="_blank" rel="noopener">${esc(x.plik)}</a></td>
          <td>${x.bez_problemow ? '<span class="znaczek z-ok">bez problemów</span>' : (x.oczekiwane || []).map((o) => `${esc(o.kryterium || o.wcag || "")} ${esc(o.opis || o.problem || "")}`).join("<br>")}</td>
          <td><small>${esc(x.uwagi || "")}</small></td></tr>`))}`;
  } catch (err) {
    $("#zapisane3-ai").innerHTML = `<div class="komunikat blad">${esc(err.message)}</div>`;
  }
}

wczytajWitryny();
wczytajZapisane();
pokazSprint(3);
