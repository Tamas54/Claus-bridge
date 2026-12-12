// Bridge UI v2 — „kabinüveg” (2026-11-22). Vanilla JS, build-lépés nélkül; minden adat a /api/ui/* utakról jön,
// a munkamenet-sütivel (httpOnly — a szkript nem látja, csak a böngésző küldi).
//
// KÖZÖS FELADATOK (11-23, a Kommandant: „nem látom a boardon … azt se, h meg lettek kérdezve”): a munkapadon az
// `ai_task` feladatai beszédes állapottal (melyik ügynök válaszolt már, készül-e az összefoglaló); kattintásra a leírás,
// a válaszok a modellel, az összefoglaló, a DOCX — és a „Szólj bele” mező, amiből folytató feladat indul.
//
// Bal sáv: az ügynökök (Claus/Feldwebel a fő asszisztens, a Leutnant — 11-30, a Kommandant hadnagya, Claude Sonnet —,
// Kimi, DeepSeek, GLM, Faber) állapottal, alattuk a
// FELADAT-ÜGYNÖKÖK (11-23: a Kommandant saját, névvel ellátott munkásai — „+ Új ügynök”, saját ablak a futásokkal, a
// költéssel és a Futtasd most / Leállít / Újraindít / Megszüntet gombokkal), alatta a beszélgetések (postaláda,
// viták). Közép: beszélgetés a választott ügynökkel — gépelésjelző, élő
// eszközhívás-sorok, a válasz alatt halványan a VALÓBAN kiszolgáló modell. Jobb sáv, „munkapad”: jóváhagyásra váró
// tételek gombokkal, friss események, LLM-költés. Telefonon egy oszlop, a két sáv fiókba kerül.
//
// NYOM ÉS TANULÓ (11-29, Opus-prompt 01): a lezárt élő kabin-kör válasza alatt halk 👍 / 👎 (a kör nyomára ír,
// `/api/ui/nyom/jel`); a munkapadon a „Tanuló” kártya (mód, nyomok, eltérés a kézi szinttáblától) — csak olvasás.
//
// FELADAT-FŐKÖNYV (11-30, Opus-prompt 08/B): a munkapad „Feladatok” blokkja a főkönyvből olvas (rád vár — bíbor —
// elöl): állapot, terv, lépések, teljesülési feltétel, kérdés, eredmény, „Válasz” (arany) és „Leállít”. A feladat üzenete
// a beszélgetésben „Válasz a feladatnak” gombot kap; a feladat linkje `?nezet=feladatok&feladat=12`.

import { diktalas } from './diktalas.js';
import { utazasRajzol } from './utazas.js';   // 12-01: az Utazás nézet (ár-összevető)
import { memoriaRajzol } from './memoria.js';   // 12-02: a Memória nézet (USER/MEMORY — Hermes h1)
import { kezdemenyezesBlokk } from './javaslatok.js';   // 12-02: a Javaslatok és az Incidensek kártyája
import { skillMuveletek, skillReszlet } from './skillek.js';   // 12-02: skill-napló, zár, kitűzés, archívum, telepítés
import { beallit as openuiBeallit, hely as openuiHely } from './openui.js';   // 12-02: az ügynök ```openui felülete
import { attekintesRajzol, attekintesSzamok } from './attekintes.js';   // 12-12: az Áttekintés (mi vár, mi fut, mi van ütemezve)

const UGYNOK = {
  feldwebel: { betu: 'C', szin: '#e6b84a', rovid: 'Claus' },
  leutnant: { betu: 'L', szin: '#a9d36b', rovid: 'Leutnant' },
  kimi: { betu: 'K', szin: '#b3a2f2', rovid: 'Kimi' },
  deepseek: { betu: 'D', szin: '#86acf5', rovid: 'DeepSeek' },
  glm5: { betu: 'E', szin: '#66cfa2', rovid: 'Ergo' },   // 12-06: a GLM-5.3 helyén az Amazon Ergo 1.0
  faber: { betu: 'F', szin: '#e2905c', rovid: 'Faber' },
};
// nem ablak, csak beszélő: a gépi Claus (Claude Code a Kommandant gépén) válasza a Claus-beszélgetésben (11-25)
const BESZELO_JEL = { 'cli-claus': { betu: '🖥', szin: '#aab3cc', rovid: 'Claus · a gépen' },
  // 11-30 (08/B): a feladat-főkönyv üzenete (kérdés, bejelentkezés, eredmény) a beszélgetésben
  feladat: { betu: '📋', szin: 'var(--card-2)', rovid: 'Feladat' } };
const HELYKITOLTO = {
  feldwebel: 'Írj Clausnak, vagy mondd el a mikrofonnal…',
  leutnant: 'Adj feladatot a Leutnantnak…',
  kimi: 'Kérdezd Kimit…',
  deepseek: 'Kérdezd DeepSeeket…',
  glm5: 'Kérdezd az Ergót…',
  faber: 'Mit tanuljon meg a Faber?',
  vita: 'Hozzászólás a vitához…',
};
const ESZKOZ_IGE = {
  web_search: 'Keresett a weben', echolot_query: 'Keresett az Echolotban', echolot_engine: 'Echolot-motor',
  ai_query: 'Megkérdezett egy ügynököt', ai_task: 'Feladatot adott ki', execute_recipe: 'Receptet futtatott',
  ugynok: 'Feladat-ügynököt kezelt',
  schedule_recipe: 'Ütemezett egy receptet', capture_inbox: 'Megnézte a leveleket', read_email: 'Elolvasott egy levelet',
  send_email: 'Levelet küldött', create_task: 'Feladatot vett fel', list_tasks: 'Megnézte a feladatokat',
  update_task: 'Feladatot módosított',
  create_calendar_event: 'Naptárba írt', read_memory: 'A közös memóriában olvasott', search_memory: 'A memóriában keresett',
  statdata: 'StatData-adatot kért', analyze_upload: 'Képet elemzett',
};
const SZINT_NEV = { okos: 'okos', kozep: 'közép', olcso: 'olcsó' };
const FELADAT_SZIN = '#e39bc4';
const feladatE = (id) => typeof id === 'string' && /^ugynok:\d+$/.test(id);
const feladatUgynok = (id) => S.adat?.ugynokok.find((u) => u.id === id)?.feladat_ugynok || null;
// egy ügynök jele: a fixeké a UGYNOK-ból, a feladat-ügynököké a nevéből
function jel(ki) {
  if (UGYNOK[ki]) return UGYNOK[ki];
  if (VITA_JEL[ki]) return VITA_JEL[ki];
  if (BESZELO_JEL[ki]) return BESZELO_JEL[ki];
  if (feladatE(ki)) {
    const nev = S.adat?.ugynokok.find((u) => u.id === ki)?.nev || 'Ügynök';
    return { betu: nev.slice(0, 1).toUpperCase(), szin: FELADAT_SZIN, rovid: nev };
  }
  return null;
}

const S = {
  adat: null,                       // az utolsó /api/ui/allapot
  nezet: { tipus: 'ugynok', id: 'feldwebel' },
  tetelek: [], kartyak: {}, tovabb: false, legkisebb: null,
  vita: null,
  futok: {},                        // nézetkulcs → futó kör
  ideiglenes: {},                   // nézetkulcs → a munkamenetben keletkezett, nem tárolt tételek
  utolsoId: 0,
  eltolas: 0,                       // szerveridő − kliensidő (ms)
  latott: olvas('kabin.latott', {}),
  ref: {},
  idozito: null,
  feladatAblak: null,               // a nyitott közös feladat ablaka: {id, d, test, fejCim, jel, rajzolva, dolgozik}
  zartKorok: {},                    // nézetkulcs → a munkamenetben lezárt kabin-körök: [{kor_id, ki, tol, ig}] (👍 / 👎)
  jelek: {},                        // kor_id → {jel: 1|-1|null, hiba, folyik}
  olvasatlan: {},                   // nézetkulcs → kész, még nem nyugtázott kabin-körök (12-02, kabin_jelzes.py)
  at: { adat: null, jel: '', folyik: null, idozito: null },   // 12-12: az Áttekintés utolsó adata (és a számok)
};

// ── apróságok ─────────────────────────────────────────────────
// TÉMA (2026-11-29): rendszer szerint, vagy kézzel — a gyökér `data-tema` jelzője kapcsolja a stíluslap színeit
const TEMAK = { auto: 'rendszer szerint', sotet: 'sötét', vilagos: 'világos' };
function temaAlkalmaz(t) {
  if (t === 'sotet' || t === 'vilagos') document.documentElement.dataset.tema = t;
  else delete document.documentElement.dataset.tema;
}
function olvas(kulcs, alap) { try { return JSON.parse(localStorage.getItem(kulcs)) ?? alap; } catch { return alap; } }
function ir(kulcs, ertek) { try { localStorage.setItem(kulcs, JSON.stringify(ertek)); } catch { /* privát mód */ } }
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ms = (iso) => (iso ? Date.parse(String(iso).replace(/(\.\d{3})\d+/, '$1')) : 0);
const szerverMost = () => new Date(Date.now() + S.eltolas).toISOString();
const nezetKulcs = (n = S.nezet) => (n.tipus === 'ugynok' ? `u:${n.id}` : n.tipus === 'vita' ? `v:${n.id}`
  : n.tipus === 'mittettem' ? 'mt' : n.tipus === 'bongeszo' ? 'bg'
    : n.tipus === 'eljarasok' ? `ej:${n.id || ''}` : n.tipus === 'adat' ? 'ad' : n.tipus === 'gep' ? 'gp'
      : n.tipus === 'szolgaltatasok' ? 'sz' : n.tipus === 'elokeszites' ? 'ek' : n.tipus === 'lejaratok' ? 'lj'
        : n.tipus === 'emberek' ? 'em' : n.tipus === 'ful' ? `fu:${n.id || ''}` : n.tipus === 'ugyek' ? 'uv'
          : n.tipus === 'utazas' ? 'ut' : n.tipus === 'memoria' ? 'mm' : n.tipus === 'attekintes' ? 'at' : 'p');
// BÖNGÉSZŐ + SZÉF (11-29, Opus-prompt 03), ELJÁRÁSOK (04), ADATFORRÁSOK (05): saját lapok, nem beszélgetés — a frissítés
// nem rajzolja újra őket
// GÉP (07/B): a Bridge saját homokozójának parancsnaplója; SZOLGÁLTATÁSOK (07/C): a felvett MCP-szerverek;
// ELŐKÉSZÍTÉS (08/A): a napközben előre elkészített ügyek; LEJÁRATOK (12/2): az iratokból kiolvasott lejáratok;
// EMBEREK (12/6): a személyréteg; FÜL (12/7): a felvett megbeszélések; ÜGYEK (14): az ügyvivő
// UTAZÁS (12-01): repülő, szállás, csomag ára nemzetközi forrásból, földrajzi arbitrázzsal (static/app/utazas.js)
const LAP_NEZET = ['bongeszo', 'eljarasok', 'adat', 'gep', 'szolgaltatasok', 'elokeszites', 'lejaratok', 'emberek', 'ful',
  'ugyek', 'utazas'];
LAP_NEZET.push('memoria');   // 12-02: a Memória nézet (Hermes h1, static/app/memoria.js) — külön sor: a lista másoké
LAP_NEZET.push('attekintes');   // 12-12: az Áttekintés (static/app/attekintes.js, kabin_attekintes.py)

function el(tag, attrs, ...gyerekek) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'html') e.innerHTML = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const g of gyerekek.flat(Infinity)) {
    if (g == null || g === false) continue;
    e.append(g instanceof Node ? g : document.createTextNode(String(g)));
  }
  return e;
}

function oraPerc(iso) {
  const d = new Date(ms(iso));
  return d.toLocaleTimeString('hu-HU', { hour: '2-digit', minute: '2-digit' });
}
function napCimke(iso) {
  const d = new Date(ms(iso));
  const ma = new Date(); ma.setHours(0, 0, 0, 0);
  const nap = new Date(d); nap.setHours(0, 0, 0, 0);
  const kul = Math.round((ma - nap) / 86400000);
  if (kul === 0) return 'Ma';
  if (kul === 1) return 'Tegnap';
  return d.toLocaleDateString('hu-HU', { month: 'short', day: 'numeric', weekday: kul < 7 ? 'long' : undefined });
}
function relativ(iso) {
  if (!iso) return '';
  const mp = (Date.now() + S.eltolas - ms(iso)) / 1000;
  if (mp < 60) return 'most';
  if (mp < 3600) return `${Math.floor(mp / 60)} perce`;
  if (mp < 86400 && napCimke(iso) === 'Ma') return oraPerc(iso);
  if (napCimke(iso) === 'Tegnap') return 'tegnap';
  return new Date(ms(iso)).toLocaleDateString('hu-HU', { month: 'short', day: 'numeric' });
}

// markdown-szerű megjelenítés: előbb MINDEN escape-elve, utána csak a saját jelöléseink
function md(szoveg) {
  let s = esc(szoveg);
  const tar = [];
  const tegy = (h) => `\u0000${tar.push(h) - 1}\u0000`;
  // 12-02: az ügynök ```openui blokkja élő felület (openui.js rajzolja; a lezáratlan a szöveg végéig tart)
  s = s.replace(/```openui(?:-lang)?[ \t]*\n?([\s\S]*?)(?:```|$)/g, (_, kod) => tegy(openuiHely(kod)));
  s = s.replace(/```[\w-]*\n?([\s\S]*?)```/g, (_, kod) => tegy(`<pre><code>${kod.replace(/\n$/, '')}</code></pre>`));
  s = s.replace(/`([^`\n]+)`/g, (_, k) => tegy(`<code>${k}</code>`));
  // 12-01: szállásképek — [![alt](kép)](link) és ![alt](kép); a kép a saját továbbítón át jön (CSP: img-src 'self')
  const kepTag = (alt, u) => `<img class="md-kep" loading="lazy" alt="${alt}" src="/api/ui/kep?u=${encodeURIComponent(u.replace(/&amp;/g, '&'))}">`;
  s = s.replace(/\[!\[([^\]\n]{0,300})\]\((https:\/\/[^\s)]+)\)\]\((https?:\/\/[^\s)]+)\)/g, (_, alt, k, l) => tegy(`<a class="md-kep-link" href="${l}" target="_blank" rel="noopener noreferrer">${kepTag(alt, k)}<span class="md-kep-cim">${alt}</span></a>`));
  s = s.replace(/!\[([^\]\n]{0,300})\]\((https:\/\/[^\s)]+)\)/g, (_, alt, k) => tegy(`<span class="md-kep-link">${kepTag(alt, k)}<span class="md-kep-cim">${alt}</span></span>`));
  s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => tegy(`<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`));
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, (_, e, u) => e + tegy(`<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`));
  s = s.replace(/\*\*([^*\n][^*]*?)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/^#{1,4}\s+(.+)$/gm, '<span class="cim">$1</span>');
  s = s.replace(/^&gt;\s?(.*)$/gm, '<span class="idezet">$1</span>');
  s = s.replace(/^\[([^\]\n]{3,400})\]$/gm, '<span class="jegyzet">[$1]</span>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => tar[+i]);
}

function avatar(ki, { kicsi = false, pont = null } = {}) {
  const u = jel(ki);
  const betu = u ? u.betu : ki === 'postalada' ? '✉' : (ki || '?').slice(0, 1).toUpperCase();
  const szin = u ? u.szin : '#aab3cc';
  return el('span', { class: `avatar${kicsi ? ' kicsi' : ''}`, style: `background:${szin}`, 'aria-hidden': 'true' },
    betu, pont ? el('span', { class: `pont ${pont}` }) : null);
}

let ertesitoIdo = null;
function ertesit(szoveg, hiba = false) {
  document.querySelector('.ertesito')?.remove();
  const e = el('div', { class: `ertesito${hiba ? ' hiba' : ''}`, role: 'status' }, szoveg);
  document.body.append(e);
  clearTimeout(ertesitoIdo);
  ertesitoIdo = setTimeout(() => e.remove(), 4200);
}

class Hiba401 extends Error {}

async function api(ut, { method = 'GET', body } = {}) {
  const r = await fetch(ut, {
    method, credentials: 'same-origin',
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) { belepesNezet(); throw new Hiba401('belépés kell'); }
  let j = null;
  try { j = await r.json(); } catch { /* nem JSON */ }
  if (!r.ok) {
    const e = new Error(j?.hiba || `HTTP ${r.status}`);
    e.status = r.status; e.adat = j;
    throw e;
  }
  return j;
}

// ── BELÉPÉS ───────────────────────────────────────────────────
function belepesNezet() {
  clearInterval(S.idozito);
  S.idozito = null;
  clearInterval(S.at.idozito);
  S.at.idozito = null;
  const gyoker = document.getElementById('gyoker');
  const sav = el('p', { class: 'uzenet-sav', 'aria-live': 'polite' });
  const kodInput = el('input', { inputmode: 'numeric', autocomplete: 'one-time-code', maxlength: '6', placeholder: '······', 'aria-label': 'Belépőkód' });
  const kodGomb = el('button', { class: 'gomb gomb-fo', type: 'submit', style: 'width:auto' }, 'Belépés');
  const kodResz = el('form', { class: 'kod-resz', hidden: true }, el('p', { class: 'halk', style: 'margin:16px 0 0' },
    'Kattints a linkre a Telegramban — vagy írd be ide a kódot (a kezdőképernyőre tett alkalmazásban ez kell):'),
  el('div', { class: 'kod-sor' }, kodInput, kodGomb));
  let keres = null;
  let figyelo = null;
  const linkGomb = el('button', { class: 'gomb gomb-fo', type: 'button' }, 'Belépőlink a Telegramodra');
  linkGomb.addEventListener('click', async () => {
    linkGomb.disabled = true;
    sav.className = 'uzenet-sav'; sav.textContent = 'Küldöm…';
    try {
      const r = await fetch('/app/belepolink', { method: 'POST', credentials: 'same-origin' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.hiba || `HTTP ${r.status}`);
      keres = j.keres;
      sav.className = 'uzenet-sav ok';
      sav.textContent = 'Elküldtem a Telegramodra. 10 percig érvényes.';
      kodResz.hidden = false;
      kodInput.focus();
      // ha a linket ugyanebben a böngészőben nyitja meg (másik lapon), ez a lap magától belép
      clearInterval(figyelo);
      figyelo = setInterval(async () => {
        const v = await fetch('/api/ui/allapot', { credentials: 'same-origin' }).catch(() => null);
        if (v && v.ok) { clearInterval(figyelo); indit(); }
      }, 3000);
      setTimeout(() => clearInterval(figyelo), 10 * 60 * 1000);
    } catch (e) {
      sav.className = 'uzenet-sav hiba'; sav.textContent = e.message;
    } finally {
      setTimeout(() => { linkGomb.disabled = false; }, 4000);
    }
  });
  kodResz.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    kodGomb.disabled = true;
    try {
      const r = await fetch('/app/belepes/kod', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ keres, kod: kodInput.value }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.hiba || `HTTP ${r.status}`);
      clearInterval(figyelo);
      indit();
    } catch (e) {
      sav.className = 'uzenet-sav hiba'; sav.textContent = e.message;
    } finally { kodGomb.disabled = false; }
  });
  gyoker.className = 'belepes';
  gyoker.replaceChildren(el('main', { class: 'belepes-doboz' },
    el('div', { class: 'marka' }, el('img', { src: '/app/ikon.svg', alt: '', width: '40', height: '40' }),
      el('div', {}, el('b', {}, 'Claus Bridge'), el('small', {}, 'kabin'))),
    el('h1', {}, 'Belépés'),
    el('p', {}, 'Jelszó nincs: a Bridge a Telegramodra küld egy egyszer használatos linket és egy kódot.'),
    linkGomb, kodResz, sav,
    el('p', { class: 'halk', style: 'margin-top:18px' }, el('a', { href: '/dashboard' }, 'Régi műszerfal'))));
}

// ── A KABIN VÁZA ──────────────────────────────────────────────
function kabinEpit() {
  const gyoker = document.getElementById('gyoker');
  gyoker.className = '';
  const R = S.ref;
  R.ugynokok = el('div');
  R.beszelgetesek = el('div');
  R.bal = el('aside', { class: 'bal', 'aria-label': 'Ügynökök és beszélgetések' },
    el('div', { class: 'bal-fej' },
      el('div', { class: 'marka' }, el('img', { src: '/app/ikon.svg', alt: '', width: '30', height: '30' }),
        el('div', {}, el('b', {}, 'Claus Bridge'), el('small', {}, 'kabin'))),
      el('button', { class: 'ikon-gomb csak-mobil', 'aria-label': 'Bezár', onclick: fiokZar }, '✕')),
    el('div', { class: 'bal-gorgo' },
      el('div', { class: 'szakasz-cim' }, 'Ügynökök'), R.ugynokok,
      el('div', { class: 'szakasz-cim' }, el('span', {}, 'Beszélgetések'),
        el('button', { class: 'gomb gomb-kicsi', title: 'Új Pyramid-vita: Kimi, DeepSeek és Ergo megvitatja, te parancsot adsz', onclick: () => ujVitaUrlap() }, '+ Új vita')),
      R.beszelgetesek),
    el('div', { class: 'bal-lab' },
      el('a', { class: 'gomb gomb-kicsi', href: '/dashboard' }, 'Régi műszerfal'),
      el('button', { class: 'gomb gomb-kicsi', onclick: kilep }, 'Kilépés'),
      temaGomb()));

  R.fejId = el('div', { class: 'fejlec-id' });
  R.padSzamlalo = el('span', { class: 'szamlalo sarga', hidden: true });
  // 12-12: az ÁTTEKINTÉS a fejlécben, felirattal (rád vár: bíbor szám, ami fut: kék szám) — és a munkapad gombja is
  // felirattal: telefonon eddig egy jel nélküli ikon volt a jobb sarokban, és összekeveredett a bal ☰-mal
  R.atRad = el('span', { class: 'szamlalo sarga', hidden: true });
  R.atFut = el('span', { class: 'szamlalo fut', hidden: true });
  R.atGomb = el('button', { class: 'fej-pill at-pill', type: 'button', title: 'Mi vár rád, mi fut most, mi van ütemezve',
    onclick: () => nezetValt({ tipus: 'attekintes' }) }, el('span', { class: 'fej-pill-jel', 'aria-hidden': 'true' }, '◎'),
  el('span', { class: 'fej-pill-szoveg' }, 'Áttekintés'), R.atRad, R.atFut);
  R.fejlec = el('header', { class: 'fejlec' },
    el('button', { class: 'ikon-gomb csak-mobil', 'aria-label': 'Ügynökök', onclick: () => fiokNyit('bal') }, '☰'),
    R.fejId, R.atGomb,
    el('button', { class: 'fej-pill csak-szuk', type: 'button', title: 'Munkapad: jóváhagyások, feladatok, költés', onclick: () => fiokNyit('jobb') },
      el('span', { class: 'fej-pill-jel', html: '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="M4 5h16v2H4zm0 6h10v2H4zm0 6h16v2H4z"/></svg>' }),
      el('span', { class: 'fej-pill-szoveg' }, 'Munkapad'), R.padSzamlalo));
  R.atirat = el('div', { class: 'atirat', role: 'log', 'aria-live': 'polite' });
  R.szerkeszto = el('div');
  R.kozep = el('main', { class: 'kozep' }, R.fejlec, R.atirat, R.szerkeszto);

  R.munkapad = el('div', { class: 'jobb-gorgo' });
  R.jobb = el('aside', { class: 'jobb', 'aria-label': 'Munkapad' },
    el('div', { class: 'jobb-fej' }, el('b', {}, 'Munkapad'),
      el('button', { class: 'ikon-gomb csak-szuk', 'aria-label': 'Bezár', onclick: fiokZar }, '✕')),
    R.munkapad);
  R.kabin = el('div', { class: 'kabin' }, R.bal, R.kozep, R.jobb, el('div', { class: 'fatyol', onclick: fiokZar }));
  gyoker.replaceChildren(R.kabin);
  szerkesztoEpit();
}

function temaGomb() {
  const cim = () => `Téma: ${TEMAK[olvas('kabin.tema', 'auto')] || TEMAK.auto} — kattintásra vált`;
  const g = el('button', { class: 'ikon-gomb tema-gomb', title: cim(), 'aria-label': cim() }, '◐');
  g.addEventListener('click', () => {
    const sor = Object.keys(TEMAK);
    const uj = sor[(sor.indexOf(olvas('kabin.tema', 'auto')) + 1) % sor.length];
    ir('kabin.tema', uj);
    temaAlkalmaz(uj);
    g.title = cim(); g.setAttribute('aria-label', cim());
    ertesit(`Téma: ${TEMAK[uj]}`);
  });
  return g;
}

function fiokNyit(melyik) { S.ref.kabin.classList.add(`${melyik}-nyitva`); }
function fiokZar() { S.ref.kabin.classList.remove('bal-nyitva', 'jobb-nyitva'); }

async function kilep() {
  await fetch('/app/kilepes', { method: 'POST', credentials: 'same-origin' }).catch(() => null);
  belepesNezet();
}

// ── BAL SÁV ───────────────────────────────────────────────────
async function gyorsKapcs(f, m, gomb) {
  if (m === 'megszuntet' && !confirm(`Végleg megszünteted: „${f.nev}”? (A futásai naplója megmarad.)`)) return;
  gomb.disabled = true;
  try {
    const j = await api('/api/ui/ugynok/muvelet', { method: 'POST', body: { id: f.id, muvelet: m } });
    ertesit(j.uzenet || 'Rendben.');
    await frissit({ tortenet: S.nezet.id === f.id && m !== 'megszuntet' });
    if (m === 'megszuntet' && S.nezet.id === f.id) nezetValt({ tipus: 'ugynok', id: 'feldwebel' });
  } catch (e) {
    if (e instanceof Hiba401) return;
    ertesit(e.message, true);
    gomb.disabled = false;
  }
}

function balRajzol() {
  const a = S.adat;
  if (!a) return;
  const sorok = a.ugynokok.map((u) => {
    const pont = u.fut || S.futok[`u:${u.id}`] ? 'dolgozik' : u.elerheto ? 'el' : 'ki';
    const aktiv = S.nezet.tipus === 'ugynok' && S.nezet.id === u.id;
    const uj = u.utolso && u.utolso.ki !== 'kommandant' && u.utolso.id > (S.latott[u.id] || 0) && !aktiv;
    const elo = u.utolso ? `${u.utolso.ki === 'kommandant' ? 'Te: ' : ''}${u.utolso.szoveg}` : u.szerep;
    const f = u.feladat_ugynok;
    const sor = el('button', {
      class: `ugynok${aktiv ? ' aktiv' : ''}${f ? ' van-kapcs' : ''}`, title: u.modell ? `kért modell: ${u.modell}` : u.szerep,
      onclick: () => nezetValt({ tipus: 'ugynok', id: u.id }),
    }, avatar(u.id, { pont }),
    el('span', { class: 'ugynok-test' }, el('span', { class: 'ugynok-nev' }, u.nev), el('span', { class: 'ugynok-elo' }, elo)),
    el('span', { class: 'ugynok-ido' }, relativ(u.utoljara)),
    uj ? el('span', { class: 'olvasatlan', 'aria-label': 'új üzenet' }) : null);
    if (!f) return sor;
    // GYORS KIKAPCSOLÁS (11-23, a Kommandant: „a már nem kellő ügynököt ki is kéne a kabinban kapcsolni tudni”):
    // aktív (vagy dolgozik) → ⏻ leállít; leállított / kész → ✕ végleg megszüntet (megerősítéssel)
    const be = f.allapot === 'aktiv' || f.fut;
    const kapcs = el('button', {
      class: `ugynok-kapcs${be ? '' : ' vesz'}`, type: 'button',
      title: be ? `Leállít: „${f.nev}” (az ütemezés szünetel; ha dolgozik, megáll)` : `Megszüntet: „${f.nev}” (${f.allapot_szoveg}; végleg)`,
      'aria-label': be ? `${f.nev} leállítása` : `${f.nev} megszüntetése`,
      onclick: (ev) => { ev.stopPropagation(); gyorsKapcs(f, be ? 'leallit' : 'megszuntet', kapcs); },
    }, be ? '⏻' : '✕');
    return el('div', { class: 'ugynok-sor' }, sor, kapcs);
  });
  const fix = sorok.filter((_, i) => !a.ugynokok[i].feladat_ugynok);
  const feladat = sorok.filter((_, i) => a.ugynokok[i].feladat_ugynok);
  S.ref.ugynokok.replaceChildren(...fix,
    el('div', { class: 'szakasz-cim' }, el('span', {}, 'Feladat-ügynökök'),
      el('button', { class: 'gomb gomb-kicsi', title: 'Új feladat-ügynök indítása', onclick: () => ujUgynokUrlap() }, '+ Új ügynök')),
    ...(feladat.length ? feladat : [el('div', { class: 'ures', style: 'padding:4px 10px' },
      'Nincs még. Mondd Clausnak: „indíts egy ügynököt, ami…”, vagy nyomd meg a gombot.')]));
  const p = a.postalada;
  const pUj = p && p.id > (S.latott.postalada || 0);
  // BIZALMI KAPU (11-29): „Mit tettem” — a kifelé ható lépések naplója; a bizonytalan (megszakadt) lépés bíbor jelvény
  const bz = a.bizalom || {};
  const mtSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'mittettem' ? ' aktiv' : ''}`,
    title: `A bizalmi kapu naplója — ${bz.mod_nev || ''}`, onclick: () => nezetValt({ tipus: 'mittettem' }),
  }, el('span', { class: 'jel' }, '✓'), el('span', {}, 'Mit tettem'),
  bz.bizonytalan ? el('span', { class: 'szamlalo sarga', title: 'bizonytalan lépés: ellenőrizd' }, bz.bizonytalan)
    : el('span', { class: 'halk' }, bz.mod === 'el' ? 'éles' : bz.mod === 'ki' ? 'ki' : 'árnyék'));
  // BÖNGÉSZŐ (11-29, Opus-prompt 03): az élő átvétel és alatta a széf (a mentett belépések); a rád váró böngésző bíbor számlálóval
  const bgVar = a.bongeszo?.var || 0;
  const bgSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'bongeszo' ? ' aktiv' : ''}`,
    title: 'A Bridge böngészője és a mentett belépéseid: átveheted, ha rád vár; a jelszót a modell soha nem látja',
    onclick: () => nezetValt({ tipus: 'bongeszo' }),
  }, el('span', { class: 'jel' }, '▣'), el('span', {}, 'Böngésző'),
  bgVar ? el('span', { class: 'szamlalo sarga', title: 'rád vár: vedd át' }, bgVar) : null);
  // ELJÁRÁSOK (11-29, Opus-prompt 04): a jóváhagyásra váró felfedezett eljárás és az elavult bíbor számlálóval
  const ej = a.eljarasok || {};
  const ejVar = (ej.var || 0) + (ej.elavult || 0);
  const ejSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'eljarasok' ? ' aktiv' : ''}`,
    title: 'Útmutatók és a Bridge megtanult eljárásai: megnézed, átírod, jóváhagyod', onclick: () => nezetValt({ tipus: 'eljarasok' }),
  }, el('span', { class: 'jel' }, '§'), el('span', {}, 'Eljárások'),
  ejVar ? el('span', { class: 'szamlalo sarga', title: `${ej.var || 0} jóváhagyásra vár · ${ej.elavult || 0} elavult` }, ejVar)
    : ej.tanult ? el('span', { class: 'halk' }, String(ej.tanult)) : null);
  // ADATFORRÁSOK (11-29, Opus-prompt 05): a saját külső szolgáltatások a Bridge keresőjében; a hibás forrás bíbor számlálóval
  const ad = a.adat || {};
  const adSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'adat' ? ' aktiv' : ''}`,
    title: 'Drive, Notion, Obsidian, Outlook, hírfolyam: amit Claus a saját adataidban keres — csatlakoztatás, szinkron, leválasztás',
    onclick: () => nezetValt({ tipus: 'adat' }),
  }, el('span', { class: 'jel' }, '⇄'), el('span', {}, 'Adatforrások'),
  ad.hibas ? el('span', { class: 'szamlalo sarga', title: `${ad.hibas} forrás szinkronja hibás: nézd meg` }, ad.hibas)
    : ad.elo ? el('span', { class: 'halk' }, String(ad.elo)) : null);
  // SZOLGÁLTATÁSOK (11-29, Opus-prompt 07/C): a felvett MCP-szerverek — felvétel, olvasónak jelölés, leválasztás;
  // a hibás utolsó hívású szolgáltatás bíbor számlálóval
  const szg = a.szolgaltatasok || {};
  const szolgSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'szolgaltatasok' ? ' aktiv' : ''}`,
    title: 'Beköthető szolgáltatások (MCP-szerverek): itt veszed fel, itt írod be a tokent — a modell soha nem látja',
    onclick: () => nezetValt({ tipus: 'szolgaltatasok' }),
  }, el('span', { class: 'jel' }, '⊕'), el('span', {}, 'Szolgáltatások'),
  szg.hibas ? el('span', { class: 'szamlalo sarga', title: `${szg.hibas} szolgáltatás legutóbbi hívása hibás: nézd meg` }, szg.hibas)
    : szg.db ? el('span', { class: 'halk' }, String(szg.db)) : null);
  // GÉP (11-29, Opus-prompt 07/B): a Bridge saját homokozója — mit futtatott, mi lett a kimenete, feladatonként
  const gp = a.gep || {};
  const gpSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'gep' ? ' aktiv' : ''}`,
    title: 'A Bridge saját gépe: Python a zárkában, hálózat nélkül — parancs, kilépési kód, kimenet, fájlok feladatonként',
    onclick: () => nezetValt({ tipus: 'gep' }),
  }, el('span', { class: 'jel' }, '▸'), el('span', {}, 'Gép — parancsnapló'),
  gp.ma ? el('span', { class: 'halk', title: `ma ${gp.ma} futás${gp.hibas ? `, ${gp.hibas} hibával` : ''}` }, String(gp.ma)) : null);
  // ELŐKÉSZÍTÉS (11-29, Opus-prompt 08/A): amit napközben előre megcsináltam; a még meg nem nyitott ügy bíbor számlálóval
  const ek = a.elokeszites || {};
  const ekSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'elokeszites' ? ' aktiv' : ''}`,
    title: 'Amit napközben előre megcsináltam a leveleidből, a naptáradból és a feladataidból — kifelé semmit nem tettem',
    onclick: () => nezetValt({ tipus: 'elokeszites' }),
  }, el('span', { class: 'jel' }, '✎'), el('span', {}, 'Előkészítés'),
  ek.var ? el('span', { class: 'szamlalo sarga', title: `${ek.var} előkészített ügy vár rád` }, ek.var)
    : ek.nyitott ? el('span', { class: 'halk' }, String(ek.nyitott)) : null);
  // LEJÁRATOK (11-30, Opus-prompt 12/2): az iratokból kiolvasott lejáratok; a döntésre váró (kérdés, függő javaslat) bíbor
  const lj = a.lejaratok || {};
  const ljSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'lejaratok' ? ' aktiv' : ''}`,
    title: 'Az irataidból kiolvasott lejáratok: biztosítás, garancia, műszaki vizsga, okmány, szerződés — naptárba csak az igened ír',
    onclick: () => nezetValt({ tipus: 'lejaratok' }),
  }, el('span', { class: 'jel' }, '⏳'), el('span', {}, 'Lejáratok'),
  lj.var ? el('span', { class: 'szamlalo sarga', title: `${lj.var} lejárat vár a döntésedre` }, lj.var)
    : lj.db ? el('span', { class: 'halk' }, String(lj.db)) : null);
  // EMBEREK (11-30, Opus-prompt 12/6): a személyréteg; a döntésre váró (egyezési kérdés, nem biztos ígéret) bíbor
  const em = a.emberek || {};
  const emSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'emberek' ? ' aktiv' : ''}`,
    title: 'Az embereid: utolsó kapcsolat, ígéretek mindkét irányban, ki vár tőled választ, előzmény a találkozó előtt',
    onclick: () => nezetValt({ tipus: 'emberek' }),
  }, el('span', { class: 'jel' }, '👥'), el('span', {}, 'Emberek'),
  em.var ? el('span', { class: 'szamlalo sarga', title: `${em.var} dolog vár a döntésedre` }, em.var)
    : em.db ? el('span', { class: 'halk' }, String(em.db)) : null);
  // FÜL (11-30, Opus-prompt 12/7): a felvett megbeszélések; ami a jóváhagyásodra vár, bíbor; felvétel közben ●
  const fu = a.ful || {};
  const fuSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'ful' ? ' aktiv' : ''}`,
    title: 'Megbeszélés vagy hívás felvétele (csak a gombodra) → átirat → teendő-javaslat → tudásbázis',
    onclick: () => nezetValt({ tipus: 'ful' }),
  }, el('span', { class: 'jel' }, '🎧'), el('span', {}, 'Fül'),
  FUL.rec ? el('span', { class: 'szamlalo ful-szamlalo', title: 'a felvétel most megy' }, '●')
    : fu.var ? el('span', { class: 'szamlalo sarga', title: `${fu.var} felvétel vár a döntésedre` }, fu.var)
      : fu.dolgozik ? el('span', { class: 'halk', title: 'átírás folyik' }, '…')
        : fu.db ? el('span', { class: 'halk' }, String(fu.db)) : null);
  // ÜGYEK (11-30, Opus-prompt 14): az ügyvivő; a megnyitásra váró tervezet és a rád váró ügy bíbor
  const uv = a.ugyek || {};
  const uvSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'ugyek' ? ' aktiv' : ''}`,
    title: 'Az ügyeid: hetekig viszem őket a létra szerint — kérdés nélkül csak azt, amit az ügyre előre megengedtél',
    onclick: () => nezetValt({ tipus: 'ugyek' }),
  }, el('span', { class: 'jel' }, '📂'), el('span', {}, 'Ügyek'),
  uv.var ? el('span', { class: 'szamlalo sarga', title: `${uv.var} ügy vár a döntésedre` }, uv.var)
    : uv.db ? el('span', { class: 'halk' }, String(uv.db)) : null);
  // UTAZÁS (12-01): az ár-összevető — repülő, szállás, csomag, földrajzi arbitrázs
  const utSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'utazas' ? ' aktiv' : ''}`,
    title: 'Repülőjegy, szállás és csomag ára nemzetközi forrásból, forintban — földrajzi arbitrázzsal',
    onclick: () => nezetValt({ tipus: 'utazas' }),
  }, el('span', { class: 'jel' }, '✈'), el('span', {}, 'Utazás'));
  // MEMÓRIA (12-02, Hermes h1): a tartós memória — Rólad (USER) és az ügynökök jegyzetei (MEMORY); static/app/memoria.js
  const mmSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'memoria' ? ' aktiv' : ''}`,
    title: 'Amit a rendszer rólad és a munkádról tartósan megjegyzett: megnézed, átírod, nullázod, letöltöd',
    onclick: () => nezetValt({ tipus: 'memoria' }),
  }, el('span', { class: 'jel' }, '◉'), el('span', {}, 'Memória'));
  // ÁTTEKINTÉS (12-12): mi vár rád, mi fut, mi van ütemezve — egy helyen; a rád váró bíbor számmal
  const atSz = attekintesSzamok(S.at.adat);
  const atSor = el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'attekintes' ? ' aktiv' : ''}`,
    title: 'Egy helyen: mi vár a döntésedre, mi fut most, mi van ütemezve — gombokkal', onclick: () => nezetValt({ tipus: 'attekintes' }),
  }, el('span', { class: 'jel' }, '◎'), el('span', {}, 'Áttekintés'),
  atSz.rad_var ? el('span', { class: 'szamlalo sarga', title: `${atSz.rad_var} tétel vár a döntésedre` }, atSz.rad_var)
    : atSz.fut ? el('span', { class: 'halk', title: `${atSz.fut} fut most` }, String(atSz.fut)) : null);
  const elemek = [atSor, ekSor, uvSor, ljSor, emSor, fuSor, utSor, mtSor, bgSor, ejSor, mmSor, adSor, szolgSor, gpSor, el('button', {
    class: `beszelgetes-elem${S.nezet.tipus === 'postalada' ? ' aktiv' : ''}`,
    onclick: () => nezetValt({ tipus: 'postalada' }),
  }, el('span', { class: 'jel' }, '✉'), el('span', {}, 'Postaláda — a Claude-októl'), pUj ? el('span', { class: 'szamlalo' }, 'új') : null)];
  for (const v of a.vitak || []) {
    elemek.push(el('button', {
      class: `beszelgetes-elem${S.nezet.tipus === 'vita' && S.nezet.id === v.id ? ' aktiv' : ''}`,
      title: `${v.cim} — ${v.ki}`, onclick: () => nezetValt({ tipus: 'vita', id: v.id }),
    }, el('span', { class: 'jel' }, '#'), el('span', {}, v.cim), el('span', { class: 'halk' }, relativ(v.ido))));
  }
  if (!(a.vitak || []).length) elemek.push(el('div', { class: 'ures', style: 'padding:4px 10px' }, 'Nincs nyitott vita.'));
  S.ref.beszelgetesek.replaceChildren(...elemek);
}

// ── PYRAMID-VITA (2026-11-23) ─────────────────────────────────
// A Kommandant: „AKAROK vitázni, megbeszélni, ÁLLÁSPONTOKAT látni.” — „Van egy pont a vitában, amikor jóváhagyok, és
// utasítok.” A vita nézetének teteje: állapotsor („2/3. kör · következik: DeepSeek” / „várlak” / „döntésre vár” /
// „végrehajtás 2/4”), Tovább / Leállítom / „Várj rám a körök között”, az ÁLLÁSPONT-TÉRKÉP (résztvevőnként a jelenlegi
// álláspont, mi változott, a fő érv; a Kommandant sora; egyetértés, valódi vita, kérdések hozzá). A beviteli mezőn két
// gomb: Hozzászólok (a következő szóló neki válaszol) és Parancs (jóváhagy és utasít — a szavaiból feladatlista, azonnal
// fut). A PARANCS-blokk a szálban tételenként mutatja az állapotot (fut / kész + link / hibás + ok).
const VITA_JEL = {
  moderator: { betu: 'M', szin: '#aab3cc', rovid: 'Moderátor' },
  pyramid: { betu: '▲', szin: '#c9cfe0', rovid: 'Pyramid' },
};
const VALTOZAS_FAJTA = { tart: 'semleges', 'erősít': 'kesz', enged: 'var', 'vált': 'hiba', 'új': 'fut' };
const TETEL_ALLAPOT = {
  fut: ['fut', 'fut'], kesz: ['kész', 'kesz'], hibas: ['hibás', 'hiba'], jovahagyasra_var: ['jóváhagyásra vár', 'var'],
  kezi: ['kézi', 'semleges'], var: ['vár', 'semleges'], elutasitva: ['elutasítva', 'hiba'],
};
const VEGREHAJTO_NEV = { kutatas: 'kutatás', ismetlodo: 'ismétlődő', kodolas: 'kódolás · Faber', kifele: 'kifelé · tervezet' };
const vitaFajta = (a) => ({ fut: 'fut', var_ra: 'var', parancsra_var: 'var', vegrehajtas: 'fut', kesz: 'kesz', leallitva: 'hiba' }[a] || 'semleges');

async function vitaMuvelet(muvelet, ertek) {
  const id = S.vita?.id;
  if (!id) return;
  try {
    await api(`/api/ui/vita/${id}/muvelet`, { method: 'POST', body: { muvelet, ertek } });
    ertesit({ tovabb: 'Megy tovább.', leallit: 'Leállítva — a Tovább onnan folytatja.', pyramid: 'Pyramid-vita indul: álláspontok, aztán az R1.',
      varj_ram: ertek ? 'Minden kör után megáll, és rád vár.' : 'A körök megállás nélkül mennek.' }[muvelet] || 'Rendben.');
    await tortenetBetolt({ csendes: true });
  } catch (e) { if (!(e instanceof Hiba401)) ertesit(e.message, true); }
}

async function vitaKuld(szoveg, parancs) {
  const n = S.nezet;
  if (n.tipus !== 'vita' || !szoveg) return;
  try {
    await api(`/api/ui/vita/${n.id}`, { method: 'POST', body: { szoveg, parancs } });
    ertesit(parancs ? 'Parancs kiadva: a feladatlista a szálban, a végrehajtás indul.' : 'Hozzászóltál — a következő szóló neked válaszol.');
    await tortenetBetolt();
  } catch (e) { if (!(e instanceof Hiba401)) ertesit(e.message, true); }
}

function terkepNode(t) {
  const resztvevo = (ki) => (S.vita?.pyramid?.resztvevok || []).find((x) => x.id === ki);
  const sorok = Object.entries(t.sorok || {}).map(([ki, s]) => {
    const r = resztvevo(ki);
    return el('div', { class: `terkep-sor${ki === 'kommandant' ? ' en' : ''}` },
      el('div', { class: 'terkep-ki' }, avatar(ki, { kicsi: true }), el('b', {}, ki === 'kommandant' ? 'Te' : jel(ki)?.rovid || ki),
        r?.allaspont ? el('span', { class: 'chip', title: 'a kiosztott álláspont' }, r.allaspont) : null,
        r?.ordogugyved ? el('span', { class: 'chip faber', title: 'ördögügyvéd: a kialakuló egyetértést támadja' }, 'ördögügyvéd') : null,
        allapotChip(s.valtozas || 'tart', VALTOZAS_FAJTA[s.valtozas] || 'semleges')),
      el('div', { class: 'terkep-allas' }, s.allaspont || '–'),
      s.fo_erv ? el('div', { class: 'terkep-erv' }, `Fő érv: ${s.fo_erv}`) : null,
      s.szavazat ? el('div', { class: 'terkep-erv' }, `Szavazat: ${s.szavazat}`) : null);
  });
  return el('div', { class: 'terkep' }, ...sorok,
    (t.egyetertes || []).length ? el('div', { class: 'terkep-osszeg' }, el('b', {}, 'Egyetértés: '), t.egyetertes.join(' · ')) : null,
    (t.vita || []).length ? el('div', { class: 'terkep-osszeg vita' }, el('b', {}, 'Valódi vita: '), t.vita.join(' · ')) : null,
    ...(t.kerdesek || []).map((k) => el('div', { class: 'terkep-kerdes' }, el('b', {}, `Kérdés a Kommandanthoz (${jel(k.ki)?.rovid || k.ki}): `), k.kerdes)));
}

function vitaPanel() {
  const v = S.vita;
  if (!v) return null;
  const p = v.pyramid;
  if (!p) {
    if (!v.pyramid_elerheto) return null;
    return el('div', { class: 'vita-panel' }, el('div', { class: 'vita-sor' },
      el('span', { class: 'halk' }, 'Régi, egykörös vita. Ha hozzászólsz, Pyramid-vita lesz belőle.'),
      el('button', { class: 'gomb gomb-fo gomb-kicsi', title: 'Kimi, DeepSeek és Ergo több körben, ütköző álláspontokkal vitatja meg; a végrehajtás csak a parancsodra indul', onclick: () => vitaMuvelet('pyramid') }, 'Pyramid-vitává alakítom')));
  }
  const gombok = el('div', { class: 'vita-gombok' });
  if (p.allapot === 'fut') gombok.append(el('button', { class: 'gomb gomb-kicsi gomb-vesz', title: 'Költségvédelem: a motor megáll (a futó hozzászólás is); a Tovább onnan folytatja', onclick: () => vitaMuvelet('leallit') }, 'Leállítom'));
  if (['var_ra', 'leallitva'].includes(p.allapot)) gombok.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => vitaMuvelet('tovabb') }, 'Tovább'));
  if (['parancsra_var', 'kesz'].includes(p.allapot)) gombok.append(el('button', { class: 'gomb gomb-kicsi', title: 'Még egy kör ugyanebben a szálban', onclick: () => vitaMuvelet('tovabb') }, 'Még egy kör'));
  const varj = el('input', { type: 'checkbox', checked: p.varj_ram });
  varj.addEventListener('change', () => vitaMuvelet('varj_ram', varj.checked));
  gombok.append(el('label', { class: 'pipa', title: 'BE: minden kör után megáll, és csak a hozzászólásodra vagy a Tovább-ra megy tovább' }, varj, ' Várj rám a körök között'));
  const terkep = p.terkep || [];
  const utolso = terkep[terkep.length - 1];
  // nyitva, amíg a vita folyik (telefonon csukva); a végrehajtás alatt csukva — ott a PARANCS-kártya a lényeg
  const alapNyitva = !['vegrehajtas', 'kesz'].includes(p.allapot) && !matchMedia('(max-width: 720px)').matches;
  const dt = el('details', { class: 'terkep-doboz', open: S.vitaTerkepNyitva ?? alapNyitva },
    el('summary', {}, utolso ? `Álláspont-térkép — ${utolso.cimke || `R${utolso.kor}`} után` : 'Álláspontok'),
    (p.allaspontok || []).length
      ? el('div', { class: 'allaspontok' }, p.allaspontok.map((a) => el('div', {}, el('b', {}, `${a.betu}: ${a.cim}`), ` — ${a.allitas} `,
        el('span', { class: 'halk' }, `(${p.resztvevok.filter((r) => r.allaspont === a.betu).map((r) => r.nev + (r.ordogugyved ? ', ördögügyvéd' : '')).join('; ') || '–'})`))))
      : el('div', { class: 'halk' }, 'A moderátor most osztja ki az ütköző álláspontokat…'),
    utolso ? terkepNode(utolso) : el('div', { class: 'halk' }, 'Az első kör után itt látod: ki mit képvisel, mi változott, hol a valódi vita.'),
    terkep.length > 1 ? el('details', { class: 'korabbi' }, el('summary', {}, 'Korábbi körök'),
      ...terkep.slice(0, -1).reverse().map((t) => el('div', {}, el('div', { class: 'szakasz-cim' }, `${t.cimke || `R${t.kor}`} után`), terkepNode(t)))) : null);
  dt.addEventListener('toggle', () => { S.vitaTerkepNyitva = dt.open; });
  const dontes = p.allapot === 'parancsra_var' ? el('div', { class: 'vita-sor vita-dontes' },
    el('span', { class: 'halk' }, p.javaslat?.feladatok?.length ? 'Döntésre vár: írd le a parancsodat lent (Parancs gomb) — vagy:' : 'Döntésre vár: írd le a parancsodat lent, és nyomd meg a Parancs gombot.'),
    p.javaslat?.feladatok?.length ? el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => vitaKuld('Mehet a javaslat szerint, minden pontja.', true) }, 'Parancs: mehet a javaslat') : null) : null;
  return el('div', { class: 'vita-panel' },
    el('div', { class: 'vita-sor' }, allapotChip(p.allapot_nev, vitaFajta(p.allapot)), el('span', { class: 'vita-allapot' }, p.allapot_szoveg),
      p.kommandant_fuggo ? el('span', { class: 'chip faber' }, 'a hozzászólásodra válaszolnak') : null),
    gombok, dontes, dt);
}

function tetelLink(f) {
  if (f.link) return el('a', { href: f.link, target: '_blank', rel: 'noopener', class: 'melleklet-link' }, 'eredmény ↗');
  if (f.nezet?.id) return el('button', { class: 'gomb gomb-kicsi', onclick: () => nezetValt(f.nezet) }, 'Az ügynök ablaka →');
  if (f.allapot === 'jovahagyasra_var') return el('button', { class: 'gomb gomb-kicsi', onclick: () => fiokNyit('jobb') }, 'A munkapadra →');
  return null;
}

// egy vita-bejegyzés különleges alakja: PARANCS-kártya élő tételállapottal, összecsukott térkép-bejegyzés
function vitaTetel(t) {
  const p = S.vita?.pyramid;
  if (!p) return null;
  if (t.meta.tipus === 'parancs') {
    const pr = (p.parancsok || []).find((x) => x.n === t.meta.n);
    if (!pr || !(pr.feladatok || []).length) return null;
    const kesz = pr.feladatok.filter((f) => f.allapot !== 'fut').length;
    return el('div', { class: 'sor o' }, el('div', { class: 'kartya parancs-kartya' },
      el('div', { class: 'kartya-fej' }, el('b', {}, `⚡ PARANCS #${pr.n}`),
        allapotChip(pr.allapot === 'kesz' ? 'lefutott' : `fut ${kesz}/${pr.feladatok.length}`, pr.allapot === 'kesz' ? 'kesz' : 'fut')),
      el('p', { class: 'halk' }, `„${pr.szoveg}”${pr.forras === 'javaslat' ? ' — a javaslat szerint' : ''}`),
      el('ol', { class: 'parancs-tetelek' }, pr.feladatok.map((f) => el('li', {},
        el('div', { class: 'tetel-fej' }, el('span', { class: 'chip' }, `${VEGREHAJTO_NEV[f.vegrehajto] || f.vegrehajto}${f.ki ? ` · ${jel(f.ki)?.rovid || f.ki}` : ''}`),
          allapotChip(...(TETEL_ALLAPOT[f.allapot] || [f.allapot, 'semleges']))),
        el('div', {}, f.mit),
        f.hatarido || f.merce ? el('div', { class: 'halk' }, [f.hatarido && `határidő: ${f.hatarido}`, f.merce && `mérce: ${f.merce}`].filter(Boolean).join(' · ')) : null,
        f.eredmeny ? el('div', { class: 'tetel-eredmeny' }, f.eredmeny) : null,
        tetelLink(f)))),
      el('div', { class: 'meta' }, el('span', {}, oraPerc(t.ido)))));
  }
  if (t.meta.tipus === 'terkep') {
    const tk = (p.terkep || []).find((x) => x.kor === t.meta.kor);
    return el('div', { class: 'sor o' }, el('details', { class: 'kartya terkep-bej' },
      el('summary', {}, `🗺 Álláspont-térkép — ${tk?.cimke || `R${t.meta.kor}`} után`),
      tk ? terkepNode(tk) : el('div', { class: 'buborek', html: md(t.szoveg) })));
  }
  return null;
}

function vitaSzerkesztoEpit() {
  const ta = el('textarea', { rows: '1', placeholder: 'Hozzászólás vagy parancs…', 'aria-label': 'Hozzászólás vagy parancs' });
  const dikt = diktalas(ta, { kuldd: () => kuld(false) });
  const hozza = el('button', { class: 'gomb gomb-kicsi', type: 'submit', disabled: true, title: 'Vitába szólsz: a következő szóló neked válaszol elsőként (vitatkozhat is veled)' }, 'Hozzászólok');
  const parancsGomb = el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'button', disabled: true, title: 'Jóváhagysz és utasítasz: a szavaidból feladatlista lesz, és AZONNAL fut (a kifelé menő tétel tervezet marad, a munkapadon hagyod jóvá)' }, 'Parancs');
  const meret = () => { ta.style.height = 'auto'; ta.style.height = `${Math.min(ta.scrollHeight, innerHeight * 0.4)}px`; };
  const engedelyez = () => { hozza.disabled = parancsGomb.disabled = !ta.value.trim(); };
  async function kuld(parancs) {
    const szoveg = ta.value.trim();
    if (!szoveg) return;
    dikt?.cancel();
    ta.value = ''; meret(); engedelyez();
    await vitaKuld(szoveg, parancs);
  }
  parancsGomb.addEventListener('click', () => kuld(true));
  ta.addEventListener('input', () => { meret(); engedelyez(); });
  const durva = matchMedia('(pointer: coarse)').matches;
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !durva) { e.preventDefault(); kuld(false); } });
  const urlap = el('form', { class: 'szerkeszto-hej' }, ta,
    el('div', { class: 'szerkeszto-sor' }, el('span', { class: 'halk' }, durva ? '' : 'Enter: hozzászólás · a Parancs indítja a végrehajtást'),
      el('div', { class: 'szerkeszto-gombok' }, dikt ? dikt.gomb : null, hozza, parancsGomb)));
  urlap.addEventListener('submit', (e) => { e.preventDefault(); kuld(false); });
  S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto' }, urlap, dikt ? dikt.jegyzet : null));
  S.ref.input = ta;
  S.ref.engedelyez = engedelyez;
  if (!durva) setTimeout(() => ta.focus(), 30);
}

// „+ Új vita”: téma, kontextus, körök, „várj rám” — a vita indul, és a nézete nyílik
function ujVitaUrlap() {
  const mezo = (cimke, input, sugo) => el('label', { class: 'urlap-mezo' }, el('span', {}, cimke), input, sugo ? el('small', { class: 'halk' }, sugo) : null);
  const tema = el('input', { maxlength: '300', required: true, placeholder: 'pl. Gondolatmag-radar: mit csináljunk vele?' });
  const kontextus = el('textarea', { rows: '5', maxlength: '20000', placeholder: 'Háttér, adatok, korlátok, a lehetőségek…' });
  const korok = el('input', { type: 'number', min: '1', max: '6', step: '1', value: '3' });
  const varj = el('input', { type: 'checkbox', checked: true });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const indit = el('button', { class: 'gomb gomb-fo', type: 'submit' }, 'Indítás');
  const urlap = el('form', { class: 'urlap' }, mezo('Téma — a kérdés', tema), mezo('Kontextus', kontextus, 'Amit a vitázóknak tudniuk kell. A tudásbázisodból semmi nem megy hozzájuk.'),
    mezo('Körök', korok, '1: ötletek · 2: ütköztetés · utolsó: összefésülés (top 3, első lépés, szavazás)'),
    el('label', { class: 'pipa' }, varj, ' Várj rám a körök között (minden kör után megáll)'),
    el('div', { class: 'halk' }, 'Kimi, DeepSeek és Ergo egymás után szól, kiosztott, ütköző álláspontokkal (egyikük ördögügyvéd). A végrehajtás csak a parancsodra indul.'),
    hiba, el('div', { class: 'kartya-gombok' }, indit, el('button', { class: 'gomb', type: 'button', onclick: () => d.close() }, 'Mégse')));
  const d = el('dialog', { class: 'modal' },
    el('div', { class: 'modal-fej' }, el('b', {}, 'Új Pyramid-vita'), el('button', { class: 'ikon-gomb', type: 'button', 'aria-label': 'Bezár', onclick: () => d.close() }, '✕')),
    el('div', { class: 'modal-test urlap-test' }, urlap));
  urlap.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    hiba.hidden = true; indit.disabled = true;
    try {
      const j = await api('/api/ui/vita/uj', { method: 'POST', body: { tema: tema.value.trim(), kontextus: kontextus.value.trim(), korok: Number(korok.value), varj_ram: varj.checked } });
      d.close();
      ertesit('A vita elindult.');
      await frissit({});
      nezetValt({ tipus: 'vita', id: j.vita_id });
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
    } finally { indit.disabled = false; }
  });
  d.addEventListener('close', () => d.remove());
  document.body.append(d);
  d.showModal();
  setTimeout(() => tema.focus(), 30);
}

// ── FEJLÉC ────────────────────────────────────────────────────
function fejlecRajzol() {
  const n = S.nezet;
  let cim, al, ki;
  if (n.tipus === 'ugynok' && feladatE(n.id)) {
    const f = feladatUgynok(n.id);
    ki = n.id; cim = f ? f.nev : 'Feladat-ügynök';
    const elter = f?.utolso_modell && f.utolso_modell !== f.modell_azonosito;   // a kapu tartaléka válaszolt utoljára
    al = !f ? 'megszüntetve' : [f.fut ? 'dolgozik…' : f.allapot_szoveg, elter ? `${f.modell_nev} (utoljára: ${modellRovid(f.utolso_modell)})` : f.modell_nev, f.utemezes_szoveg,
      f.kovetkezo_szoveg ? `köv.: ${f.kovetkezo_szoveg}` : null,
      `e hónap $${f.koltes.honap_usd.toFixed(2)} / $${f.havi_keret_usd.toFixed(0)}`].filter(Boolean).join(' · ');
  } else if (n.tipus === 'ugynok') {
    const u = S.adat?.ugynokok.find((x) => x.id === n.id) || { nev: n.id, elerheto: true };
    const fut = S.futok[`u:${n.id}`];
    ki = n.id; cim = u.nev;
    al = fut ? 'dolgozik…' : u.elerheto ? `elérhető${u.megjegyzes ? ` · ${u.megjegyzes}` : ''}` : `nem elérhető${u.megjegyzes ? ` · ${u.megjegyzes}` : ''}`;
    if (n.id === 'feldwebel') al += ' · közös a Telegrammal';
    if (n.id === 'leutnant') al += ' · Telegramon: „Leutnant, …”';
  } else if (n.tipus === 'vita') {
    ki = 'vita'; cim = S.vita ? `Vita #${S.vita.id} · ${S.vita.cim}` : `Vita #${n.id}`;
    al = !S.vita ? '' : S.vita.pyramid ? `Pyramid-vita · ${S.vita.pyramid.allapot_szoveg} · indította: ${S.vita.ki}`
      : `${S.vita.allapot === 'open' ? 'nyitott' : 'lezárt'} · indította: ${S.vita.ki}`;
  } else if (n.tipus === 'bongeszo') {
    ki = 'postalada'; cim = 'Böngésző';
    al = 'ha rád vár, itt átveszed · a mentett belépéseidet a Bridge írja be, a modell soha nem látja a jelszót';
  } else if (n.tipus === 'eljarasok') {
    ki = 'postalada'; cim = n.id ? `Eljárások · ${S.ejCim?.id === n.id ? S.ejCim.nev : n.id}` : 'Eljárások';
    al = 'útmutatók és megtanult eljárások — a modell csak a nevüket látja, a törzset akkor olvassa, amikor kell';
  } else if (n.tipus === 'gep') {
    ki = 'postalada'; cim = 'Gép — parancsnapló';
    al = 'a Bridge saját homokozója · Python a zárkában, hálózat nélkül · feladatonként eldobható munkamappa';
  } else if (n.tipus === 'szolgaltatasok') {
    ki = 'postalada'; cim = 'Szolgáltatások';
    al = 'beköthető MCP-szerverek · az URL és a token titkosítva, a modell soha nem látja · írás csak a jóváhagyásoddal';
  } else if (n.tipus === 'adat') {
    ki = 'postalada'; cim = 'Adatforrások';
    al = 'a saját külső szolgáltatásaid a Bridge keresőjében · a belépés titkosítva, a szinkron 30 percenként';
  } else if (n.tipus === 'memoria') {
    ki = 'postalada'; cim = 'Memória';
    al = 'rólad és a munkádról · minden beszélgetés elején a promptba kerül, csak Claude kapja · amit átírsz, az a tiéd';
  } else if (n.tipus === 'utazas') {
    ki = 'postalada'; cim = 'Utazás';
    al = 'repülő · szállás · csomag · földrajzi arbitrázs · minden ár forintban, forrással és lekérési idővel';
  } else if (n.tipus === 'ful') {
    ki = 'postalada'; cim = 'Fül';
    al = 'csak a gombodra hallgatok · átirat, teendő-javaslat · a hangot az átírás után törlöm · kifelé semmit nem küldök';
  } else if (n.tipus === 'ugyek') {
    ki = 'postalada'; cim = 'Ügyek';
    al = 'hetekig viszem a létra szerint · kérdés nélkül csak azt, amit az ügyre előre megengedtél · a másik fél levele adat';
  } else if (n.tipus === 'emberek') {
    ki = 'postalada'; cim = 'Emberek';
    al = 'a leveleidből, a naptáradból, a dokumentumaidból · azonos nevűt soha nem vonok össze · üzenetet nem küldök';
  } else if (n.tipus === 'lejaratok') {
    ki = 'postalada'; cim = 'Lejáratok';
    al = 'az irataidból kiolvasva · ami nem biztos, kérdés · naptárba csak az igened ír, magától semmi';
  } else if (n.tipus === 'elokeszites') {
    ki = 'postalada'; cim = 'Előkészítés';
    al = 'amit napközben, változásra előre megcsináltam · kifelé semmit nem teszek: ami küldést kívánna, javaslat lesz';
  } else if (n.tipus === 'attekintes') {
    ki = 'postalada'; cim = 'Áttekintés';
    al = 'mi vár a döntésedre, mi fut most, mi van ütemezve';
  } else if (n.tipus === 'mittettem') {
    ki = 'postalada'; cim = 'Mit tettem';
    al = `a kifelé ható lépéseim, és amiért megtettem · bizalmi kapu: ${S.adat?.bizalom?.mod_nev || '…'}`;
  } else {
    ki = 'postalada'; cim = 'Postaláda'; al = 'üzenetek neked a Claude-októl és a Bridge-től';
  }
  S.ref.fejId.replaceChildren(
    n.tipus === 'vita' ? el('span', { class: 'avatar semleges' }, '#')
      : n.tipus === 'attekintes' ? el('span', { class: 'avatar semleges' }, '◎')
      : n.tipus === 'mittettem' ? el('span', { class: 'avatar semleges' }, '✓')
          : n.tipus === 'eljarasok' ? el('span', { class: 'avatar semleges' }, '§')
          : n.tipus === 'adat' ? el('span', { class: 'avatar semleges' }, '⇄')
          : n.tipus === 'elokeszites' ? el('span', { class: 'avatar semleges' }, '✎')
          : n.tipus === 'lejaratok' ? el('span', { class: 'avatar semleges' }, '⏳')
          : n.tipus === 'emberek' ? el('span', { class: 'avatar semleges' }, '👥')
          : n.tipus === 'ugyek' ? el('span', { class: 'avatar semleges' }, '📂')
          : n.tipus === 'ful' ? el('span', { class: 'avatar semleges' }, '🎧')
          : n.tipus === 'utazas' ? el('span', { class: 'avatar semleges' }, '✈')
          : n.tipus === 'memoria' ? el('span', { class: 'avatar semleges' }, '◉')
          : n.tipus === 'szolgaltatasok' ? el('span', { class: 'avatar semleges' }, '⊕')
          : n.tipus === 'gep' ? el('span', { class: 'avatar semleges' }, '▸')
          : n.tipus === 'bongeszo' ? el('span', { class: 'avatar semleges' }, '▣') : avatar(ki),
    el('div', {}, el('b', {}, cim), el('small', {}, al)));
  atSzamokRajzol();
}

// ── ÁTIRAT ────────────────────────────────────────────────────
function lentVan() { const a = S.ref.atirat; return a.scrollHeight - a.scrollTop - a.clientHeight < 140; }
function leGorget() { const a = S.ref.atirat; a.scrollTop = a.scrollHeight; }

function eszkozSor(e) {
  let args = {};
  try { args = JSON.parse(e.args || '{}'); } catch { /* csonkolt */ }
  const mit = ESZKOZ_IGE[e.nev] || `Eszköz: ${e.nev}`;
  const min = args.query || args.prompt || args.name || args.title || args.url || args.model || '';
  const allapot = e.allapot === 'fut' ? 'fut' : e.allapot === 'hiba' ? 'hiba' : 'kesz';
  return el('details', { class: `eszkoz ${allapot}`, 'data-kulcs': `${e.nev}|${e.args}` },
    el('summary', {}, el('span', { class: 'nyil' }, '▸'), el('span', { class: 'mit' },
      allapot === 'hiba' ? `${mit} — nem sikerült` : mit), min ? el('span', { class: 'min' }, String(min).slice(0, 120)) : null,
    e.ms != null ? el('span', { class: 'min' }, `${(e.ms / 1000).toFixed(1)} mp`) : null),
    el('div', { class: 'eszkoz-test' }, el('b', {}, 'bemenet '), e.args || '{}',
      e.eredmeny ? ['\n\n', el('b', {}, 'eredmény '), e.eredmeny] : (allapot === 'fut' ? '\n\n… fut' : '')));
}

function eszkozBlokk(lista) {
  return el('div', { class: 'eszkozok' }, lista.map(eszkozSor));
}

function allapotChip(szoveg, fajta) { return el('span', { class: `allapot ${fajta}` }, szoveg); }

// ══ FABER-LAP (Opus-prompt 09): hol fut Faber, mennyit költött, mi vár — a Bridge kérelem-sorából ══════════════
async function faberOsszkepBetolt() {
  try { S.faberKep = await api('/api/ui/faber/osszkep'); } catch (e) { S.faberKep = { hiba: e.message || String(e) }; }
  const regi = S.ref.atirat?.querySelector('.faber-panel');
  if (regi && S.nezet.tipus === 'ugynok' && S.nezet.id === 'faber') regi.replaceWith(faberPanel());
}

const FABER_HOL = { gep: 'a gépeden', felho: 'a felhőben' };
const FABER_ALLAPOT_SZO = { uj: 'sorban', dolgozik: 'dolgozik', jovahagyasra_var: 'jóváhagyásra vár' };
const dollar = (x) => `$${(Number(x) || 0).toFixed(2)}`;

function faberPanel() {
  const k = S.faberKep;
  if (!k) return el('div', { class: 'faber-panel' }, el('span', { class: 'halk' }, 'A Faber-sor betöltése…'));
  if (k.hiba) return el('div', { class: 'faber-panel' }, allapotChip(k.hiba, 'hiba'));
  const m = k.munkasok || {};
  const munkas = (id) => {
    const x = m[id] || {};
    const cimke = id === 'gep' ? 'Gépi Faber' : 'Felhős Faber';
    const all = x.el ? allapotChip('él', 'kesz') : allapotChip(x.utolso ? 'nem jelentkezik' : 'még nem indult', 'semleges');
    return el('div', { class: 'faber-munkas' }, el('b', {}, cimke), all,
      x.utolso ? el('small', { class: 'halk' }, relativ(x.utolso)) : null,
      x.info?.mod ? el('span', { class: 'chip' }, x.info.mod === 'arnyek' ? 'árnyék' : 'éles') : null);
  };
  const gepi = (k.muhelyek || []).filter((w) => w.gazda === 'gep' && !w.arnyek).map((w) => w.repo);
  const hol = [...(k.muhelyek || []).filter((w) => w.gazda === 'felho' || w.arnyek)
    .map((w) => el('span', { class: 'chip', title: w.arnyek ? 'a felhős Faber árnyékban is lefuttatja (kártya nélkül)' : '' },
      `${w.repo}: ${FABER_HOL[w.gazda] || w.gazda}${w.arnyek ? ' + árnyék a felhőben' : ''}`)),
    gepi.length ? el('span', { class: 'chip' }, `${gepi.join(', ')}: a gépeden`) : null];
  const h = k.honap || {};
  const arany = h.keret ? Math.min(100, Math.round(100 * ((h.koltes || 0) + (h.foglalt || 0)) / h.keret)) : 0;
  const v = k.var || {};
  const sor = (x) => el('button', { class: 'faber-sor', title: 'a kártyájához gördít',
    onclick: () => document.querySelector(`[data-faber-kerelem="${x.id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }) },
    el('b', {}, `#${x.id}`), el('span', { class: 'chip' }, x.repo), el('span', { class: 'faber-kiv' }, x.kivansag || ''),
    allapotChip(FABER_ALLAPOT_SZO[x.allapot] || x.allapot, x.allapot === 'jovahagyasra_var' ? 'var' : x.allapot === 'dolgozik' ? 'fut' : 'semleges'),
    el('small', { class: 'halk' }, FABER_HOL[x.gazda] || x.gazda));
  const varo = [...(v.jovahagyasra_var || []), ...(v.dolgozik || []), ...(v.uj || [])];
  const futas = (f) => el('div', { class: 'faber-futas' },
    el('span', {}, `#${f.kerelem_id}`), el('span', { class: 'chip' }, f.munkas === 'felho' ? (f.arnyek ? 'felhő · árnyék' : 'felhő') : 'gép'),
    el('span', {}, f.allapot === 'fut' ? `fut · foglalva ${dollar(f.foglalt_usd)}` : dollar(f.koltseg_usd)),
    el('span', { class: 'halk' }, f.perc != null ? `${f.perc} perc` : ''),
    f.teszt_ok === true ? allapotChip('teszt zöld', 'kesz') : f.teszt_ok === false ? allapotChip('teszt bukott', 'hiba') : el('span'));
  return el('div', { class: 'faber-panel' },
    k.pg === false ? el('div', { class: 'faber-figyel' }, 'A Faber-sor most memóriában van (a Bridge nem éri el a Postgrest) — újraindulásnál elveszik.') : null,
    el('div', { class: 'faber-resz' }, el('div', { class: 'szakasz-cim' }, 'Hol fut'),
      el('div', { class: 'faber-munkasok' }, munkas('gep'), munkas('felho')), el('div', { class: 'faber-chipek' }, ...hol)),
    el('div', { class: 'faber-resz' }, el('div', { class: 'szakasz-cim' }, `Költés · ${h.honap || ''}`),
      el('div', { class: 'faber-keret', title: 'a felhős futások lista-áron; a foglalt összeg a futó munkamenet plafonja' },
        el('div', { class: 'faber-keret-sav' }, el('div', { class: 'faber-keret-tolt', style: `width:${arany}%` })),
        el('div', { class: 'faber-keret-szam' }, el('b', {}, dollar(h.koltes)), ` / ${dollar(h.keret)} a hónapban`,
          h.foglalt ? ` · foglalva ${dollar(h.foglalt)}` : '', ` · marad ${dollar(h.marad)} · kérelmenként legfeljebb ${dollar(h.kerelem_keret)}`))),
    el('div', { class: 'faber-resz' }, el('div', { class: 'szakasz-cim' }, varo.length ? `Mi vár (${varo.length})` : 'Mi vár'),
      varo.length ? el('div', { class: 'faber-sorok' }, ...varo.map(sor)) : el('div', { class: 'halk' }, 'Semmi: nincs nyitott kérelem.')),
    (k.futasok || []).length ? el('details', { class: 'faber-resz faber-futasok' }, el('summary', {}, 'Legutóbbi futások'), ...(k.futasok || []).map(futas)) : null);
}

function faberAllapot(c) {
  if (c.var_dontesre) return allapotChip('Jóváhagyásra vár', 'var');
  if (c.dontes && ['var', 'vár'].includes((c.allapot || '').toLowerCase())) {
    return allapotChip(c.dontes.dontes === 'mehet' ? 'Továbbítva: mehet' : 'Továbbítva: mégse', 'fut');
  }
  const a = (c.allapot || '').toLowerCase();
  if (/(eles|éles|kesz|kész|merge|siker|ok$)/.test(a)) return allapotChip(c.allapot, 'kesz');
  if (/(hiba|bukott|fail|elvet|visszavon|megse|mégse)/.test(a)) return allapotChip(c.allapot, a.includes('hiba') || a.includes('bukott') ? 'hiba' : 'semleges');
  return allapotChip(c.allapot || 'ismeretlen', 'fut');
}

function faberKartya(c, { tomor = false } = {}) {
  const hibaSav = el('div', { class: 'kartya-hiba', hidden: true });
  const gombok = c.var_dontesre ? el('div', { class: 'kartya-gombok' },
    el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: (ev) => faberDont(c.id, 'mehet', ev.currentTarget.parentNode, hibaSav) }, 'Mehet'),
    el('button', { class: 'gomb gomb-kicsi', onclick: (ev) => faberDont(c.id, 'megse', ev.currentTarget.parentNode, hibaSav) }, 'Mégse')) : null;
  return el('div', { class: `kartya${c.var_dontesre ? ' var' : ''}`, 'data-faber-kerelem': c.id },
    el('div', { class: 'kartya-fej' }, avatar('faber', { kicsi: true }), el('b', {}, `Faber · #${c.id}`),
      c.repo ? el('span', { class: 'chip' }, c.repo) : null, c.hol === 'felho' ? el('span', { class: 'chip' }, 'felhő') : null,
      el('span', { class: 'allapot-hely', style: 'margin-left:auto' }, faberAllapot(c))),
    el('p', {}, c.kivansag || '(nincs leírás)'),
    c.szoveg ? el('p', { class: 'halk' }, c.szoveg) : null,
    !tomor && c.jelentes ? el('details', {}, el('summary', {}, 'Jelentés'), el('div', { class: 'jelentes' }, c.jelentes)) : null,
    c.diffstat ? el('details', { open: !tomor && c.diffstat.length < 600 }, el('summary', {}, 'Változás (diffstat)'), el('div', { class: 'diffstat' }, c.diffstat)) : null,
    gombok, hibaSav);
}

async function faberDont(id, dontes, gombSor, hibaSav) {
  gombSor?.querySelectorAll('button').forEach((b) => { b.disabled = true; });
  try {
    const v = await api('/api/ui/faber/dont', { method: 'POST', body: { id, dontes } });
    // 09: a felhős kérelemnél a merge-komponens mondata jön vissza (beolvasztva / miért nem)
    ertesit(v?.szoveg || (dontes === 'mehet' ? `Mehet — továbbítva a Fabernek (#${id}).` : `Mégse — továbbítva a Fabernek (#${id}).`));
    if (S.nezet.tipus === 'ugynok' && S.nezet.id === 'faber') faberOsszkepBetolt();
    await frissit({ tortenet: S.nezet.tipus === 'ugynok' && S.nezet.id === 'faber' });
  } catch (e) {
    if (e instanceof Hiba401) return;
    if (hibaSav) { hibaSav.hidden = false; hibaSav.textContent = e.message; }
    gombSor?.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    if (e.status === 409) await frissit({ tortenet: true });
  }
}

function tetelCsomopont(t, jelKor = null) {
  if (t.tipus === 'eszkozok') return eszkozBlokk(t.eszkozok);
  if (t.tipus === 'rendszer') return el('div', { class: 'rendszer-sor' }, t.szoveg);
  if (t.tipus === 'esemeny') {
    return el('div', { class: 'rendszer-sor' }, el('b', {}, `Faber · #${t.kerelem}: ${t.allapot}`), t.szoveg ? ` — ${t.szoveg}` : '');
  }
  if (t.meta && S.nezet.tipus === 'vita') {
    const k = vitaTetel(t);
    if (k) return k;
  }
  if (t.tipus === 'kartya') {
    const c = S.kartyak[t.kerelem];
    if (c && c.kapu_sor === t.id) return el('div', { class: 'sor o' }, faberKartya(c));
    return el('div', { class: 'rendszer-sor' }, `Faber-kérelem #${t.kerelem} (korábbi változat): ${t.szoveg}`);
  }
  const en = t.ki === 'kommandant';
  const nezoUgynok = S.nezet.tipus === 'ugynok' ? S.nezet.id : null;
  const mutatNev = !en && (S.nezet.tipus !== 'ugynok' || t.ki !== nezoUgynok);
  const meta = el('div', { class: 'meta' });
  if (en && t.csatorna) meta.append(el('span', { class: 'chip csatorna' }, t.csatorna === 'web' ? 'web' : 'tg'));
  if (t.faber) {
    const sz = { kivansag: 'kívánság', jovahagy: 'élesítés', elvet: 'elvetés', vissza: 'visszavonás', allapot: 'állapot', parancs: 'parancs' }[t.faber.szandek] || t.faber.szandek;
    meta.append(el('span', { class: 'chip faber' }, `→ Faber · ${sz}${t.faber.repo ? ` · ${t.faber.repo}` : ''}${t.faber.kerelem ? ` · #${t.faber.kerelem}` : ''}`));
  }
  if (t.meta?.cimke) meta.append(el('span', { class: 'chip kor-cimke' }, t.meta.cimke));
  if (t.meta?.csonka) meta.append(allapotChip('csonka', 'hiba'));
  if (!en && t.modell) meta.append(el('span', { class: 'modell', title: 'a választ ténylegesen kiszolgáló modell' }, t.modell));
  if (!en && t.eszkozok?.length) meta.append(el('span', { class: 'chip' }, `eszközök: ${t.eszkozok.join(', ')}`));
  if (t.futas) {
    const f = t.futas;
    meta.append(el('span', { class: 'chip', title: f.koltes_becsult ? 'SiliconFlow-ár szerinti becslés / a futás kerete' : 'a futás költsége / a futás kerete' },
      `${f.koltes_becsult ? '~' : ''}$${Number(f.koltes_usd || 0).toFixed(2)} / $${Number(f.keret_usd || 0).toFixed(2)}`));
    if (f.kert_modell && t.modell && f.kert_modell !== t.modell) meta.append(el('span', { class: 'chip', title: 'a kapu tartaléka válaszolt' }, `kért: ${modellRovid(f.kert_modell)}`));
    if (f.jelzes) meta.append(el('span', { class: 'chip faber' }, 'szólt neked'));
    if (f.trigger && f.trigger !== 'cron') meta.append(el('span', { class: 'chip' }, `indította: ${f.kuldo && f.kuldo !== 'a Kommandant' ? f.kuldo : f.trigger}`));
  }
  if (t.ido) meta.append(el('span', {}, oraPerc(t.ido)));
  if (t.fuggo) meta.append(el('span', {}, 'küldés…'));
  if (jelKor && !en) meta.append(jelGombok(jelKor));
  return el('div', { class: `sor ${en ? 'en' : 'o'}${t.hiba ? ' hiba' : ''}${t.feladat ? ' fk-uzenet' : ''}` },
    mutatNev ? el('div', { class: 'ki-nev' }, avatar(t.ki, { kicsi: true }), jel(t.ki)?.rovid || t.ki) : null,
    t.targy ? el('div', { class: 'ki-nev', style: 'color:var(--ink)' }, t.targy) : null,
    buborek(t),
    t.feladat ? feladatValaszGomb(t.feladat, t.feladat_fajta) : null,
    meta.childNodes.length ? meta : null);
}

// MELLÉKLET (2026-11-22): a `[Melléklet #ID: név — címke]` blokk összecsukva — a fejléc látszik, a szöveg lenyitható.
const MELLEKLET_RE = /\[Melléklet #(\d+): ([^\n]*?) — ([^\n]*)\]\n?([\s\S]*?)(?=\n\n\[Melléklet #|$)/g;
function buborek(t) {
  const szoveg = t.szoveg || '';
  const hol = szoveg.indexOf('\n\n[Melléklet #');
  const b = el('div', { class: `buborek${t.fuggo ? ' fuggo' : ''}`, html: md(hol >= 0 ? szoveg.slice(0, hol) : szoveg) });
  if (hol < 0) return b;
  for (const m of szoveg.slice(hol + 2).matchAll(MELLEKLET_RE)) {
    const [, , nev, fej, torzs] = m;
    const link = (fej.match(/szerkesztő: (https:\/\/\S+)/) || [])[1];
    const cimke = fej.split(' · ').filter((x) => !x.startsWith('Studio file_id=') && !x.startsWith('szerkesztő:')).join(' · ');
    b.append(el('details', { class: 'melleklet' },
      el('summary', {}, `📎 ${nev}`, el('span', { class: 'halk' }, ` · ${cimke}`)),
      link ? el('a', { href: link, target: '_blank', rel: 'noopener', class: 'melleklet-link' }, 'megnyitás a Studióban ↗') : null,
      torzs.trim() ? el('div', { class: 'melleklet-szoveg', html: md(torzs.slice(0, 20000)) }) : null));
  }
  return b;
}

// 👍 / 👎 (11-29, Opus-prompt 01/4): csak a munkamenetben LEZÁRT élő kabin-kör kapja, annak az UTOLSÓ ügynök-válasza
// (a kör ideje alatt érkezett, nem hibás üzenet). Az előzményből betöltött régi üzenetnek nincs köre: gomb sincs.
// A jel a kör nyomára ír (a tanuló mércéje); a második jel felülírja az elsőt.
const JEL_CIMKE = { 1: 'Jó válasz — a tanuló jónak könyveli', '-1': 'Nem jó válasz — a tanuló rossznak könyveli' };

function jelHelyek(lista, kulcs) {
  const hely = new Map();
  for (const k of S.zartKorok[kulcs] || []) {
    let utolso = null;
    for (const t of lista) {
      if (t.tipus !== 'uzenet' || t.hiba || t.fuggo || (t.ki !== k.ki && t.ki !== 'feldwebel')) continue;
      const ido = ms(t.ido);
      if (ido >= k.tol && ido <= k.ig) utolso = t;
    }
    if (utolso && !hely.has(utolso)) hely.set(utolso, k.kor_id);
  }
  return hely;
}

function jelGombok(korId) {
  const a = S.jelek[korId] || {};
  const gomb = (ertek, ikon) => el('button', {
    type: 'button', class: 'jel-gomb', 'data-jel': String(ertek), 'aria-pressed': String(a.jel === ertek),
    'aria-label': JEL_CIMKE[ertek], title: JEL_CIMKE[ertek], onclick: () => jelKuld(korId, ertek) }, ikon);
  return el('span', { class: 'jel-par', role: 'group', 'aria-label': 'Visszajelzés erre a válaszra', 'data-kor': korId,
    'aria-busy': a.folyik ? 'true' : null },
  gomb(1, '👍'), gomb(-1, '👎'), el('span', { class: 'jel-hiba', role: 'status', hidden: !a.hiba }, a.hiba || ''));
}

// a gombpár helyben frissül (nem rajzolja újra az átiratot: a fókusz és a görgetés marad)
function jelFrissit(korId) {
  const a = S.jelek[korId] || {};
  for (const par of document.querySelectorAll('.jel-par')) {
    if (par.dataset.kor !== korId) continue;
    if (a.folyik) par.setAttribute('aria-busy', 'true'); else par.removeAttribute('aria-busy');
    for (const b of par.querySelectorAll('.jel-gomb')) b.setAttribute('aria-pressed', String(a.jel === Number(b.dataset.jel)));
    const h = par.querySelector('.jel-hiba');
    h.textContent = a.hiba || '';
    h.hidden = !a.hiba;
  }
}

async function jelKuld(korId, ertek) {
  const a = (S.jelek[korId] ||= { jel: null, hiba: '', folyik: false });
  if (a.folyik || a.jel === ertek) return;
  const elozo = a.jel;
  Object.assign(a, { jel: ertek, hiba: '', folyik: true });
  jelFrissit(korId);
  try {
    await api('/api/ui/nyom/jel', { method: 'POST', body: { kor_id: korId, jel: ertek } });
  } catch (e) {
    a.jel = elozo;
    if (!(e instanceof Hiba401)) {
      const hiba = e.status === 404 ? 'A kör nyoma még nincs meg — próbáld újra.' : 'Nem ment el — próbáld újra.';
      a.hiba = hiba;
      setTimeout(() => { if (a.hiba === hiba) { a.hiba = ''; jelFrissit(korId); } }, 6000);
    }
  }
  a.folyik = false;
  jelFrissit(korId);
}

async function mellekletFeltolt(fajl, t, rajzol) {
  try {
    const fd = new FormData();
    fd.append('fajl', fajl, fajl.name);
    const r = await fetch('/api/ui/melleklet', { method: 'POST', credentials: 'same-origin', body: fd });
    if (r.status === 401) { belepesNezet(); throw new Hiba401('belépés kell'); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.hiba || `HTTP ${r.status}`);
    Object.assign(t, { allapot: 'kesz', id: j.id, cimke: j.cimke });
  } catch (e) {
    Object.assign(t, { allapot: 'hiba', hiba: e.message });
  }
  rajzol();
}

function atiratRajzol({ gorget = null } = {}) {
  const lent = gorget ?? lentVan();
  const kulcs = nezetKulcs();
  const lista = [...S.tetelek, ...(S.ideiglenes[kulcs] || [])].sort((a, b) => (ms(a.ido) - ms(b.ido)) || ((a.id || 0) - (b.id || 0)));
  const nodes = [];
  if (S.tovabb && S.nezet.tipus !== 'vita') {
    nodes.push(el('div', { class: 'regebbi' }, el('button', { class: 'gomb gomb-kicsi', onclick: regebbiBetolt }, 'Régebbi üzenetek')));
  }
  let nap = null;
  const jelHely = jelHelyek(lista, kulcs);
  for (const t of lista) {
    const c = t.ido ? napCimke(t.ido) : null;
    if (c && c !== nap) { nap = c; nodes.push(el('div', { class: 'nap' }, c)); }
    nodes.push(tetelCsomopont(t, jelHely.get(t)));
  }
  if (!lista.length && !S.futok[kulcs]) nodes.push(uresAllapot());
  if (S.nezet.tipus === 'vita') { const p = vitaPanel(); if (p) nodes.unshift(p); }
  if (S.nezet.tipus === 'ugynok' && S.nezet.id === 'faber') nodes.unshift(faberPanel());   // 09: a Faber-lap
  if (S.nezet.tipus === 'ugynok' && feladatE(S.nezet.id)) { const p = utazasPanel(lista); if (p) nodes.unshift(p); }
  S.ref.elo = el('div', { class: 'elo' });
  nodes.push(S.ref.elo);
  S.ref.atirat.replaceChildren(...nodes);
  eloRajzol();
  // 12-07 este: az utazási ügynök kész út-terve az első, amit lát (megnyitáskor és új eredménynél) — nem a jelentés alja
  if (S.utPanelMutat && S.utPanel?.elem?.isConnected) { S.utPanelMutat = false; S.utPanel.elem.scrollIntoView({ block: 'start' }); }
  else if (lent) leGorget();
}

function uresAllapot() {
  const n = S.nezet;
  if (n.tipus === 'postalada') return el('div', { class: 'atirat-ures' }, el('b', {}, 'Üres a postaláda'), 'A Claude-ok ide írnak neked.');
  if (n.tipus === 'vita') return el('div', { class: 'atirat-ures' }, S.vita?.pyramid ? 'A vita indul: a moderátor kiosztja az ütköző álláspontokat…' : 'Betöltés…');
  if (feladatE(n.id)) {
    const f = feladatUgynok(n.id);
    return el('div', { class: 'atirat-ures' }, el('b', {}, 'Még nem futott'),
      f?.kovetkezo_szoveg ? `Az első futás: ${f.kovetkezo_szoveg}. Ha most kell, nyomd meg a „Futtasd most” gombot.` : 'Hamarosan itt lesz az első futás eredménye.');
  }
  const u = UGYNOK[n.id]?.rovid || n.id;
  return el('div', { class: 'atirat-ures' }, el('b', {}, `Még nem beszéltetek ${u === 'Claus' ? 'Clausszal' : `— ${u}`}`),
    n.id === 'faber' ? 'Mondd el, mit tanuljon meg: a Faber kipróbálja, és jóváhagyásra hozza.' : 'Írj, vagy nyomd meg a mikrofont, és mondd.');
}

// az élő kör: eszközsorok, az eddigi válaszok és a gépelésjelző — csak ez rajzolódik újra másodpercenként
function eloRajzol() {
  const doboz = S.ref.elo;
  if (!doboz) return;
  const kor = S.futok[nezetKulcs()];
  if (!kor) { doboz.replaceChildren(); return; }
  const nyitott = new Set([...doboz.querySelectorAll('details[open]')].map((d) => d.dataset.kulcs));
  const lent = lentVan();
  const nodes = [];
  if (kor.eszkozok?.length) nodes.push(eszkozBlokk(kor.eszkozok));
  for (const v of kor.valaszok || []) nodes.push(tetelCsomopont({ ...v, tipus: 'uzenet', modell: v.ki === kor.ugynok || v.ki === 'feldwebel' ? kor.modell : null }));
  if (kor.allapot === 'fut') {
    const fut = (kor.eszkozok || []).filter((e) => e.allapot === 'fut').map((e) => ESZKOZ_IGE[e.nev] || e.nev);
    nodes.push(el('div', { class: 'sor o' }, el('div', { class: 'gepel', 'aria-label': 'gépel' }, el('span'), el('span'), el('span')),
      el('div', { class: 'gepel-szoveg' }, `${UGYNOK[kor.ugynok]?.rovid || kor.ugynok} dolgozik${fut.length ? ` — ${fut.join(', ').toLowerCase()}` : '…'}`)));
  }
  doboz.replaceChildren(...nodes);
  doboz.querySelectorAll('details').forEach((d) => { if (nyitott.has(d.dataset.kulcs)) d.open = true; });
  if (lent) leGorget();
}

async function tortenetBetolt({ csendes = false } = {}) {
  const n = S.nezet;
  const kulcs = nezetKulcs(n);
  if (n.tipus === 'vita') {
    const v = await api(`/api/ui/vita/${n.id}`);
    if (nezetKulcs() !== kulcs) return;
    S.vita = v;
    S.tetelek = v.bejegyzesek.map((b) => ({ id: b.id, ido: b.ido, ki: b.ki === 'kommandant' ? 'kommandant' : b.ki, tipus: 'uzenet',
      meta: b.meta || null, modell: b.meta?.modell || null,
      // a szóló fejléce („**R1 · ÖTLETEK**”) a címke-chipbe megy, nem a buborékba
      szoveg: b.meta?.tipus === 'szolo' ? b.szoveg.replace(/^\*\*R\d+ · [^*\n]+\*\*[^\n]*\n+/, '') : b.szoveg }));
    if (v.kontextus) S.tetelek.unshift({ id: 0, ido: v.ido, ki: 'rendszer', tipus: 'rendszer', szoveg: v.kontextus });
    if (v.dontes) S.tetelek.push({ id: 1e9, ido: szerverMost(), ki: 'rendszer', tipus: 'rendszer', szoveg: `Döntés: ${v.dontes}` });
    S.tovabb = false;
    fejlecRajzol();
    atiratRajzol({ gorget: !csendes ? true : null });
    return;
  }
  if (n.tipus === 'bongeszo') {
    const [m, sz] = await Promise.all([api('/api/ui/bongeszo'), api('/api/ui/szef')]);
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    bongeszoRajzol(m, n.id, sz);
    return;
  }
  if (n.tipus === 'eljarasok') {
    const m = await api(n.id ? `/api/ui/eljaras?nev=${encodeURIComponent(n.id)}` : '/api/ui/eljarasok');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    if (n.id) eljarasReszletRajzol(m); else eljarasokRajzol(m);
    return;
  }
  if (n.tipus === 'adat') {
    const m = await api('/api/ui/adat');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    adatRajzol(m);
    return;
  }
  if (n.tipus === 'elokeszites') {
    const m = await api('/api/ui/elokeszites');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    elokeszitesRajzol(m, n.id);
    return;
  }
  if (n.tipus === 'ful') {
    const m = await api('/api/ui/ful');
    const r = n.id ? await api(`/api/ui/ful?id=${encodeURIComponent(n.id)}`).catch(() => null) : null;
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    fulRajzol(m, r);
    return;
  }
  if (n.tipus === 'ugyek') {
    const m = await api('/api/ui/ugyek');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    ugyekRajzol(m, n.id);
    return;
  }
  if (n.tipus === 'emberek') {
    const m = await api('/api/ui/emberek');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    emberekRajzol(m, n.id);
    return;
  }
  if (n.tipus === 'utazas') {
    S.tetelek = []; S.tovabb = false;
    utazasRajzol(S.ref.atirat, { el, api, olvas, ir, relativ, ertesit, ut: n.id });
    return;
  }
  if (n.tipus === 'attekintes') {
    S.tetelek = []; S.tovabb = false;
    attekintesMutat();                       // az utolsó adattal (vagy a csontvázzal) azonnal, aztán frissen
    await attekintesFrissit({ kenyszer: true });
    return;
  }
  if (n.tipus === 'memoria') {
    S.tetelek = []; S.tovabb = false;
    memoriaRajzol(S.ref.atirat, { el, api, ertesit, relativ, hibaKezel, ujra: () => tortenetBetolt().catch(hibaKezel) });
    return;
  }
  if (n.tipus === 'lejaratok') {
    const m = await api('/api/ui/lejaratok');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    lejaratokRajzol(m, n.id);
    return;
  }
  if (n.tipus === 'szolgaltatasok') {
    const m = await api('/api/ui/mcp');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    szolgaltatasRajzol(m);
    return;
  }
  if (n.tipus === 'gep') {
    const m = await api('/api/ui/gep');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    gepRajzol(m);
    return;
  }
  if (n.tipus === 'mittettem') {
    const m = await api('/api/ui/mittettem');
    if (nezetKulcs() !== kulcs) return;
    S.tetelek = []; S.tovabb = false;
    mitTettemRajzol(m);
    return;
  }
  if (n.tipus === 'ugynok' && n.id === 'faber') faberOsszkepBetolt();   // 09: a Faber-lap adatai, párhuzamosan
  const ablak = n.tipus === 'ugynok' ? n.id : 'postalada';
  const j = await api(`/api/ui/beszelgetes?ablak=${encodeURIComponent(ablak)}`);
  if (nezetKulcs() !== kulcs) return;
  S.tetelek = j.tetelek;
  S.kartyak = j.kartyak || {};
  S.tovabb = j.tovabb;
  S.legkisebb = j.legkisebb_id;
  // egy másik ablakban (vagy újratöltés előtt) indított, még futó kör: követjük
  for (const k of j.futo_korok || []) {
    if (!S.futok[kulcs]) { S.futok[kulcs] = { ...k }; korKovet(k.kor_id, kulcs); }
  }
  const max = Math.max(0, ...S.tetelek.map((t) => t.id || 0));
  if (max > (S.latott[ablak] || 0)) { S.latott[ablak] = max; ir('kabin.latott', S.latott); }
  atiratRajzol({ gorget: !csendes ? true : null });
  balRajzol();
  olvasKuld();
}

async function regebbiBetolt() {
  if (!S.legkisebb) return;
  const ablak = S.nezet.tipus === 'ugynok' ? S.nezet.id : 'postalada';
  const a = S.ref.atirat;
  const elotteMagas = a.scrollHeight;
  const j = await api(`/api/ui/beszelgetes?ablak=${encodeURIComponent(ablak)}&elotte=${S.legkisebb}`);
  S.tetelek = [...j.tetelek, ...S.tetelek];
  S.tovabb = j.tovabb;
  S.legkisebb = j.legkisebb_id ?? S.legkisebb;
  Object.assign(S.kartyak, j.kartyak || {});
  atiratRajzol({ gorget: false });
  a.scrollTop = a.scrollHeight - elotteMagas;
}

function nezetValt(n) {
  bongeszoAll();
  if (n.tipus === 'szef') n = { tipus: 'bongeszo' };       // a Széf a Böngésző lap alá költözött (11-29)
  S.nezet = n;
  ir('kabin.nezet', n);
  S.tetelek = []; S.vita = null; S.tovabb = false;
  fiokZar();
  fejlecRajzol();
  balRajzol();
  szerkesztoEpit();
  S.ref.atirat.replaceChildren(el('div', { class: 'atirat-ures' }, 'Betöltés…'));
  tortenetBetolt().catch(hibaKezel);
}

// ── ÁTTEKINTÉS (12-12, static/app/attekintes.js) ─────────────────
// Az adat 20 másodpercenként jön (látható lapnál), és minden gomb után azonnal. A fejléc és a bal sáv száma ebből van
// (rád vár: bíbor, fut: kék). Nyitott nézetnél minden frissítés újrarajzol (a „8 perc múlva” így nem avul el); a helyben
// nyitott megerősítés és a félig írt válasz megmarad, gépelés közben pedig nem rajzol újra.
const AT_PERIODUS_MS = 20000;

// a többi lap, ahol szintén vár rád valami (a bal sáv bíbor számlálóiból) — a „Rád vár” alján linkként
function atLapok() {
  const a = S.adat || {};
  const db = (x) => Number(x || 0);
  return [
    { nev: 'Előkészítés', db: db(a.elokeszites?.var), nezet: { tipus: 'elokeszites' } },
    { nev: 'Ügyek', db: db(a.ugyek?.var), nezet: { tipus: 'ugyek' } },
    { nev: 'Lejáratok', db: db(a.lejaratok?.var), nezet: { tipus: 'lejaratok' } },
    { nev: 'Emberek', db: db(a.emberek?.var), nezet: { tipus: 'emberek' } },
    { nev: 'Fül', db: db(a.ful?.var), nezet: { tipus: 'ful' } },
    { nev: 'Eljárások', db: db(a.eljarasok?.var) + db(a.eljarasok?.elavult), nezet: { tipus: 'eljarasok' } },
    { nev: 'Böngésző', db: db(a.bongeszo?.var), nezet: { tipus: 'bongeszo' } },
    { nev: 'Javaslatok', db: (a.kezdemenyezes?.javaslatok?.fuggo || []).length, nezet: { tipus: 'munkapad' } },
  ];
}

// a kártya „megnyit” gombja: a kabin meglévő nézete (vissza: a fejléc Áttekintés gombja, vagy a fiók / ablak bezárása)
function atMegnyit(n) {
  if (!n) return;
  if (n.tipus === 'fokonyv') { ir('kabin.fk_nyit', Number(n.id)); fokonyvLinkNyit(); return; }
  if (n.tipus === 'kozos') { feladatNyit(Number(n.id)); return; }
  if (n.tipus === 'uj_ugynok') { ujUgynokUrlap(); return; }
  if (n.tipus === 'munkapad') {
    // keskeny képernyőn a fiók nyílik; széles képernyőn a munkapad már látszik — a tetejére gördül és egy pillanatra
    // kiemelődik, hogy a gomb láthatóan vigyen valahova
    fiokNyit('jobb');
    S.ref.munkapad.scrollTo?.({ top: 0, behavior: 'smooth' });
    S.ref.jobb.classList.add('villan');
    setTimeout(() => S.ref.jobb.classList.remove('villan'), 1400);
    return;
  }
  nezetValt(n);
}

function atSzamokRajzol() {
  const R = S.ref;
  if (!R.atRad) return;
  const sz = attekintesSzamok(S.at.adat);
  R.atRad.hidden = !sz.rad_var; R.atRad.textContent = sz.rad_var; R.atRad.title = `${sz.rad_var} vár a döntésedre`;
  R.atFut.hidden = !sz.fut; R.atFut.textContent = sz.fut; R.atFut.title = `${sz.fut} fut most`;
  R.atGomb.classList.toggle('aktiv', S.nezet.tipus === 'attekintes');
  R.atGomb.setAttribute('aria-label', `Áttekintés: ${sz.rad_var} vár rád, ${sz.fut} fut most`);
}

function attekintesMutat() {
  if (S.nezet.tipus !== 'attekintes') return;
  attekintesRajzol(S.ref.atirat, S.at.adat, {
    el, api, ertesit, megnyit: atMegnyit, lapok: atLapok(), most: () => Date.now() + S.eltolas,
    frissit: async () => { await attekintesFrissit({ kenyszer: true }); frissit({}).catch(hibaKezel); },
  });
}

async function attekintesFrissit({ kenyszer = false } = {}) {
  if (S.at.folyik) {
    if (!kenyszer) return S.at.folyik;
    await S.at.folyik.catch(() => {});       // egy gomb után: a régebbi kérés adata már lehet elavult — újra kérjük
    if (S.at.folyik) return S.at.folyik;
  }
  S.at.folyik = (async () => {
    try {
      const j = await api('/api/ui/attekintes');
      const jel = JSON.stringify([j.szamok, j.nem_elerheto]);
      const szamValt = jel !== S.at.jel;
      S.at.adat = j; S.at.jel = jel;
      atSzamokRajzol();
      if (szamValt) balRajzol();
      const gepel = S.ref.atirat?.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA';
      if (S.nezet.tipus === 'attekintes' && (kenyszer || !gepel)) attekintesMutat();
    } catch (e) {
      if (!(e instanceof Hiba401) && S.nezet.tipus === 'attekintes') hibaKezel(e);
    } finally { S.at.folyik = null; }
  })();
  return S.at.folyik;
}

// ── UTAZÁSI ÜGYNÖK: AZ ÚT-TERV AZ ABLAKBAN (12-07 este) ───────────────────
// A Kommandant: „ha egy ilyen kérés indulna, akkor automatikusan nyisson egy utazás összevető ügynököt, az pedig a
// saját chatjében automatikusan nyissa meg a felületet”. Az utazási ügynök (`sablon: utazas`) — vagy bármelyik
// feladat-ügynök, amelyik út-terv linket jelentett — ablakának tetején az Utazás nézet, a legutóbbi jelentés első
// `kabin_link`-jével; amíg nincs, a „keres…” sor. Ugyanannál a keresésnél nem rajzolja újra (állapot, görgetés).
const UT_LINK = /[?&]nezet=utazas&(?:amp;)?ut=(\d{1,10})/g;
function utazasPanel(lista) {
  const f = feladatUgynok(S.nezet.id);
  let ut = null;
  for (const t of lista) {
    if (t.ki !== S.nezet.id) continue;
    const m = [...String(t.szoveg || '').matchAll(UT_LINK)];
    if (m.length) ut = m[0][1];
  }
  if (!ut && f?.sablon !== 'utazas') return null;
  const kulcs = `${S.nezet.id}:${ut || (f?.fut ? 'fut' : '-')}`;
  if (S.utPanel?.kulcs === kulcs) return S.utPanel.elem;
  const test = el('div', { class: 'ut-beagyazott-test' });
  const elem = el('section', { class: 'ut-beagyazott' },
    el('div', { class: 'ut-beagyazott-fej' },
      el('b', {}, '✈ Út-terv'),
      el('small', { class: 'halk' }, ut ? 'az ügynök keresése — a csomag, a szállások és a foglalási linkek' : 'az ügynök ide teszi az eredményt'),
      ut ? el('button', { type: 'button', class: 'gomb gomb-kicsi', onclick: () => nezetValt({ tipus: 'utazas', id: ut }) }, 'Teljes nézet ›') : null),
    test);
  if (ut) { utazasRajzol(test, { el, api, olvas, ir, relativ, ertesit, ut, beagyazott: true }); S.utPanelMutat = true; }
  else {
    test.append(el('div', { class: 'ut-tolt' }, f?.fut ? el('span', { class: 'betolt-jel kicsi' }) : null,
      f?.fut ? 'Az ügynök keres — egy út 1–3 perc, több cél 5–8. Itt nyílik meg az út-terv.'
        : 'Még nincs út-terv. Lent az „Új utasítás” mezőben kérhetsz új keresést (más dátum, létszám, indulás).'));
  }
  S.utPanel = { kulcs, elem };
  return elem;
}

// ── SZERKESZTŐ (gépelés + diktálás) ──────────────────────────
function szerkesztoEpit() {
  const n = S.nezet;
  if (n.tipus === 'ugynok' && feladatE(n.id)) { ugynokPanelRajzol(); return; }
  if (n.tipus === 'vita') { vitaSzerkesztoEpit(); return; }
  if (n.tipus === 'attekintes') {          // 12-12: a lap maga a tábla — telefonon minden sor a kártyáké
    S.ref.szerkeszto.replaceChildren();
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'postalada') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' }, 'A postaládára nem lehet válaszolni — írj Clausnak, ő továbbadja.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'bongeszo') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Amíg nálad van a böngésző, Claus nem lép. Jelszót itt sem mutatok. Belépést Clausnak mondj: „lépj be a … oldalra”.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'eljarasok') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „ezt jegyezd meg így”. Amit itt átírsz és mentesz, azt ő többé nem írja felül.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'gep') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban mondd: „nézd meg ezt a repót: …”, „miért nem nyílik meg ez a pptx?” — itt látod, mit futtatott hozzá.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'szolgaltatasok') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban mondd: „kösd be a Linear-t” — linket ad ide. Az URL-t és a tokent csak itt írd be, a csetbe ne.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'ful') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is kérdezheted: „mi hangzott el a tegnapi megbeszélésen?”, „milyen teendők jöttek ki?” — Telegramon a „fül” feliratú hang is ide jön.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'ugyek') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „intézd el a dugattyút: csere vagy a pénzem vissza”, „hol tart a dugattyú?”, „#V3 elfogadom”, „#V3 lezárom” — vagy válaszolj az ügy üzenetére.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'emberek') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „#U3 ugyanaz”, „#U3 külön”, „#I12 kész”, „#I12 nem ígéret” — vagy kérdezd: „mit ígértem Lacinak?”'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'memoria') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „jegyezd meg, hogy…”, „felejtsd el, hogy…”, „mutasd a memóriádat”.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'utazas') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „nézd meg a hurghadai utat április 9–16-ra két főre, Bécsből is” — ugyanezt az eszközt használja.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'lejaratok') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „#L7 jó”, „#L7 nem”, „#L7 2031-06-05” — vagy kérdezd: „mikor jár le a biztosításom?”'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'elokeszites') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Clausnak szóban is mondhatod: „#E12 halaszd holnapig”, „#E12 nem kell”, „kevesebb ilyet #E12”, „mutasd az #E12-t”.'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'adat') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Claus szóban is keres bennük: „keresd meg a Drive-on a bérleti szerződést”, „mi van a Notionban a projektről?”'));
    S.ref.input = null;
    return;
  }
  if (n.tipus === 'mittettem') {
    S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' },
      'Ez a lap napló. Szabályt Clausnak mondj: „cégen kívülre mindig kérdezz”, „Virinek válaszolhatsz kérdés nélkül”.'));
    S.ref.input = null;
    return;
  }
  const ta = el('textarea', { rows: '1', placeholder: HELYKITOLTO[n.tipus === 'vita' ? 'vita' : n.id] || 'Üzenet…', 'aria-label': 'Üzenet' });
  const kuld = el('button', { class: 'ikon-gomb kuld', type: 'submit', 'aria-label': 'Küldés', title: 'Küldés', disabled: true,
    html: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M3.4 20.4 21 12 3.4 3.6 3.3 10l12.6 2-12.6 2z"/></svg>' });
  const dikt = diktalas(ta, { kuldd: () => urlapKuld() });
  // MELLÉKLET: fénykép, PDF, Word… (telefonon a kamera is) → a Studióba és a Feldwebelhez
  const mellekletek = [];
  const csempek = el('div', { class: 'melleklet-csempek' });
  const fajlInput = el('input', { type: 'file', multiple: true, hidden: true });
  const csatol = (n.tipus === 'ugynok' && n.id !== 'faber')
    ? el('button', { class: 'ikon-gomb', type: 'button', 'aria-label': 'Melléklet', title: 'Fénykép vagy dokumentum csatolása',
      onclick: () => fajlInput.click(),
      html: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M21 11.5 12.4 20a5.5 5.5 0 0 1-7.8-7.8l8.9-8.9a3.7 3.7 0 0 1 5.2 5.2l-8.9 8.9a1.8 1.8 0 0 1-2.6-2.6l8.1-8.1"/></svg>' })
    : null;
  function csempeRajzol() {
    csempek.replaceChildren(...mellekletek.map((t, i) => el('span', { class: `melleklet-csempe ${t.allapot}`, title: t.hiba || t.cimke || '' },
      `📎 ${t.nev}`,
      el('span', { class: 'halk' }, t.allapot === 'fel' ? ' · olvasom…' : t.allapot === 'hiba' ? ` · ${t.hiba}` : ` · ${t.cimke || 'kész'}`),
      el('button', { type: 'button', class: 'csempe-x', 'aria-label': 'Eltávolítás', onclick: () => { mellekletek.splice(i, 1); csempeRajzol(); } }, '×'))));
    engedelyez();
  }
  fajlInput.addEventListener('change', () => {
    for (const f of fajlInput.files) {
      const t = { nev: f.name, allapot: 'fel' };
      mellekletek.push(t);
      mellekletFeltolt(f, t, csempeRajzol);
    }
    fajlInput.value = '';
    csempeRajzol();
  });
  const gombok = el('div', { class: 'szerkeszto-gombok' }, csatol, dikt ? dikt.gomb : null, kuld);
  const durva = matchMedia('(pointer: coarse)').matches;
  const urlap = el('form', { class: 'szerkeszto-hej' }, csempek, ta, fajlInput,
    el('div', { class: 'szerkeszto-sor' }, el('span', { class: 'halk' }, durva ? '' : 'Enter: küldés · Shift+Enter: új sor'), gombok));
  const meret = () => { ta.style.height = 'auto'; ta.style.height = `${Math.min(ta.scrollHeight, innerHeight * 0.4)}px`; };
  const kesz = () => mellekletek.filter((t) => t.allapot === 'kesz');
  const engedelyez = () => {
    kuld.disabled = (!ta.value.trim() && !kesz().length) || mellekletek.some((t) => t.allapot === 'fel')
      || Boolean(S.futok[nezetKulcs()]);
  };
  ta.addEventListener('input', () => { meret(); engedelyez(); });
  ta.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !durva) { e.preventDefault(); urlapKuld(); }
  });
  function urlapKuld() {
    const szoveg = ta.value.trim();
    const mm = kesz();
    if ((!szoveg && !mm.length) || S.futok[nezetKulcs()] || mellekletek.some((t) => t.allapot === 'fel')) return;
    dikt?.cancel();
    ta.value = ''; meret();
    mellekletek.length = 0; csempeRajzol();
    kuldes(szoveg, mm);
  }
  urlap.addEventListener('submit', (e) => { e.preventDefault(); urlapKuld(); });
  S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto' }, urlap, dikt ? dikt.jegyzet : null));
  S.ref.input = ta;
  S.ref.engedelyez = engedelyez;
  if (!durva) setTimeout(() => ta.focus(), 30);
}

async function kuldes(szoveg, mellekletek = [], felulet = null) {
  const n = { ...S.nezet };
  const kulcs = nezetKulcs(n);
  if (felulet && S.futok[kulcs]) { ertesit('Előbb várd meg a futó választ.', true); return; }
  if (n.tipus === 'vita') {
    try {
      await api(`/api/ui/vita/${n.id}`, { method: 'POST', body: { szoveg } });
      await tortenetBetolt();
    } catch (e) { hibaKezel(e); }
    return;
  }
  const indult = szerverMost();
  const lathato = [szoveg, ...mellekletek.map((t) => `📎 ${t.nev}`)].filter(Boolean).join('\n');
  const fuggo = { ido: indult, ki: 'kommandant', szoveg: lathato, tipus: 'uzenet', csatorna: 'web', fuggo: true };
  (S.ideiglenes[kulcs] ||= []).push(fuggo);
  S.futok[kulcs] = { ugynok: n.id, allapot: 'fut', valaszok: [], eszkozok: [], indult, sajat: fuggo };
  atiratRajzol({ gorget: true });
  fejlecRajzol(); balRajzol(); S.ref.engedelyez?.();
  try {
    // 12-02: a generált felület gombja (openui.js) a saját útján megy: a kör kifelé ható lépése csak javaslat lesz
    const j = felulet ? await api('/api/ui/openui/esemeny', { method: 'POST', body: { ...felulet, ugynok: n.id } })
      : await api('/api/ui/chat', { method: 'POST', body: { szoveg, ugynok: n.id, mellekletek: mellekletek.map((t) => t.id) } });
    if (j.szoveg) fuggo.szoveg = j.szoveg;
    S.futok[kulcs].kor_id = j.kor_id;
    korKovet(j.kor_id, kulcs);
  } catch (e) {
    delete S.futok[kulcs];
    fuggo.fuggo = false;
    if (!(e instanceof Hiba401)) {
      S.ideiglenes[kulcs].push({ ido: szerverMost(), ki: n.id, tipus: 'uzenet', hiba: true, szoveg: `Nem ment el: ${e.message}` });
    }
    if (nezetKulcs() === kulcs) { atiratRajzol({ gorget: true }); fejlecRajzol(); S.ref.engedelyez?.(); }
  }
}

async function korKovet(korId, kulcs) {
  let hibak = 0;
  for (;;) {
    await new Promise((r) => setTimeout(r, 900));
    let j;
    try {
      j = await api(`/api/ui/chat/${korId}`);
      hibak = 0;
    } catch (e) {
      if (e instanceof Hiba401) return;
      if (e.status === 404 || ++hibak > 20) {
        korVege(kulcs, { allapot: 'hiba', hiba: e.status === 404 ? 'A kör elveszett (újraindult a Bridge?). Az előzményben megnézem, mi ért célba.' : e.message, valaszok: [], eszkozok: [] });
        return;
      }
      continue;
    }
    const kor = S.futok[kulcs];
    if (!kor) return;
    Object.assign(kor, j);
    if (nezetKulcs() === kulcs) eloRajzol();
    if (j.allapot !== 'fut') { korVege(kulcs, j); return; }
  }
}

// 12-02 (kabin_jelzes.py): OLVASÁS-NYUGTA. A kész kör akkor olvasott, ha a lap LÁTHATÓ és épp annak a beszélgetésnek a
// nézete van nyitva; addig a nézetkulcsnál vár. Nyugta nélkül 45 mp után tartalom nélküli jelzés megy a telefonra (ntfy).
function olvasKuld() {
  if (document.visibilityState !== 'visible') return;
  const k = nezetKulcs(), lista = S.olvasatlan[k];
  if (!lista?.length) return;
  delete S.olvasatlan[k];
  for (const id of lista) api(`/api/ui/chat/${id}/olvasva`, { method: 'POST', body: {} }).catch(() => {});
}

async function korVege(kulcs, j) {
  const kor = S.futok[kulcs] || {};
  delete S.futok[kulcs];
  if (j.kor_id && j.allapot !== 'fut') { (S.olvasatlan[kulcs] ||= []).push(j.kor_id); olvasKuld(); }
  // a lezárt kör (van nyoma) a 👍 / 👎-hoz: a válasza az átiratban ebben az időablakban van
  if (j.allapot === 'kesz' && j.kor_id && j.jelezheto) {
    const zart = (S.zartKorok[kulcs] ||= []);
    zart.push({ kor_id: j.kor_id, ki: kor.ugynok || j.ugynok, tol: ms(kor.indult || j.indult) - 5000, ig: Date.now() + S.eltolas + 3000 });
    if (zart.length > 40) zart.shift();
  }
  // A kör után az előzmény a forrás (messages-tábla); ami nem tárolódik (API-hiba, parancs-kimenet, Faber-nyugta,
  // az eszközök részletei), az a munkamenet végéig ideiglenesként marad, időrendben a helyén.
  const ideig = (S.ideiglenes[kulcs] ||= []);
  if (kor.sajat) kor.sajat.fuggo = false;
  const elsoIdo = j.valaszok?.[0]?.ido || szerverMost();
  if (j.eszkozok?.length) ideig.push({ tipus: 'eszkozok', eszkozok: j.eszkozok, ido: new Date(ms(elsoIdo) - 1).toISOString() });
  const valaszok = (j.valaszok || []).map((v) => ({ ...v, tipus: 'uzenet', modell: v.ki === kor.ugynok || v.ki === 'feldwebel' ? j.modell : null }));
  if (j.allapot === 'hiba' && j.hiba) valaszok.push({ ido: szerverMost(), ki: kor.ugynok || 'feldwebel', tipus: 'uzenet', hiba: true, szoveg: j.hiba });
  if (nezetKulcs() === kulcs) {
    try { await tortenetBetolt({ csendes: true }); } catch (e) { hibaKezel(e); }
  }
  const indultMs = ms(kor.indult) - 5000;
  const tarolt = (ki) => S.tetelek.some((t) => t.ki === ki && t.tipus === 'uzenet' && ms(t.ido) >= indultMs);
  if (kor.sajat && S.tetelek.some((t) => t.ki === 'kommandant' && (t.szoveg || '').trim() === kor.sajat.szoveg.trim() && ms(t.ido) >= indultMs)) {
    S.ideiglenes[kulcs] = ideig.filter((t) => t !== kor.sajat);
  }
  for (const v of valaszok) {
    if (!v.hiba && tarolt(v.ki)) continue;
    S.ideiglenes[kulcs].push(v);
  }
  if (nezetKulcs() === kulcs) atiratRajzol({});
  fejlecRajzol(); balRajzol(); S.ref.engedelyez?.();
  frissit({}).catch(() => {});
}

// ── FELADAT-ÜGYNÖK: panel az ablak alján + „+ Új ügynök” ──────
function ugynokPanelRajzol() {
  const n = S.nezet;
  const f = feladatUgynok(n.id);
  S.ref.input = null;
  // a 12 mp-es frissítés újrarajzolja: a lenyitott részletek maradjanak nyitva, futó művelet és gépelés közben ne
  // rajzoljon; a félig megírt utasítás megmarad
  const regi = S.ref.szerkeszto.querySelector('.ugynok-panel');
  if (regi?.dataset.dolgozik) return;
  const regiTa = regi?.querySelector('textarea.utasitas');
  if (regiTa && document.activeElement === regiTa && regi.dataset.id === n.id) return;
  const vazlat = regi?.dataset.id === n.id ? (regiTa?.value || '') : '';
  const nyitva = Boolean(regi?.querySelector('details')?.open) && regi.dataset.id === n.id;
  if (!f) { S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto-zar' }, 'Ez az ügynök már nincs meg.')); return; }
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const gombok = el('div', { class: 'kartya-gombok' });
  const muvelet = async (m, kerdes) => {
    if (kerdes && !confirm(kerdes)) return;
    const panel = S.ref.szerkeszto.querySelector('.ugynok-panel');
    if (panel) panel.dataset.dolgozik = '1';
    gombok.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/ugynok/muvelet', { method: 'POST', body: { id: n.id, muvelet: m } });
      ertesit(j.uzenet || 'Rendben.');
      if (panel) delete panel.dataset.dolgozik;
      if (m === 'megszuntet') { await frissit({}); nezetValt({ tipus: 'ugynok', id: 'feldwebel' }); return; }
      await frissit({ tortenet: true });
    } catch (e) {
      if (e instanceof Hiba401) return;
      if (panel) delete panel.dataset.dolgozik;
      hiba.hidden = false; hiba.textContent = e.message;
      gombok.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  gombok.append(
    el('button', { class: 'gomb gomb-fo gomb-kicsi', disabled: f.fut, title: 'Egy futás most, az ütemezéstől függetlenül', onclick: () => muvelet('futtat') }, f.fut ? 'Dolgozik…' : 'Futtasd most'),
    f.allapot === 'aktiv'
      ? el('button', { class: 'gomb gomb-kicsi', title: 'Az ütemezés szünetel; ha éppen dolgozik, megáll', onclick: () => muvelet('leallit') }, 'Leállít')
      : el('button', { class: 'gomb gomb-kicsi', onclick: () => muvelet('ujraindit') }, 'Újraindít'),
    el('button', { class: 'gomb gomb-kicsi', title: 'A legutóbbi jelentés Word-dokumentumként (szerkesztő-link a Studióban)', onclick: () => muvelet('dokumentum') }, 'Word'),
    el('button', { class: 'gomb gomb-kicsi', title: 'Modell, extra prompt, ütemezés, keret, jogosultságok', onclick: () => ujUgynokUrlap(f) }, 'Szerkeszt'),
    el('button', { class: 'gomb gomb-kicsi gomb-vesz', onclick: () => muvelet('megszuntet', `Végleg megszünteted: „${f.nev}”?`) }, 'Megszüntet'));
  // ÚJ UTASÍTÁS (11-23, a Kommandant: „itt egyébként nem tudok az agentnek új utasítást adni”): egy azonnali futás
  // ugyanazzal az ügynökkel, az utasítással a lap tetején; az állandó feladat marad (arra a „Szerkeszt” való)
  const ta = el('textarea', { class: 'utasitas', rows: '2', maxlength: '4000', 'aria-label': 'Új utasítás az ügynöknek',
    placeholder: f.fut ? 'Most dolgozik — a futás végén küldheted az új utasítást…' : 'Új utasítás az ügynöknek… (pl. „a tanulmány itt van: …, ebből dolgozz”)' });
  ta.value = vazlat;
  const kuldGomb = el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'submit', disabled: !vazlat.trim() || f.fut,
    title: 'Egy futás most ezzel az utasítással; az állandó feladat nem változik' }, 'Küldöm');
  ta.addEventListener('input', () => { kuldGomb.disabled = !ta.value.trim() || f.fut; });
  ta.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !matchMedia('(pointer: coarse)').matches) { e.preventDefault(); urlap.requestSubmit(); }
  });
  const urlap = el('form', { class: 'utasitas-sor' }, ta, kuldGomb);
  urlap.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const szoveg = ta.value.trim();
    if (!szoveg || f.fut) return;
    const panel = S.ref.szerkeszto.querySelector('.ugynok-panel');
    if (panel) panel.dataset.dolgozik = '1';
    kuldGomb.disabled = true; ta.disabled = true; hiba.hidden = true;
    try {
      const j = await api('/api/ui/ugynok/utasitas', { method: 'POST', body: { id: n.id, szoveg } });
      ta.value = '';
      ertesit(j.uzenet || 'Elküldtem — dolgozik rajta.');
      if (panel) delete panel.dataset.dolgozik;
      await frissit({ tortenet: true });
    } catch (e) {
      if (panel) delete panel.dataset.dolgozik;
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      kuldGomb.disabled = false; ta.disabled = false;
    }
  });
  const k = f.koltes;
  const valodi = f.utolso_modell && f.utolso_modell !== f.modell_azonosito ? modellRovid(f.utolso_modell) : '';
  const adat = [
    ['Feladat', f.feladat],
    ['Modell', `${f.modell_nev}${valodi ? ` · utoljára a kapu tartaléka válaszolt: ${valodi}` : ''}${f.szolgaltato === 'siliconflow' ? ' · tudásbázis nélkül' : ''}`],
    f.extra_prompt ? ['Extra prompt', f.extra_prompt] : null,
    ['Megvitathatja', f.vitapartnerek?.length ? `${f.vitapartnerek.map((p) => p.nev).join(', ')} (legfeljebb ${f.vita_max} kérdés/futás)` : 'senkivel'],
    ['Feladatot adhat', f.utasithat?.length ? f.utasithat.map((p) => p.nev).join(', ') : 'senkinek'],
    ['Ütemezés', `${f.utemezes_szoveg}${f.kovetkezo_szoveg ? ` · legközelebb ${f.kovetkezo_szoveg}` : ''}${f.ok ? ` · ${f.ok}` : ''}`],
    ['Szól', f.ertesites === 'mindig' ? 'minden futás után' : 'ha van mit jelezni'],
    ['Word-dokumentum', { auto: 'magától, ha kutatás / életrajz / összefoglaló a feladat', mindig: 'minden futás után', soha: 'nem kell' }[f.dokumentum || 'auto']],
    f.kaszkad ? ['Kaszkád', 'BE (mérésre): a gyűjtés Haikuval, az írás a saját modelljével'] : null,
    ['Költés', `utolsó $${Number(k.utolso_usd || 0).toFixed(2)} · e hónap $${k.honap_usd.toFixed(2)} / $${f.havi_keret_usd.toFixed(0)} · összesen $${k.osszes_usd.toFixed(2)} (${k.futasok} futás) · keret $${f.keret_usd.toFixed(2)}/futás`],
  ];
  S.ref.szerkeszto.replaceChildren(el('div', { class: 'szerkeszto' }, el('div', { class: 'szerkeszto-hej ugynok-panel', 'data-id': n.id },
    el('details', { open: nyitva }, el('summary', {}, el('span', {}, allapotChip(f.fut ? 'dolgozik' : f.allapot_szoveg, f.fut ? 'fut' : f.allapot === 'aktiv' ? 'kesz' : 'semleges')),
      el('span', { class: 'halk' }, ` ${f.feladat.slice(0, 90)}${f.feladat.length > 90 ? '…' : ''}`)),
    el('dl', { class: 'ugynok-adat' }, adat.filter(Boolean).map(([c, v]) => [el('dt', {}, c), el('dd', {}, v)]))),
    urlap, gombok, hiba,
    el('div', { class: 'halk', style: 'margin-top:6px' }, 'Kifelé nem lép: levélből tervezet, naptárból javaslat lesz. Módosíthatod a „Szerkeszt” gombbal, vagy szólj Clausnak.'))));
}

// a modell rövid neve, mint a szerveren (cimzett.modell_rovid): 'claude-sonnet-5-5' → 'Sonnet 5.5'
function modellRovid(m) {
  if (!m) return '';
  if (m.startsWith('claude-')) { const r = m.slice(7).split('-'); return `${r[0][0].toUpperCase()}${r[0].slice(1)} ${r.slice(1).join('.')}`; }
  return m.split('/').pop();
}
const MODELL_TARTALEK = [{ kulcs: 'sonnet', nev: 'Claude Sonnet 5.5', szolgaltato: 'anthropic' }];

// „+ Új ügynök” és „Szerkeszt”: ugyanaz az űrlap; szerkesztésnél csak a változás megy (a szerver dönti el, mi változott)
function ujUgynokUrlap(f = null) {
  const szerk = Boolean(f);
  const mezo = (cimke, input, sugo) => el('label', { class: 'urlap-mezo' }, el('span', {}, cimke), input, sugo ? el('small', { class: 'halk' }, sugo) : null);
  const nev = el('input', { maxlength: '60', placeholder: 'pl. Kamatfigyelő', required: true, value: f?.nev || '' });
  const feladat = el('textarea', { rows: '4', maxlength: '4000', placeholder: 'pl. Nézd meg az MNB legfrissebb közleményeit, és szólj, ha kamatdöntés van (mennyi lett, mihez képest).', required: true });
  feladat.value = f?.feladat || '';
  const modellek = S.adat?.feladat_ugynok_modellek?.length ? S.adat.feladat_ugynok_modellek : MODELL_TARTALEK;
  const modell = el('select', {}, modellek.map((m) => el('option', { value: m.kulcs, selected: m.kulcs === (f?.modell || 'sonnet') },
    `${m.nev}${m.szolgaltato === 'siliconflow' ? ' — SiliconFlow, tudásbázis nélkül' : ''}`)));
  const extra = el('textarea', { rows: '3', maxlength: '2000', placeholder: 'pl. Légy tömör: legfeljebb 3 mondat, a számok táblázatban.' });
  extra.value = f?.extra_prompt || '';
  const mikor = el('select', {}, [...(szerk ? [['marad', `Marad: ${f.utemezes_szoveg}`]] : []), ['most', szerk ? 'Egyszer (nincs ütemezés)' : 'Egyszer, most'],
    ['napi', 'Minden nap'], ['hetkoznap', 'Hétköznap'], ['heti', 'Hetente'], ['oranken', 'Óránként'], ['ekkor', 'Egyszer, ekkor'], ['cron', 'Saját cron']]
    .map(([v, t]) => el('option', { value: v }, t)));
  const ora = el('input', { type: 'time', value: '07:00' });
  const nap = el('select', {}, ['vasárnap', 'hétfő', 'kedd', 'szerda', 'csütörtök', 'péntek', 'szombat'].map((t, i) => el('option', { value: String(i), selected: i === 1 }, t)));
  const ekkor = el('input', { type: 'datetime-local' });
  const cron = el('input', { placeholder: '0 7 * * *', spellcheck: 'false', value: f?.utemezes || '' });
  const ertesites = el('select', {}, szerk ? null : el('option', { value: '' }, 'Magától (figyelőnél: ha van mit jelezni)'),
    el('option', { value: 'ha_van', selected: f?.ertesites === 'ha_van' }, 'Csak ha van mit jelezni'),
    el('option', { value: 'mindig', selected: f?.ertesites === 'mindig' }, 'Minden futás után'));
  const keret = el('input', { type: 'number', min: '0.05', max: '5', step: '0.05', value: String(f?.keret_usd ?? '0.50') });
  const havi = el('input', { type: 'number', min: '1', max: '50', step: '1', value: String(f?.havi_keret_usd ?? '10') });
  const vitaMax = el('input', { type: 'number', min: '1', max: '6', step: '1', value: String(f?.vita_max ?? 3) });
  const dokumentum = el('select', {}, [['auto', 'Magától (kutatás, életrajz, összefoglaló)'], ['mindig', 'Minden futás után'], ['soha', 'Nem kell']]
    .map(([v, t]) => el('option', { value: v, selected: v === (f?.dokumentum || 'auto') }, t)));
  const kaszkad = el('input', { type: 'checkbox', checked: Boolean(f?.kaszkad) });
  // jogosultságok: a fix partnerek és a többi feladat-ügynök (önmagát nem)
  const tobbi = (S.adat?.ugynokok || []).filter((u) => u.feladat_ugynok && u.id !== f?.id).map((u) => ({ id: u.id, nev: u.nev }));
  const pipak = (lehet, van) => {
    const valasztott = new Set((van || []).map((p) => p.id));
    const dobozok = lehet.map((p) => el('label', { class: 'pipa' }, el('input', { type: 'checkbox', value: p.id, checked: valasztott.has(p.id) }), ` ${p.nev}`));
    return { doboz: el('div', { class: 'pipak' }, dobozok.length ? dobozok : el('span', { class: 'halk' }, 'nincs kit')),
      ertek: () => dobozok.map((d) => d.firstChild).filter((i) => i.checked).map((i) => i.value) };
  };
  const vita = pipak([{ id: 'kimi', nev: 'Kimi' }, { id: 'deepseek', nev: 'DeepSeek' }, { id: 'glm5', nev: 'Ergo' }, { id: 'feldwebel', nev: 'Feldwebel' }, ...tobbi], f?.vitapartnerek);
  const utasit = pipak([...tobbi, { id: 'faber', nev: 'Faber (csak kívánság)' }], f?.utasithat);
  const oraMezo = mezo('Időpont', ora), napMezo = mezo('Nap', nap), ekkorMezo = mezo('Mikor', ekkor), cronMezo = mezo('Cron', cron, 'perc óra nap hónap hétnap, Budapest-idő; legsűrűbb 15 perc');
  const igazit = () => {
    const v = mikor.value;
    oraMezo.hidden = !['napi', 'hetkoznap', 'heti'].includes(v); napMezo.hidden = v !== 'heti';
    ekkorMezo.hidden = v !== 'ekkor'; cronMezo.hidden = v !== 'cron';
  };
  mikor.addEventListener('change', igazit); igazit();
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const indit = el('button', { class: 'gomb gomb-fo', type: 'submit' }, szerk ? 'Mentés' : 'Indítás');
  const urlap = el('form', { class: 'urlap' }, mezo('Név', nev), mezo('Feladat', feladat, 'Önállóan érthetően: mit nézzen, mikor szóljon, mit adjon vissza.'),
    mezo('Modell', modell, 'A tudásbázist csak Claude-modell olvashatja; a SiliconFlow-modellek nem kapják meg.'),
    mezo('Extra prompt (viselkedés, szerep)', extra, 'A szabályok után kerül a promptba: a szabályokat és a jogokat nem írhatja felül.'),
    mezo('Mikor fusson', mikor), oraMezo, napMezo, ekkorMezo, cronMezo, mezo('Szóljon', ertesites),
    mezo('Word-dokumentum', dokumentum, 'A jelentés Wordben is, szerkesztő-linkkel (a kabinban és a Telegramon).'),
    el('label', { class: 'pipa' }, kaszkad, ' Kaszkád — csak mérésre: a gyűjtés Haikuval, az írás a választott modellel'),
    el('div', { class: 'urlap-sor' }, mezo('Keret / futás ($)', keret), mezo('Havi keret ($)', havi)),
    el('fieldset', { class: 'urlap-mezo jogok' }, el('legend', {}, 'Megvitathatja velük (futás közben)'), vita.doboz, mezo('Legfeljebb ennyi kérdés futásonként', vitaMax)),
    el('fieldset', { class: 'urlap-mezo jogok' }, el('legend', {}, 'Feladatot adhat nekik'), utasit.doboz,
      el('small', { class: 'halk' }, 'Ügynöknek a saját keretéből; a Fabernek csak kívánság, amit te hagysz jóvá.')),
    el('div', { class: 'halk' }, 'Kifelé nem lép: levélből tervezet, naptárból javaslat lesz, amit te hagysz jóvá.'),
    hiba, el('div', { class: 'kartya-gombok' }, indit, el('button', { class: 'gomb', type: 'button', onclick: () => d.close() }, 'Mégse')));
  const d = el('dialog', { class: 'modal' },
    el('div', { class: 'modal-fej' }, el('b', {}, szerk ? `Szerkesztés · ${f.nev}` : 'Új feladat-ügynök'), el('button', { class: 'ikon-gomb', type: 'button', 'aria-label': 'Bezár', onclick: () => d.close() }, '✕')),
    el('div', { class: 'modal-test urlap-test' }, urlap));
  const utemezes = () => {
    const [h, m] = (ora.value || '07:00').split(':').map(Number);
    switch (mikor.value) {
      case 'marad': return null;
      case 'napi': return [`${m} ${h} * * *`, false];
      case 'hetkoznap': return [`${m} ${h} * * 1-5`, false];
      case 'heti': return [`${m} ${h} * * ${nap.value}`, false];
      case 'oranken': return ['0 * * * *', false];
      case 'ekkor': {
        const t = new Date(ekkor.value);
        if (Number.isNaN(t.getTime())) throw new Error('add meg, mikor fusson');
        return [`${t.getMinutes()} ${t.getHours()} ${t.getDate()} ${t.getMonth() + 1} *`, true];
      }
      case 'cron': return [cron.value.trim(), false];
      default: return ['', true];
    }
  };
  urlap.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    hiba.hidden = true; indit.disabled = true;
    try {
      const ut = utemezes();
      const body = { feladat: feladat.value.trim(), modell: modell.value, extra_prompt: extra.value.trim(), ertesites: ertesites.value,
        keret_usd: Number(keret.value), havi_keret_usd: Number(havi.value), vitapartnerek: vita.ertek(), utasithat: utasit.ertek(),
        vita_max: Number(vitaMax.value), dokumentum: dokumentum.value, kaszkad: kaszkad.checked };
      if (ut) { body.utemezes = ut[0]; body.egyszeri = ut[1]; }
      const j = szerk
        ? await api('/api/ui/ugynok/modosit', { method: 'POST', body: { id: f.id, uj_nev: nev.value.trim(), ...body } })
        : await api('/api/ui/ugynok', { method: 'POST', body: { nev: nev.value.trim(), ...body } });
      d.close();
      ertesit(j.uzenet || (szerk ? 'Mentve.' : 'Elindítottam.'));
      await frissit({ tortenet: szerk });
      if (!szerk) nezetValt({ tipus: 'ugynok', id: j.ugynok.id });
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
    } finally { indit.disabled = false; }
  });
  d.addEventListener('close', () => d.remove());
  document.body.append(d);
  d.showModal();
  setTimeout(() => (szerk ? feladat : nev).focus(), 30);
}

// ── MUNKAPAD ──────────────────────────────────────────────────
function munkapadRajzol() {
  const a = S.adat;
  if (!a) return;
  const jv = a.jovahagyas || { faber: [], draftok: [] };
  const db = jv.faber.length + jv.draftok.length;
  const kozos = a.kozos_feladatok || [];
  const futo = kozos.filter((f) => f.fajta === 'fut').length;
  // 11-30 (08/B): a fiók jelvénye a főkönyvet is számolja — bíbor: rád vár (jóváhagyás, egy feladat kérdése)
  const dbOssz = db + (a.fokonyv?.var || 0);
  const futoOssz = futo + (a.fokonyv?.dolgozik || 0);
  S.ref.padSzamlalo.hidden = !dbOssz && !futoOssz;
  S.ref.padSzamlalo.textContent = dbOssz || futoOssz;
  S.ref.padSzamlalo.className = `szamlalo${dbOssz ? ' sarga' : ''}`;
  S.ref.padSzamlalo.title = dbOssz ? 'rád vár (jóváhagyás vagy egy feladat kérdése)' : 'feladat fut';
  document.title = dbOssz ? `(${dbOssz}) Claus Bridge — kabin` : 'Claus Bridge — kabin';

  const jovahagyas = el('section', { class: 'blokk' },
    el('div', { class: 'szakasz-cim' }, el('span', {}, 'Jóváhagyásra vár'), db ? el('span', { class: 'szamlalo sarga' }, db) : null),
    db ? null : el('div', { class: 'ures' }, 'Nincs döntésre váró tétel.'),
    jv.faber.map((c) => el('div', { class: 'munkapad-kartya' }, faberKartya(c, { tomor: true }))),
    jv.draftok.map(draftKartya));

  const friss = (jv.faber_friss || []).length ? el('section', { class: 'blokk' },
    el('div', { class: 'szakasz-cim' }, 'Faber — legutóbb'),
    jv.faber_friss.map((c) => el('button', { class: 'esemeny', onclick: () => nezetValt({ tipus: 'ugynok', id: 'faber' }) },
      el('span', { class: 'jel' }, 'F'), el('span', {}, el('span', { class: 'cim' }, `#${c.id} ${c.kivansag}`), el('small', {}, c.repo || '')),
      el('span', { class: 'jobbra' }, faberAllapot(c), el('small', {}, relativ(c.frissitve)))))) : null;

  const kozosBlokk = el('section', { class: 'blokk' },
    el('div', { class: 'szakasz-cim' }, el('span', {}, 'Közös feladatok'),
      futo ? el('span', { class: 'szamlalo', title: 'ennyin dolgoznak most' }, futo) : null),
    kozos.length ? kozos.map(kozosFeladatSor)
      : el('div', { class: 'ures' }, 'Még nincs közös feladat. Mondd Clausnak: „add ki Kiminek, DeepSeeknek és Ergónak: …”'),
    kozos.length ? el('a', { class: 'halk tovabb-link', href: '/dashboard' }, 'Régebbiek: a régi műszerfal „AI feladatok” fülén') : null);

  // KÖZLÉSEK (a Kommandant, 11-30: „szeretném látni a dashboardon is”): a közlés-figyelő észlelt közlései — szám,
  // előrejelzésünk, eltérés, a saját Agora-közleményeink (hu, en) OG-képpel, és a rájuk linkelő tweet-tervezetek
  const kozlesek = (a.kozlesek || []).length ? el('section', { class: 'blokk' },
    el('div', { class: 'szakasz-cim' }, 'Közlések'),
    a.kozlesek.map(kozlesSor)) : null;

  const esemenyek = el('section', { class: 'blokk' }, el('div', { class: 'szakasz-cim' }, 'Friss események'),
    (a.esemenyek || []).length ? a.esemenyek.map(esemenySor) : el('div', { class: 'ures' }, 'Csend.'));

  const peldanyok = Object.entries(a.peldanyok || {});
  // a hiányzó blokk (null) kimarad — a replaceChildren különben „null” szöveget írna ki
  S.ref.munkapad.replaceChildren(...[jovahagyas,
    kezdemenyezesBlokk(a.kezdemenyezes, { el, api, ertesit, frissit, relativ }), fokonyvBlokk(a.fokonyv), kozosBlokk, friss, kozlesek, esemenyek, koltesBlokk(a.llm_kapu), kasszaBlokk(a.kassza), tanuloBlokk(a.tanulo),
    csatornakBlokk(a.csatornak),
    peldanyok.length ? el('section', { class: 'blokk' }, el('div', { class: 'szakasz-cim' }, 'Claude-példányok'),
      peldanyok.map(([nev, p]) => el('div', { class: 'jelenlet-sor' }, el('span', {}, nev),
        el('span', { title: p.last_activity_source || '' }, relativ(p.last_seen))))) : null].filter(Boolean));
  fokonyvLinkNyit();
}

// ── FELADAT-FŐKÖNYV (11-30, Opus-prompt 08/B) ──────────────────
// Egy sor = egy feladat: a cím, az állapot (dolgozik / rád vár / kész / leállítva), a költés; kattintásra a kártya.
// A „Válasz” a feladathoz megy (mint a Telegram-válasz: a feladat folytatódik), a „Leállít” csak ezt az egyet állítja le.
const FK_FAJTA = { dolgozik: 'fut', rad_var: 'var', kesz: 'kesz', leallitva: 'semleges' };
const FK_NYITOTT = new Set();

function fokonyvBlokk(fk) {
  const lista = fk?.feladatok || [];
  const nyitott = lista.filter((f) => f.allapot === 'rad_var' || f.allapot === 'dolgozik');
  const lezart = lista.filter((f) => f.allapot !== 'rad_var' && f.allapot !== 'dolgozik').slice(0, 8);
  return el('section', { class: 'blokk fk-blokk' },
    el('div', { class: 'szakasz-cim' }, el('span', {}, 'Feladatok'),
      fk?.var ? el('span', { class: 'szamlalo sarga', title: 'rád vár' }, fk.var) : null,
      fk?.dolgozik ? el('span', { class: 'szamlalo fut', title: 'dolgozik' }, fk.dolgozik) : null),
    fk?.hiba ? el('div', { class: 'kartya-hiba' }, fk.hiba) : null,
    lista.length ? null : el('div', { class: 'ures' }, 'Nincs feladat. Ami több lépéses (kutatás, összevetés, várakozás), abból Claus maga csinál feladatot.'),
    nyitott.map(fokonyvSor),
    lezart.length ? el('details', { class: 'fk-lezart', open: !nyitott.length || lezart.some((f) => FK_NYITOTT.has(f.id)) ? true : null },
      el('summary', {}, `Lezárt (${lezart.length})`), lezart.map(fokonyvSor)) : null,
    fk?.tarolas === 'memoria' ? el('div', { class: 'halk fk-tar' }, 'A főkönyv most memóriában van (nincs Postgres): újraindulásig él.') : null);
}

function fokonyvSor(f) {
  const nyitva = FK_NYITOTT.has(f.id);
  const al = [f.jel, f.tipus !== 'munka' ? f.tipus_nev : null, `$${Number(f.koltes?.osszes_usd || 0).toFixed(2)}`,
    f.varakozas ? `vár: ${f.varakozas.szoveg}` : null].filter(Boolean).join(' · ');
  const sor = el('button', { class: `esemeny fk-sor ${f.allapot}`, 'aria-expanded': String(nyitva), 'data-fk': String(f.id),
    title: nyitva ? 'Becsukom' : 'Megnyitom: a lépések, a feltétel, a kérdés, az eredmény',
    onclick: () => { if (FK_NYITOTT.has(f.id)) FK_NYITOTT.delete(f.id); else FK_NYITOTT.add(f.id); munkapadRajzol(); } },
    el('span', { class: 'jel' }, f.allapot === 'rad_var' ? '!' : f.allapot === 'dolgozik' ? '⋯' : f.allapot === 'kesz' ? '✓' : '■'),
    el('span', {}, el('span', { class: 'cim' }, f.cim), el('small', {}, al),
      el('span', { class: 'megnyit' }, f.allapot === 'rad_var' ? 'Rád vár — megnézem ›' : f.allapot === 'kesz' ? 'Megnyitom az eredményt ›' : 'Megnézem, hol tart ›')),
    el('span', { class: 'jobbra' }, allapotChip(f.allapot_nev, FK_FAJTA[f.allapot] || 'semleges'), el('small', {}, relativ(f.frissitve))));
  return nyitva ? el('div', { class: 'fk-csoport' }, sor, fokonyvKartya(f)) : sor;
}

function fokonyvKartya(f) {
  const nyitott = f.allapot === 'rad_var' || f.allapot === 'dolgozik';
  const k = f.koltes || {};
  const reszek = [
    f.kerdes ? el('div', { class: `fk-kerdes${f.allapot === 'rad_var' ? ' var' : ''}` },
      el('b', {}, f.kerdes.fajta === 'koltes' ? 'Bejelentkezés: ' : f.allapot === 'rad_var' ? 'Rád vár: ' : 'Kérdés: '),
      el('span', { html: md(f.kerdes.szoveg || '') })) : null,
    f.cel ? el('div', { class: 'fk-cel' }, f.cel) : null,
    f.feltetel ? el('div', { class: 'fk-feltetel' }, el('span', { class: 'halk' }, 'Kész, ha: '), f.feltetel) : null,
    f.terv?.length ? el('ol', { class: 'fk-terv' }, f.terv.map((t) => el('li', { class: t.kesz ? 'kesz' : '' }, t.szoveg))) : null,
    // 11-30: a Coordinator ügyének résztvevői — a belső út ide tartozik, nem a zárójelentésbe
    f.resztvevok?.length ? el('div', { class: 'fk-kifele' }, f.resztvevok.map((x) => el('div', { class: 'fk-kifele-sor' },
      `${x.nev}: `, el('b', {}, x.allapot_nev || x.allapot), x.eredmeny_rovid ? el('small', {}, x.eredmeny_rovid) : null))) : null,
    f.kifele?.length ? el('div', { class: 'fk-kifele' }, f.kifele.map((x) => el('div', { class: `fk-kifele-sor ${x.allapot}` },
      `${x.muvelet_nev}${x.cimzett ? ` → ${x.cimzett}` : ''}: `, el('b', {}, x.allapot_nev),
      x.draft_id && x.allapot === 'javaslat' ? el('span', { class: 'halk' }, ` (munkapad #${x.draft_id})`) : null,
      x.indok ? el('small', {}, x.indok) : null))) : null,
    f.eredmeny ? el('div', { class: 'fk-eredmeny', html: md(f.eredmeny) }) : null,
    f.lepesek?.length ? el('details', { class: 'fk-lepesek' }, el('summary', {}, `Lépések (${f.lepesszam} modell-lépés)`),
      el('ul', {}, f.lepesek.slice().reverse().map((l) => el('li', { class: l.fajta || '' }, el('small', {}, relativ(l.ido)), ' ', l.mi,
        l.usd ? el('small', {}, ` · $${Number(l.usd).toFixed(2)}`) : null)))) : null,
    el('div', { class: 'fk-koltes halk' }, `Költés: $${Number(k.osszes_usd || 0).toFixed(2)}`
      + (k.kuszob_usd ? ` · a legutóbbi üzeneted óta $${Number(k.ota_usd || 0).toFixed(2)} / $${Number(k.kuszob_usd).toFixed(2)} (utána bejelentkezik)` : '')),
    f.ablak ? el('button', { class: 'gomb gomb-kicsi', onclick: () => nezetValt({ tipus: 'ugynok', id: f.ablak }) }, 'Az ügynök ablaka ›') : null,
  ];
  const kartya = el('div', { class: `fk-kartya${f.allapot === 'rad_var' ? ' var' : ''}` }, reszek);
  if (f.tipus === 'ugynok_futas') return kartya;
  kartya.append(feladatValaszUrlap(f.id, { leallit: nyitott, cimke: f.allapot === 'rad_var' ? 'Válasz' : 'Válasz' }));
  return kartya;
}

// A „Válasz” űrlap (a munkapad kártyáján és a beszélgetés feladat-üzenete alatt): a szöveg a feladathoz megy
function feladatValaszUrlap(id, { leallit = false, cimke = 'Válasz' } = {}) {
  const ta = el('textarea', { class: 'fk-valasz', rows: '2', placeholder: 'Válasz a feladatnak… („igen”, „nem”, vagy amit tegyen)', 'aria-label': `Válasz a #F${id} feladatnak` });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const kuld = el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'submit', disabled: true }, cimke);
  ta.addEventListener('input', () => { kuld.disabled = !ta.value.trim(); });
  const urlap = el('form', { class: 'fk-urlap', onsubmit: async (ev) => {
    ev.preventDefault();
    kuld.disabled = true;
    try {
      const j = await api('/api/ui/fokonyv/valasz', { method: 'POST', body: { id, szoveg: ta.value } });
      ertesit(j.uzenet || 'Megkaptam.');
      ta.value = '';
      await frissit({ tortenet: true });
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.textContent = e.adat?.error || e.message; hiba.hidden = false; kuld.disabled = false;
    }
  } }, ta, hiba, el('div', { class: 'kartya-gombok' }, kuld,
    leallit ? el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Csak ezt a feladatot: a már elindult kifelé ható lépés befejeződik, új nem indul',
      onclick: async (ev) => {
        if (!window.confirm(`Leállítsam a #F${id} feladatot?`)) return;
        ev.currentTarget.disabled = true;
        try {
          const j = await api('/api/ui/fokonyv/leallit', { method: 'POST', body: { id } });
          ertesit(j.uzenet || 'Leállítva.');
          await frissit({});
        } catch (e) { if (!(e instanceof Hiba401)) ertesit(e.adat?.error || e.message, true); }
      } }, 'Leállít') : null));
  return urlap;
}

// a beszélgetésben a feladat üzenete alatt: „Válasz a feladatnak” — kattintásra a kis űrlap
function feladatValaszGomb(id, fajta) {
  const hely = el('div', { class: 'fk-uzenet-valasz' });
  const gomb = el('button', { class: `gomb gomb-kicsi${fajta === 'kerdes' || fajta === 'koltes' || fajta === 'kifele' ? ' gomb-fo' : ''}`, type: 'button',
    title: `A válasz a #F${id} feladathoz megy, nem a fő beszélgetéshez`,
    onclick: () => { hely.replaceChildren(feladatValaszUrlap(id)); hely.querySelector('textarea')?.focus(); } }, 'Válasz a feladatnak');
  hely.append(gomb);
  return hely;
}

// a feladat linkje (`?nezet=feladatok&feladat=12`): a munkapadon nyitva, a képernyőn
function fokonyvLinkNyit() {
  const id = Number(olvas('kabin.fk_nyit', 0));
  if (!id) return;
  try { localStorage.removeItem('kabin.fk_nyit'); } catch { /* privát mód */ }
  if (!FK_NYITOTT.has(id)) { FK_NYITOTT.add(id); munkapadRajzol(); }
  fiokNyit('jobb');
  setTimeout(() => S.ref.munkapad.querySelector(`[data-fk="${id}"]`)?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 60);
}

// TWEET-TERVEZET (2026-11-23): a teljes szöveg és az X szerinti karakterszám — a Jóváhagyom KIPOSZTOLJA (nyilvános,
// visszavonhatatlan), ezért még egy megerősítést kér; az Elvetem nem posztol.
function tweetKartya(d) {
  const sor = el('div', { class: 'kartya-gombok' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: !d.hiba }, d.hiba ? `Előző próba: ${d.hiba}` : '');
  // 12-11 (Faber #39): a közlés kétnyelvű pár — egy jóváhagyás a párját is kiposztolja (a US CPI-nél a kettő egy óra
  // különbséggel ment ki, és ismétlésnek látszott)
  const PAR_SZOVEG = 'A kétnyelvű párja is vele megy ki (egy jóváhagyás, két poszt).';
  const dont = async (dontes) => {
    if (dontes === 'approve' && !window.confirm(`Kiposztoljam az X-re?\n\n${d.szoveg}${d.par ? `\n\n${PAR_SZOVEG}` : ''}`)) return;
    sor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/draft/dont', { method: 'POST', body: { id: d.id, dontes } });
      const r = j.eredmeny || {};
      ertesit(dontes === 'reject' ? 'Elvetve — nem ment ki.' : (r.urlek || []).length > 1 ? `Kiment a pár: ${r.urlek.join(' · ')}`
        : r.url ? `Kiment: ${r.url}` : 'Kész.');
      await frissit({});
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      sor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => dont('approve') }, 'Jóváhagyom — kiposztolom'),
    el('button', { class: 'gomb gomb-kicsi', onclick: () => dont('reject') }, 'Elvetem'));
  // 11-30: a közlés-figyelő tervezete „a Feldwebel tervezete” felirattal ment ki — a Kommandant a Feldwebelt hitte szerzőnek
  const FORRAS_NEV = { feldwebel: 'a Feldwebel tervezete', 'kozles-figyelo': 'a közlés-figyelő tervezete' };
  const forras = d.forras?.startsWith('ügynök') ? `${d.forras.slice(8)} ügynök tervezete`
    : (FORRAS_NEV[d.forras] || (d.forras ? `${d.forras} — tervezet` : 'a Feldwebel tervezete'));
  const tul = d.karakter > d.max;
  // 11-30: a link előnézete — a saját Agora-közleményünk OG-kártyája, ahogy az X is mutatja
  const elonezet = d.og_kep ? el('a', { href: d.link, target: '_blank', rel: 'noopener', class: 'og-elonezet', title: d.link },
    el('img', { src: d.og_kep, alt: 'a link előnézete (OG-kártya)', loading: 'lazy' })) : null;
  return el('div', { class: 'draft' }, el('b', {}, '🐦 X/Twitter-poszt'),
    el('small', {}, `${forras} · ${d.karakter}/${d.max} karakter${tul ? ' — TÚL HOSSZÚ' : ''}${d.par ? ' · kétnyelvű pár: a párjával együtt megy ki' : ''}`),
    el('div', { class: 'tweet-szoveg' }, d.szoveg), elonezet, sor, hiba);
}

// 🐗 HOG (2026-11-23, hog.py): az oldal címe + a kártya-főcím, a tweet-szöveg karakterszámmal és a mód; az elemzés és
// a tényvonalak összecsukva. A Jóváhagyom KÉT nyilvános lépés: előbb az ÁLLANDÓ oldal (hog_publish), aztán a tweet —
// ezért megerősítést kér. Az Elvetem semmit nem tesz ki. Ha az oldal már él (a tweet bukott), azt is mutatja, és a
// „Válasz a telefonról” linket (x.com/intent: a Kommandant a saját fiókjából posztol).
function hogKartya(d) {
  const h = d.hog || {};
  const sor = el('div', { class: 'kartya-gombok' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: !d.hiba }, d.hiba ? `Előző próba: ${d.hiba}` : '');
  const kint = !!h.oldal_url;
  const modSzoveg = { valasz: `VÁLASZ erre: ${h.cel_url}`, idezet: `IDÉZET erre: ${h.cel_url}`,
    sajat: 'SAJÁT POSZT — az eredeti poszt linkje nincs meg (küldd el a Feldwebelnek, és válasz lesz belőle)' }[h.mod] || h.mod;
  const modNev = h.mod === 'valasz' ? 'válasz' : h.mod === 'idezet' ? 'idézet' : 'saját poszt';
  const dont = async (dontes) => {
    const kerdes = kint ? `Újra próbáljam a tweetet?\n\nAz oldal már él: ${h.oldal_url}`
      : `Kiteszem az ÁLLANDÓ, nyilvános oldalt, és kiposztolom (${modNev})?\n\n«${h.cim}»\n\n${h.komment}`;
    if (dontes === 'approve' && !window.confirm(kerdes)) return;
    sor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/draft/dont', { method: 'POST', body: { id: d.id, dontes } });
      const r = j.eredmeny || {};
      let uz = r.error || 'Kész.';
      if (dontes === 'reject') uz = r.uzenet || 'Elvetve — semmi nem ment ki.';
      else if (r.tweet_url) uz = `Kiment: ${r.tweet_url} · oldal: ${r.oldal_url}`;
      else if (r.oldal_url) uz = `Az oldal él: ${r.oldal_url} — a tweet nem ment ki`;
      ertesit(uz, !!r.error);
      await frissit({});
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      sor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => dont('approve') },
    kint ? 'Tweet újra' : 'Jóváhagyom — kiposztolom'),
  el('button', { class: 'gomb gomb-kicsi', onclick: () => dont('reject') }, kint ? 'Lezárom' : 'Elvetem'));
  const hs = h.hossz || {};
  const intent = h.intent || {};
  const telefon = intent[h.mod] || intent.valasz || intent.sajat || intent.idezet;
  const cs = h.csomag || {};
  const koltes = Number(h.koltes_usd || 0).toFixed(3);
  return el('div', { class: 'draft hog' },
    el('b', {}, '🐗 HOG'),
    el('small', {}, `${modSzoveg} · Sonnet $${koltes} · ${cs.articles ?? '?'} tudósítás, ${cs.regions ?? '?'} régió`),
    el('div', { class: 'hog-cim' }, h.cim),
    h.fejlec ? el('div', { class: 'hog-fejlec' }, h.fejlec) : null,
    el('small', {}, h.mod === 'valasz'
      ? `Válasz (${hs.komment}/${hs.max}, link nélkül, a kártyaképpel; a link 2–3 perc múlva a válaszod alá)`
      : `Tweet (${hs.idezet}/${hs.max}, a linkkel — a link a kártya)`),
    el('div', { class: 'tweet-szoveg' }, h.mod === 'valasz' ? h.komment : h.idezet),
    h.komment_hu ? el('small', { class: 'hog-hu' }, `Magyarul: ${h.komment_hu}`) : null,
    h.megjegyzes ? el('small', { class: 'hog-hu' }, h.megjegyzes) : null,
    el('details', {}, el('summary', {}, `Elemzés és ${(h.tenyek || []).length} tényvonal (${h.lang})`),
      el('div', { class: 'tweet-szoveg' }, h.elemzes),
      el('ol', { class: 'hog-tenyek' }, (h.tenyek || []).map((t) => el('li', {}, t))),
      h.mod === 'valasz' ? el('div', {}, el('small', {}, `Idézet-változat (ha a válasz nem megy): ${h.idezet}`)) : null),
    kint ? el('div', {}, el('small', {}, 'Az oldal ÉL: '),
      el('a', { href: h.oldal_url, target: '_blank', rel: 'noopener' }, h.oldal_url)) : null,
    telefon ? el('div', {}, el('a', { href: telefon, target: '_blank', rel: 'noopener' }, '📱 Válasz a telefonról')) : null,
    sor, hiba);
}

function kozlesSor(k) {
  const tervek = (k.tervezetek || []).map((t) => `#${t.draft_id} (${t.nyelv})`).join(', ');
  return el('div', { class: 'kozles-sor' },
    el('div', {}, el('b', {}, `${k.cim}: ${k.ertek}`), el('small', { class: 'halk' }, ` · ${relativ(k.eszleles)}${k.keses ? ` (${k.keses})` : ''}`)),
    k.elorejelzes ? el('div', { class: 'halk' }, `előrejelzésünk ${k.elorejelzes}`) : null,
    k.elteres ? el('div', { class: 'halk' }, k.elteres) : null,
    (k.agora || []).length ? el('div', { class: 'kozles-agora' }, k.agora.map((g) =>
      el('a', { href: g.link, target: '_blank', rel: 'noopener', class: 'og-elonezet kicsi', title: `Agora-közlemény (${g.nyelv})` },
        g.og_kep ? el('img', { src: g.og_kep, alt: `Agora-közlemény (${g.nyelv})`, loading: 'lazy' }) : `Agora (${g.nyelv}) ↗`,
        el('span', { class: 'nyelv-cimke' }, g.nyelv)))) : null,
    k.agora_hiba ? el('div', { class: 'hiba' }, `⚠ Agora: ${k.agora_hiba}`) : null,
    tervek ? el('div', { class: 'halk' }, `tweet-tervezet: ${tervek}`) : null);
}

function draftKartya(d) {
  if (d.fajta === 'signal' && d.signal) return signalKartya(d);
  if (d.fajta === 'kapu') return kapuKartya(d);
  if (d.fajta === 'tweet') return tweetKartya(d);
  if (d.fajta === 'hog') return hogKartya(d);
  const sor = el('div', { class: 'kartya-gombok' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const dont = async (dontes) => {
    sor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/draft/dont', { method: 'POST', body: { id: d.id, dontes } });
      const r = j.eredmeny || {};
      ertesit(dontes === 'reject' ? 'Elvetve.' : r.calendar_created ? 'Jóváhagyva — a naptáresemény létrejött.' : 'Jóváhagyva.');
      await frissit({});
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      sor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => dont('approve') }, 'Jóváhagyom'),
    el('button', { class: 'gomb gomb-kicsi', onclick: () => dont('reject') }, 'Elvetem'));
  return el('div', { class: 'draft' }, el('b', {}, `${d.fajta === 'calendar' ? '📅' : '⏰'} ${d.cim}`),
    el('small', {}, [d.mikor ? `${d.mikor} · ` : '', d.forras?.startsWith('ügynök') ? `${d.forras.slice(8)} ügynök javaslata`
      : d.forras === 'irattar' ? 'az irattár javaslata — lejárat egy iratodban'
        : d.forras === 'ful' ? 'a Fül javaslata — elhangzott egy felvett megbeszélésen' : 'e-mailből kinyert javaslat']),
    d.reszlet ? el('div', { class: 'halk', style: 'margin-top:4px' }, d.reszlet) : null,
    d.felvetel_id ? el('button', { class: 'gomb gomb-kicsi', type: 'button', style: 'margin-top:6px',
      title: 'A felvétel átirata, ahol elhangzott', onclick: () => nezetValt({ tipus: 'ful', id: String(d.felvetel_id) }) },
    `A felvétel (#H${d.felvetel_id})`) : null, sor, hiba);
}

// ── SIGNAL MÁSNAK (2026-12-02, signal_kuld.py) ─────────────────
// A tervezet: kinek (a gép kereste ki a névjegyeid közül: név + a szám utolsó 2 jegye; csoportnál név + tagszám), a
// teljes szöveg. Egy találat: Jóváhagyom; több: jelöltenként egy gomb (a gomb maga a döntés); nulla: csak Elvetem.
function signalKartya(d) {
  const s = d.signal;
  const sor = el('div', { class: 'kartya-gombok' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: !s.hiba }, s.hiba ? `Előző próba: ${s.hiba}` : '');
  const dont = async (dontes, jelolt) => {
    sor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/signal/dont', { method: 'POST', body: { id: d.id, dontes, jelolt } });
      ertesit(j.uzenet || (dontes === 'reject' ? 'Elvetve.' : 'Jóváhagyva.'));
      await frissit({});
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      sor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  if (s.feloldas === 'tobb') {
    s.jeloltek.forEach((j) => sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => dont('approve', j.sorszam) },
      `Küldés → ${j.cimke}`)));
  } else if (s.feloldas !== 'nincs') {
    sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => dont('approve') }, 'Jóváhagyom — elküldöm'));
  }
  sor.append(el('button', { class: 'gomb gomb-kicsi', onclick: () => dont('reject') }, 'Elvetem'));
  return el('div', { class: 'draft kapu' },
    el('div', { class: 'kapu-fej' }, el('b', {}, `${s.csoport ? '👥' : '📨'} Signal · ${s.cimzett_sor}`), allapotChip('rád vár', 'var')),
    el('small', {}, [s.ugynok ? `${s.ugynok} tervezete` : 'tervezet', d.ido ? ` · ${relativ(d.ido)}` : ''].join('')),
    el('div', { class: 'kapu-kerdes' }, `«${s.szoveg}»`),
    el('div', { class: 'halk kapu-ok' }, [s.allapot_szoveg, s.csoport_jegyzet].filter(Boolean).join(' ')),
    sor, hiba);
}

// ── BIZALMI KAPU (2026-11-29, bizalom.py) ─────────────────────
// A kapu javaslata a munkapadon: a PONTOS művelet (kinek, mit), a kérdés, és miért kérdez. A Jóváhagyom a tárolt
// argumentumokat futtatja, egyszer; az Elvetem semmit. Bíbor keret: a Te döntésedre vár.
function kapuKartya(d) {
  const sor = el('div', { class: 'kartya-gombok' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: !d.hiba }, d.hiba ? `Előző próba: ${d.hiba}` : '');
  const dont = async (dontes) => {
    sor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/draft/dont', { method: 'POST', body: { id: d.id, dontes } });
      const r = j.eredmeny || {};
      ertesit(dontes === 'reject' ? 'Elvetve — nem futott le.' : `Megtörtént: ${d.muvelet_nev}.${r.ajanlat ? ` ${r.ajanlat}` : ''}`);
      await frissit({});
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      sor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', onclick: () => dont('approve') }, 'Jóváhagyom'),
    el('button', { class: 'gomb gomb-kicsi', onclick: () => dont('reject') }, 'Elvetem'));
  const kinek = (d.cimzettek || []).join(', ');
  return el('div', { class: 'draft kapu' },
    el('div', { class: 'kapu-fej' }, el('b', {}, `🛡 ${d.muvelet_nev}${kinek ? ` → ${kinek}` : ''}`), allapotChip('rád vár', 'var')),
    el('small', {}, [d.hatter ? 'háttérmunka javaslata' : 'Claus kérdezi', d.ido ? ` · ${relativ(d.ido)}` : ''].join('')),
    el('div', { class: 'kapu-kerdes' }, d.kerdes || d.cim),
    d.ok ? el('div', { class: 'halk kapu-ok' }, `Miért kérdez: ${d.ok}`) : null,
    d.kivonat ? el('details', { class: 'kapu-reszlet' }, el('summary', {}, 'A pontos művelet'), el('code', {}, d.kivonat)) : null,
    sor, hiba);
}

// „MIT TETTEM”: minden kifelé ható lépés — mit, kinek, mikor, és a Te szavad, amiért megtörtént („mert ezt mondtad”);
// a kör ára. Árnyékban (a kapu még nem dönt) mellette: mit döntött volna. A bizonytalan lépést ellenőrizd.
const UT_NEV = { osztaly: 'olvasás / tervezet', szabaly: 'a szabályod', igen: 'a „igen”-ed', biro: 'a szavad (a bíró szerint)',
  biro_szabaly: 'a szabályod (a bíró szerint)', allando: 'az állandó utasításod', beallitas: 'a beállításod', kabin: 'a kabin gombja',
  cimzett: 'a címzett nincs a szavadban', hatter: 'háttérmunka, nincs szabály', valtozott: 'eltér attól, amire igent mondtál',
  biro_hiba: 'a bíró nem felelt', forras_hiba: 'a bíró forrása nem a Te szavad', nincs_szo: 'nincs mai szavad', kapu_hiba: 'a kapu hibája' };
const DONTES_NEV = { fut: 'lefuttatta volna', kerdez: 'megkérdezett volna', elutasit: 'nem futtatta volna' };

function penzSzoveg(t) {
  const r = [];
  if (t.kor_usd) r.push(`a kör ára $${Number(t.kor_usd).toFixed(3)}`);
  if (t.biro_usd) r.push(`a bíróé $${Number(t.biro_usd).toFixed(4)}`);
  return r.join(' · ');
}

function mitTettemSor(t) {
  const allapot = t.allapot === 'bizonytalan' ? allapotChip('bizonytalan', 'hiba') : t.allapot === 'hiba'
    ? allapotChip('nem sikerült', 'hiba') : t.allapot === 'fut' ? allapotChip('fut', 'fut') : allapotChip('megtörtént', 'kesz');
  const kinek = (t.cimzettek || []).join(', ');
  const nodes = [el('div', { class: 'mt-fej' }, el('b', {}, t.muvelet_nev || t.muvelet), kinek ? el('span', { class: 'mt-kinek' }, `→ ${kinek}`) : null,
    el('span', { class: 'mt-ido', title: t.ido || '' }, relativ(t.ido)), allapot)];
  if (t.idezet) nodes.push(el('div', { class: 'mt-idezet' }, el('span', { class: 'halk' }, 'Mert ezt mondtad: '), `„${t.idezet}”`));
  else if (!t.arnyek) nodes.push(el('div', { class: 'halk' }, `Amiért: ${UT_NEV[t.ut] || t.ut || '?'}`));
  if (t.arnyek) {
    const mas = t.dontes !== 'fut';
    // az indok mondja meg, miért; a bíró útjának neve csak a lefuttatottnál kell (mi fedte)
    const miert = t.indok || (UT_NEV[t.ut] || t.ut || '');
    nodes.push(el('div', { class: `mt-arnyek${mas ? ' mas' : ''}` },
      el('b', {}, 'Árnyék — a kapu '), `${DONTES_NEV[t.dontes] || t.dontes}`, miert ? `: ${miert}` : ''));
  }
  if (t.allapot === 'bizonytalan') {
    const hol = /^send_|email/.test(t.muvelet || '') ? ' (levélnél: az Elküldött mappa)' : '';
    nodes.push(el('div', { class: 'mt-bizonytalan' }, `Megszakadt végrehajtás — nem tudom, megtörtént-e. Magamtól nem ismétlem: ellenőrizd${hol}.`,
      t.hiba ? el('div', { class: 'halk' }, t.hiba) : null));
  }
  const penz = penzSzoveg(t);
  if (penz) nodes.push(el('div', { class: 'halk mt-penz' }, penz));
  return el('article', { class: `mt-sor${t.allapot === 'bizonytalan' ? ' bizonytalan' : ''}` }, nodes);
}

function mitTettemRajzol(m) {
  const fej = el('div', { class: 'mt-bevezeto' },
    m.mod === 'arnyek' ? [el('b', {}, 'A bizalmi kapu árnyékban fut. '), 'Minden úgy történt, mint eddig; mellette látod, mit döntött volna. ',
      m.arnyek_kerdezett ? el('span', { class: 'mt-szam' }, `${m.arnyek_kerdezett} lépésnél kérdezett volna.`) : 'Eddig mindent lefuttatott volna.']
      : m.mod === 'el' ? [el('b', {}, 'A bizalmi kapu éles. '), 'Kifelé csak az ment, amit a szavad, a szabályod vagy az állandó utasításod fedett.']
        : [el('b', {}, 'A bizalmi kapu ki van kapcsolva. '), 'Ítélet nincs; a lépések a régi úton futnak.'],
    el('div', { class: 'halk' }, `Az utolsó ${m.nap} nap · a bíró: ${m.biro_modell}${m.bizonytalan ? ` · ${m.bizonytalan} bizonytalan lépés` : ''}`));
  const sorok = (m.tetelek || []).map(mitTettemSor);
  S.ref.atirat.replaceChildren(el('div', { class: 'mt-lap' }, fej,
    sorok.length ? sorok : el('div', { class: 'atirat-ures' }, el('b', {}, 'Még nincs kifelé ható lépés a naplóban.'),
      'Ami ide kerül: levél, fájlküldés, naptárbejegyzés, poszt, belépés — és mindegyik mellett a szavad.')));
}

// ── ELJÁRÁSOK (11-29, Opus-prompt 04) ─────────────────────────
// A lista: a jóváhagyásra váró felfedezett eljárások (bíbor kártya), a megtanult eljárások (az elavult bíbor jellel) és az
// útmutatók (a mérés szerint kimaradtak jelölve). Kattintásra a törzs: a megtanult szerkeszthető (a mentésed zárolja
// Claus elől), az előző verzió visszaállítható, törölhető; az útmutató csak olvasható; a jelöltet jóváhagyod vagy elveted.
const ejNezet = (id) => nezetValt({ tipus: 'eljarasok', id });
const ejIdo = (t) => (t ? relativ(new Date(t * 1000).toISOString()) : '—');

function eljarasokRajzol(m) {
  const lap = el('div', { class: 'mt-lap ej-lap' });
  const tanultak = m.tanultak || [];
  const ut = m.utmutatok || [];
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'A Bridge két helyről tudja, hogyan kell: kézzel írt útmutatókból és a saját feljegyzéseiből. '),
    'A modell csak a nevüket látja; a törzset akkor olvassa be, amikor a feladat illik rá. A feljegyzés útmutatás, nem engedély.',
    el('div', { class: 'halk' }, `${tanultak.length} megtanult · ${ut.filter((u) => !u.kimaradt).length} útmutató él · `
      + `${ut.filter((u) => u.kimaradt).length} útmutató kimaradt (a mérés szerint nem javított)`)));
  const jel = m.jeloltek || [];
  if (jel.length) {
    lap.append(el('h3', { class: 'szef-cim ej-var-cim' }, `Jóváhagyásra vár (${jel.length})`),
      el('div', { class: 'ej-jeloltek' }, jel.map((j) => el('div', { class: 'ej-jelolt' },
        el('div', { class: 'ej-jelolt-fej' }, el('b', {}, j.nev), el('span', { class: 'halk' }, `${j.gyakorisag} körben, ${Math.round((j.atlag_siker || 0) * 100)}% sikerrel`)),
        el('div', {}, j.leiras),
        el('div', { class: 'ej-eszkozsor' }, (j.eszkozsor || []).map((e) => el('span', { class: 'chip' }, e))),
        el('div', { class: 'gomb-sor' },
          el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => ejNezet(j.id) }, 'Megnézem és döntök →'))))));
  }
  const tanultSorok = tanultak.map((e) => el('button', { class: `ej-sor${e.elavult ? ' elavult' : ''}`, type: 'button', onclick: () => ejNezet(e.nev) },
    el('div', { class: 'szef-nev' }, el('b', {}, e.nev), el('span', { class: 'halk' }, e.leiras)),
    e.elavult ? el('span', { class: 'chip ej-elavult', title: 'egymás után többször nem sikerült: javítsd vagy állítsd vissza' }, 'elavult') : null,
    e.kommandant_szerkesztette ? el('span', { class: 'chip', title: 'a te szerkesztésed: Claus nem írja felül' }, 'a tiéd') : null,
    el('span', { class: 'halk' }, `${e.hasznalat}× · ${ejIdo(e.hasznalva || e.modositva)}`)));
  lap.append(el('h3', { class: 'szef-cim' }, 'Megtanult eljárások'),
    tanultSorok.length ? el('div', { class: 'szef-lista' }, tanultSorok)
      : el('div', { class: 'ures' }, 'Még nincs. Claus egy többlépéses, kerülőutas feladat után maga jegyez fel egyet.'));
  const utSor = (u) => el('button', { class: `ej-sor${u.kimaradt ? ' kimaradt' : ''}`, type: 'button', onclick: () => ejNezet(u.nev) },
    el('div', { class: 'szef-nev' }, el('b', {}, u.nev), el('span', { class: 'halk' }, u.leiras)),
    u.kimaradt ? el('span', { class: 'chip', title: u.kimaradt }, 'kimaradt') : null);
  const elo = ut.filter((u) => !u.kimaradt);
  const ki = ut.filter((u) => u.kimaradt);
  lap.append(el('h3', { class: 'szef-cim' }, 'Útmutatók'),
    elo.length ? el('div', { class: 'szef-lista' }, elo.map(utSor)) : el('div', { class: 'ures' }, 'Nincs élő útmutató.'));
  if (ki.length) lap.append(el('details', { class: 'ej-kimaradt' }, el('summary', { class: 'szef-cim' }, `Kimaradt útmutatók (${ki.length}) — a mérésen nem javítottak, a modell nem látja őket`),
    el('div', { class: 'szef-lista' }, ki.map(utSor))));
  skillMuveletek(lap, SKILL_H());       // 12-02: napló + visszavonás, archívum + visszahozás, telepítés linkről
  S.ref.atirat.replaceChildren(lap);
}

const SKILL_H = () => ({ el, api, ertesit, relativ, hibaKezel, ujra: () => tortenetBetolt().catch(hibaKezel) });

function eljarasReszletRajzol(d) {
  const lap = el('div', { class: 'mt-lap ej-lap' });
  lap.append(el('div', { class: 'gomb-sor ej-vissza' }, el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => ejNezet(null) }, '← Vissza a listához')));
  if (d.hiba) { lap.append(el('div', { class: 'ures' }, d.hiba)); S.ref.atirat.replaceChildren(lap); return; }
  if (d.fajta === 'utmutato') {
    lap.append(el('div', { class: 'mt-bevezeto' }, el('b', {}, `${d.nev} — útmutató. `), d.leiras,
      d.kimaradt ? el('div', { class: 'ej-figyel' }, el('b', {}, 'Kimaradt: '), d.kimaradt) : el('div', { class: 'halk' }, 'Kézzel írt, a repóban él: itt csak olvasható.')),
    el('pre', { class: 'ej-torzs' }, d.torzs || ''));
    skillReszlet(lap, d, SKILL_H());     // 12-02: zár, kitűzés (a kurátor elől), napló
    S.ref.atirat.replaceChildren(lap);
    return;
  }
  const jelolt = d.fajta === 'jelolt';
  if (S.ejCim?.id !== S.nezet.id || S.ejCim?.nev !== d.nev) { S.ejCim = { id: S.nezet.id, nev: d.nev }; fejlecRajzol(); }
  const leiras = el('input', { name: 'leiras', maxlength: '200', value: d.leiras || '' });
  const nevMezo = el('input', { name: 'nev', maxlength: '60', value: d.nev || '', readonly: !jelolt, spellcheck: 'false' });
  const torzs = el('textarea', { name: 'torzs', rows: '16', spellcheck: 'false' });
  torzs.value = d.torzs || '';
  if (jelolt) {
    lap.append(el('div', { class: 'ej-figyel' }, el('b', {}, 'Felfedezett eljárás — a te döntésedre vár. '),
      `Ez az eszközsor ${d.gyakorisag} körben ismétlődött, ${Math.round((d.atlag_siker || 0) * 100)}% sikerrel: `,
      (d.eszkozsor || []).join(' → '), '. A szöveget egy Sonnet-lépés írta a példákból; csak a te igenedre mentem el.'));
  } else if (d.elavult) {
    lap.append(el('div', { class: 'ej-figyel' }, el('b', {}, 'Elavult. '), `${d.kudarc_sor} kör egymás után nem sikerült vele, ezért kikerült a katalógusból. Javítsd, vagy állítsd vissza az előző verziót.`));
  }
  if (!jelolt) lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Megtanult eljárás'), ` · ${d.hasznalat}× használva · utoljára ${ejIdo(d.hasznalva)} · módosítva ${ejIdo(d.modositva)}`,
    d.kommandant_szerkesztette ? el('div', { class: 'halk' }, 'A te szerkesztésed: Claus nem írja felül.') : null,
    d.forras ? el('div', { class: 'halk' }, `Ebből a feladatból született: ${d.forras}`) : null));
  const f = el('form', { class: 'urlap szef-urlap ej-urlap', autocomplete: 'off' },
    el('label', { class: 'urlap-mezo' }, 'Név (kisbetű, kötőjel)', nevMezo),
    el('label', { class: 'urlap-mezo' }, 'Egysoros leírás (ezt is csak akkor látja a modell, ha a listát kéri)', leiras),
    el('label', { class: 'urlap-mezo' }, 'A törzs: mikor, lépések, buktatók, ellenőrzés', torzs));
  const gombok = el('div', { class: 'gomb-sor' });
  if (jelolt) {
    gombok.append(
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: async (ev) => {
        ev.target.disabled = true;
        try { await api('/api/ui/eljaras/jelolt', { method: 'POST', body: { id: d.id, igen: false } }); ertesit('Elvetve — 8 hétig nem ajánlom újra.'); ejNezet(null); } catch (e) { ev.target.disabled = false; hibaKezel(e); }
      } }, 'Elvetem'),
      el('button', { class: 'gomb gomb-fo', type: 'submit' }, 'Jóváhagyom és elmentem'));
  } else {
    if (d.regi && d.regi.length) gombok.append(el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: async (ev) => {
      if (!confirm('Visszaállítod az előző verziót? A mostani a korábbiak közé kerül.')) return;
      ev.target.disabled = true;
      try { await api('/api/ui/eljaras/visszaallit', { method: 'POST', body: { nev: d.nev } }); ertesit('Visszaállítva.'); tortenetBetolt().catch(hibaKezel); } catch (e) { ev.target.disabled = false; hibaKezel(e); }
    } }, 'Előző verzió visszaállítása'));
    gombok.append(el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', onclick: async (ev) => {
      if (!confirm(`Törlöd a(z) „${d.nev}” eljárást? Nem vonható vissza.`)) return;
      ev.target.disabled = true;
      try { await api('/api/ui/eljaras/torol', { method: 'POST', body: { nev: d.nev } }); ertesit('Törölve.'); ejNezet(null); } catch (e) { ev.target.disabled = false; hibaKezel(e); }
    } }, 'Törlés'), el('button', { class: 'gomb gomb-fo', type: 'submit' }, 'Mentés'));
  }
  f.append(gombok);
  f.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      if (jelolt) {
        await api('/api/ui/eljaras/jelolt', { method: 'POST', body: { id: d.id, igen: true, nev: nevMezo.value.trim(), leiras: leiras.value.trim(), torzs: torzs.value } });
        ertesit('Elmentve az eljárások közé.');
        ejNezet(nevMezo.value.trim());
      } else {
        await api('/api/ui/eljaras/ment', { method: 'POST', body: { nev: d.nev, leiras: leiras.value.trim(), torzs: torzs.value } });
        ertesit('Elmentve. Ez most a te szerkesztésed: Claus nem írja felül.');
        tortenetBetolt().catch(hibaKezel);
      }
    } catch (e) { hibaKezel(e); }
  });
  lap.append(f);
  if (!jelolt && d.regi && d.regi.length) {
    lap.append(el('h3', { class: 'szef-cim' }, `Korábbi verziók (${d.regi.length})`),
      ...d.regi.map((v, i) => el('details', { class: 'ej-verzio' }, el('summary', {}, `${i + 1}. · ${ejIdo(v.modositva)} · ${v.leiras || ''}`),
        el('pre', { class: 'ej-torzs' }, v.torzs || ''))));
  }
  skillReszlet(lap, d, SKILL_H());       // 12-02: zár, kitűzés, a skill saját naplója (visszavonással)
  S.ref.atirat.replaceChildren(lap);
}

// ── SZÉF (11-29, Opus-prompt 03) ──────────────────────────────
// Lista (a modell-nézet mezői: név, weboldal, a felhasználónév eleje, van-e hitelesítő kulcs), új belépés, törlés és a
// használati napló. Jelszót a lap SOHA nem mutat; a felvétel jelszómezője a küldés után azonnal ürül. Ha nincs kulcs
// (SZEF_KULCS), egy bíbor mondat mondja ki, mi a teendő — a kulcsot nem a lap generálja.
const SZEF_ESEMENY = { mentve: 'mentve', engedelyezve: 'használatra engedve', beirva: 'beírva', bekuldve: 'beírva és beküldve',
  elutasitva: 'elutasítva', bizonytalan: 'bizonytalan (megszakadt)', torolve: 'törölve' };

function szefLap(m) {
  const lap = el('div', { class: 'mt-lap szef-lap' });
  if (!m.nyitva) lap.append(el('div', { class: 'szef-zarva', role: 'status' }, el('b', {}, 'A széf zárva. '),
    String(m.uzenet || '').replace(/^A széf zárva:\s*(.)/, (_, c) => c.toUpperCase())));
  const k = m.kapcsolok || {};
  const be = (x) => (x ? 'be' : 'ki');
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'A mentett belépéseidet a Bridge írja be a weboldalra; a modell csak a nevet, a weboldalt és a felhasználónév első két betűjét látja. '),
    el('div', { class: 'halk' }, `Bizalmi kapu: ${k.BIZALOM_MOD === 'el' ? 'éles' : k.BIZALOM_MOD === 'ki' ? 'ki' : 'árnyék'} · széfes belépés: ${be(k.BONGESZO_BELEPES)} · `
      + `kifelé ható böngésző-lépés: ${be(k.BONGESZO_LEPESEK)} · élő átvétel: ${be(k.BONGESZO_ATVETEL)}${k.motor === false ? ' · nincs böngészőmotor' : ''}`)));
  const lista = (m.belepesek || []).map((b) => el('div', { class: 'szef-sor' },
    el('div', { class: 'szef-nev' }, el('b', {}, b.nev), el('span', { class: 'halk' }, b.weboldal)),
    el('span', { class: 'halk' }, b.felhasznalo || ''), b.hitelesito_kod ? el('span', { class: 'chip' }, 'hitelesítő kód') : null,
    el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', onclick: async (ev) => {
      if (!confirm(`Törlöd a(z) „${b.nev}” belépést? Nem vonható vissza.`)) return;
      ev.target.disabled = true;
      try { await api('/api/ui/szef/torol', { method: 'POST', body: { id: b.id } }); ertesit('Törölve.'); tortenetBetolt().catch(hibaKezel); } catch (e) { ev.target.disabled = false; hibaKezel(e); }
    } }, 'Törlés')));
  lap.append(el('h3', { class: 'szef-cim' }, 'Mentett belépések'),
    lista.length ? el('div', { class: 'szef-lista' }, lista) : el('div', { class: 'ures' }, 'Még nincs mentett belépés.'));
  const mezo = (cimke, attrs) => el('label', { class: 'urlap-mezo' }, cimke, el('input', attrs));
  const f = el('form', { class: 'urlap szef-urlap', autocomplete: 'off' },
    el('div', { class: 'urlap-sor' }, mezo('Név (amiről felismered)', { name: 'nev', required: true, maxlength: '80', placeholder: 'Munkahelyi riportok' }),
      mezo('Weboldal', { name: 'weboldal', required: true, placeholder: 'https://reports.example.com', inputmode: 'url' })),
    el('div', { class: 'urlap-sor' }, mezo('Felhasználónév vagy e-mail', { name: 'felhasznalo', required: true, autocomplete: 'off' }),
      mezo('Jelszó', { name: 'jelszo', type: 'password', required: true, minlength: '4', autocomplete: 'new-password' })),
    mezo('Hitelesítő kulcs (nem kötelező — a QR-kód melletti kulcs vagy otpauth:// link)', { name: 'totp', autocomplete: 'off', spellcheck: 'false' }),
    el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-fo', type: 'submit', disabled: !m.nyitva }, 'Mentés a széfbe')));
  f.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    f.jelszo.value = ''; f.totp.value = '';            // a titok azonnal ki a mezőből
    try {
      await api('/api/ui/szef/uj', { method: 'POST', body: d });
      ertesit('Elmentve a széfbe.');
      tortenetBetolt().catch(hibaKezel);
    } catch (e) { hibaKezel(e); }
  });
  lap.append(el('h3', { class: 'szef-cim' }, 'Új belépés'), f);
  const naplo = (m.naplo || []).map((n) => el('div', { class: `szef-naplo-sor${n.esemeny === 'bizonytalan' ? ' bizonytalan' : ''}` },
    el('span', { class: 'mt-ido' }, relativ(new Date((n.ido || 0) * 1000).toISOString())), el('b', {}, n.nev || '?'),
    el('span', {}, SZEF_ESEMENY[n.esemeny] || n.esemeny), n.reszlet ? el('span', { class: 'halk' }, n.reszlet) : null));
  lap.append(el('h3', { class: 'szef-cim' }, 'Használati napló'),
    naplo.length ? el('div', { class: 'szef-naplo' }, naplo) : el('div', { class: 'ures' }, 'Még nem használtam belépést.'));
  return lap;
}

// ── ÉLŐ ÁTVÉTEL (11-29, Opus-prompt 03) ───────────────────────
// A Bridge böngészőjének képe (képkocka-lekérés ~0,8 mp-enként, a jelszómezők kitakarva), a Kommandant bevitele:
// kattintás a képre (koordinátával), gépelés a fókuszban lévő mezőbe, Enter / Tab / görgetés / vissza; „Visszaadom”.
// Ha jelszót írt egy https-oldalon, a visszaadás után bíbor kérdés: „Elmentsem a széfbe?” — csak igenre ment.
const BG = { idozito: null, id: null, kep: null, folyik: false };
function bongeszoAll() { clearInterval(BG.idozito); BG.idozito = null; BG.id = null; }

// 11-29 (05): az OAuth-visszahívás lapja ide visz vissza (`/app/?nezet=adat`)
function nezetParam() {
  const v = new URLSearchParams(location.search).get('nezet');
  if (!v) return;
  if (v === 'adat') ir('kabin.nezet', { tipus: 'adat' });
  // 12-01: `?nezet=utazas`; 12-07: `&ut=12` — egy mentett út-terv (az `utazas` eszköz `kabin_link`-je)
  if (v === 'utazas') {
    const ut = (new URLSearchParams(location.search).get('ut') || '').replace(/\D/g, '').slice(0, 10);
    ir('kabin.nezet', ut ? { tipus: 'utazas', id: ut } : { tipus: 'utazas' });
  }
  if (v === 'memoria') ir('kabin.nezet', { tipus: 'memoria' });   // 12-02: `?nezet=memoria`
  if (v === 'gep') ir('kabin.nezet', { tipus: 'gep' });
  if (v === 'attekintes') ir('kabin.nezet', { tipus: 'attekintes' });   // 12-12
  // 12-02 (kabin_jelzes.py): a telefonos jelzés linkje (`?nezet=ugynok&ugynok=feldwebel`) — annak az ügynöknek az ablaka
  if (v === 'ugynok') {
    const nyers = new URLSearchParams(location.search).get('ugynok') || '';
    const uid = nyers.replace(/[^a-z0-9]/g, '').slice(0, 24);
    // 12-07 este: a feladat-ügynök ablaka is (`ugynok:12` — az utazási ügynök linkje a Telegramban)
    if (/^ugynok:\d{1,9}$/.test(nyers)) ir('kabin.nezet', { tipus: 'ugynok', id: nyers });
    else if (uid && UGYNOK[uid]) ir('kabin.nezet', { tipus: 'ugynok', id: uid });
  }
  // 11-29 (08/A): az előkészítés értesítésének linkje (`?nezet=elokeszites&ugy=12`) — az ügy nyitva, a lap tetején
  if (v === 'elokeszites') {
    const ugy = (new URLSearchParams(location.search).get('ugy') || '').replace(/\D/g, '').slice(0, 8);
    ir('kabin.nezet', ugy ? { tipus: 'elokeszites', id: ugy } : { tipus: 'elokeszites' });
  }
  // 11-30 (12/2): az irattár értesítésének linkje (`?nezet=lejaratok&lejarat=7`) — a lejárat a lap tetején
  if (v === 'lejaratok') {
    const lid = (new URLSearchParams(location.search).get('lejarat') || '').replace(/\D/g, '').slice(0, 8);
    ir('kabin.nezet', lid ? { tipus: 'lejaratok', id: lid } : { tipus: 'lejaratok' });
  }
  // 11-30 (12/7): a Fül linkje (`?nezet=ful&felvetel=3`) — a felvétel átirata helyben
  if (v === 'ful') {
    const fid = (new URLSearchParams(location.search).get('felvetel') || '').replace(/\D/g, '').slice(0, 8);
    ir('kabin.nezet', fid ? { tipus: 'ful', id: fid } : { tipus: 'ful' });
  }
  // 11-30 (14): az Ügyek linkje (`?nezet=ugyek&ugy=3`) — az ügy a lap tetején
  if (v === 'ugyek') {
    const uid = (new URLSearchParams(location.search).get('ugy') || '').replace(/\D/g, '').slice(0, 8);
    ir('kabin.nezet', uid ? { tipus: 'ugyek', id: uid } : { tipus: 'ugyek' });
  }
  // 11-30 (12/6): az Emberek linkje (`?nezet=emberek&szemely=3`) — a személy a lap tetején
  if (v === 'emberek') {
    const sid = (new URLSearchParams(location.search).get('szemely') || '').replace(/\D/g, '').slice(0, 8);
    ir('kabin.nezet', sid ? { tipus: 'emberek', id: sid } : { tipus: 'emberek' });
  }
  // 11-30 (08/B): a feladat üzenetének linkje (`?nezet=feladatok&feladat=12`) — a munkapadon nyitva
  if (v === 'feladatok') {
    const fid = (new URLSearchParams(location.search).get('feladat') || '').replace(/\D/g, '').slice(0, 8);
    if (fid) ir('kabin.fk_nyit', Number(fid));
  }
  // 11-29 (07/C): „kösd be az X-et” → a Bridge linkje ide visz; a név csak a megjelenő név mezőjébe (URL soha)
  if (v === 'szolgaltatasok') {
    ir('kabin.nezet', { tipus: 'szolgaltatasok' });
    const nev = (new URLSearchParams(location.search).get('nev') || '').replace(/[^\p{L}\p{N} ._-]/gu, '').slice(0, 40);
    if (nev) ir('kabin.sz_nev', nev);
  }
  history.replaceState(null, '', '/app/');
}

function atvetelMegjegyez() {
  const v = new URLSearchParams(location.search).get('atvetel');
  if (!v) return;
  if (/^[0-9a-f]{6,32}$/.test(v)) ir('kabin.atvetel', { id: v, t: Date.now() });
  history.replaceState(null, '', '/app/');
}

const OK_NEV = { captcha: 'ellenőrző feladvány (captcha)', kod: 'e-mailes vagy SMS-kód', belepes: 'belépés', ellenorzes: 'ellenőrzés', egyeb: 'segítség' };

function bongeszoRajzol(m, kertId, sz) {
  bongeszoAll();
  const lista = m.atvetelek || [];
  const at = lista.find((x) => x.id === kertId) || lista[0];
  if (!at) {
    const lap = szefLap(sz || {});
    lap.prepend(el('div', { class: 'mt-bevezeto bg-nincs', role: 'status' },
      el('b', {}, 'Nincs rád váró böngésző. '),
      m.bekapcsolva ? 'Ha Claus elakad egy oldalon (captcha, e-mailes kód, nincs mentett fiók), itt átveheted.'
        : 'Az élő átvétel ki van kapcsolva (BONGESZO_ATVETEL).'));
    S.ref.atirat.replaceChildren(lap);
    return;
  }
  BG.id = at.id;
  const kep = el('img', { class: 'bg-kep', alt: 'A Bridge böngészője', draggable: 'false' });
  const cimSor = el('div', { class: 'bg-cim' }, el('span', { class: 'bg-lakat' }, '…'), el('b', { class: 'bg-oldal' }, at.oldal || ''), el('span', { class: 'halk bg-lapcim' }, at.cim || ''));
  const kerdes = el('div', { class: 'bg-ok' }, el('b', {}, `Rád vár: ${OK_NEV[at.ok] || at.ok}. `), at.uzenet || '');
  const beir = el('input', { class: 'bg-beir', type: 'text', autocomplete: 'off', spellcheck: 'false', placeholder: 'Kattints a mezőre a képen, aztán írd ide…', 'aria-label': 'Gépelés a böngészőbe' });
  const jelzes = el('span', { class: 'halk bg-jelzes', 'aria-live': 'polite' });
  async function bevisz(b) {
    try {
      const r = await api(`/api/ui/bongeszo/${at.id}/bevitel`, { method: 'POST', body: b });
      if (b.tipus === 'gepel' && r.jelszomezo) jelzes.textContent = 'Jelszómező: a beírt szöveget a modell nem látja.';
      setTimeout(frissKep, 150);
    } catch (e) { hibaKezel(e); }
  }
  async function frissKep() {
    if (BG.folyik || BG.id !== at.id) return;
    BG.folyik = true;
    try {
      const k = await api(`/api/ui/bongeszo/${at.id}/kep`);
      if (k.kep && BG.id === at.id) kep.src = k.kep;
      cimSor.querySelector('.bg-oldal').textContent = k.oldal || '';
      cimSor.querySelector('.bg-lapcim').textContent = k.cim || '';
      cimSor.querySelector('.bg-lakat').textContent = k.https ? '🔒' : '⚠';
      cimSor.querySelector('.bg-lakat').title = k.https ? 'biztonságos (https) oldal' : 'nem https-oldal: jelszót ide ne írj';
    } catch (e) {
      if (e.status === 404) { bongeszoAll(); tortenetBetolt().catch(hibaKezel); } else hibaKezel(e);
    } finally { BG.folyik = false; }
  }
  kep.addEventListener('click', (ev) => {
    const r = kep.getBoundingClientRect();
    const x = (ev.clientX - r.left) * (kep.naturalWidth / r.width);
    const y = (ev.clientY - r.top) * (kep.naturalHeight / r.height);
    bevisz({ tipus: 'kattint', x: Math.round(x), y: Math.round(y) });
    beir.focus();
  });
  beir.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') {
      ev.preventDefault();
      const sz = beir.value; beir.value = '';
      (sz ? bevisz({ tipus: 'gepel', szoveg: sz }) : Promise.resolve()).then(() => bevisz({ tipus: 'billentyu', gomb: 'Enter' }));
    } else if (ev.key === 'Tab') {
      ev.preventDefault();
      const sz = beir.value; beir.value = '';
      (sz ? bevisz({ tipus: 'gepel', szoveg: sz }) : Promise.resolve()).then(() => bevisz({ tipus: 'billentyu', gomb: 'Tab' }));
    }
  });
  const gomb = (felirat, b, cim) => el('button', { class: 'gomb gomb-kicsi', type: 'button', title: cim || felirat, onclick: () => bevisz(b) }, felirat);
  const kuld = el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => { const sz = beir.value; beir.value = ''; if (sz) bevisz({ tipus: 'gepel', szoveg: sz }); } }, 'Beírom');
  const vissza = el('button', { class: 'gomb gomb-fo', type: 'button', onclick: () => visszaad(at, vissza) }, 'Visszaadom');
  const lap = el('div', { class: 'bg-lap' }, el('div', { class: 'bg-fej' }, cimSor, kerdes),
    el('div', { class: 'bg-keret' }, kep),
    el('div', { class: 'bg-bevitel' }, beir, kuld, gomb('Enter', { tipus: 'billentyu', gomb: 'Enter' }), gomb('Tab', { tipus: 'billentyu', gomb: 'Tab' }),
      gomb('↑', { tipus: 'gorget', irany: 'fel' }, 'görgetés fel'), gomb('↓', { tipus: 'gorget', irany: 'le' }, 'görgetés le'),
      gomb('‹ Vissza', { tipus: 'vissza' }, 'az előző oldal'), el('span', { class: 'bg-ter' }), vissza),
    jelzes, el('div', { class: 'halk bg-sugo' }, 'Amíg nálad van, Claus nem lép és nem néz. A jelszómezők a képen kitakarva; a beírt jelszót csak akkor mentem el, ha a visszaadás után igent mondasz.'));
  S.ref.atirat.replaceChildren(lap);
  frissKep();
  BG.idozito = setInterval(() => { if (document.visibilityState === 'visible') frissKep(); }, 800);
}

async function visszaad(at, gomb) {
  gomb.disabled = true;
  try {
    const r = await api(`/api/ui/bongeszo/${at.id}/visszaad`, { method: 'POST', body: {} });
    bongeszoAll();
    const f = r.folytatas || {};
    const tovabb = () => {
      if (f.csatorna === 'kabin' && f.szoveg) {
        nezetValt({ tipus: 'ugynok', id: 'feldwebel' });
        kuldes(f.szoveg).catch(hibaKezel);          // a folytatás a kabinban: egy rendes kör, a te buborékoddal
      } else {
        ertesit('Visszaadtad. A folytatás a Telegramon megy.');
        tortenetBetolt().catch(hibaKezel);
      }
    };
    if (!r.mentes_ajanlat) { tovabb(); return; }
    const a = r.mentes_ajanlat;
    const nev = el('input', { value: a.nev || '', maxlength: '80', 'aria-label': 'A belépés neve' });
    const felh = el('input', { value: a.felhasznalo || '', autocomplete: 'off', 'aria-label': 'Felhasználónév' });
    const valasz = async (igen) => {
      try {
        const m = await api(`/api/ui/bongeszo/${at.id}/ment`, { method: 'POST', body: { igen, nev: nev.value, felhasznalo: felh.value } });
        ertesit(m.mentve ? 'Elmentve a széfbe.' : 'Nem mentettem; a jelszót töröltem a memóriából.');
      } catch (e) { hibaKezel(e); }
      tovabb();
    };
    S.ref.atirat.replaceChildren(el('div', { class: 'mt-lap' }, el('div', { class: 'szef-ajanlat', role: 'dialog', 'aria-label': 'Elmentsem a széfbe?' },
      el('b', {}, 'Elmentsem a széfbe?'),
      el('div', {}, `Jelszót írtál ide: ${a.weboldal}. Ha elmentem, legközelebb magam lépek be (a jelszót akkor sem látja a modell).`),
      el('div', { class: 'urlap-sor' }, el('label', { class: 'urlap-mezo' }, 'Név', nev), el('label', { class: 'urlap-mezo' }, 'Felhasználónév', felh)),
      el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-fo', type: 'button', onclick: () => valasz(true) }, 'Igen, mentsd'),
        el('button', { class: 'gomb', type: 'button', onclick: () => valasz(false) }, 'Nem')))));
  } catch (e) { gomb.disabled = false; hibaKezel(e); }
}

function esemenySor(e) {
  const jel = { feladat: '☐', vita: '#', brief: '≡' }[e.tipus] || '·';
  const a = (e.allapot || '').toLowerCase();
  const fajta = /(completed|done|kész|resolved|closed)/.test(a) ? 'kesz' : /(progress|fut|open)/.test(a) ? 'fut'
    : /(fail|hiba|cancel)/.test(a) ? 'hiba' : 'semleges';
  const felirat = { pending: 'vár', in_progress: 'folyamatban', completed: 'kész', open: 'nyitott', resolved: 'lezárva', failed: 'hiba', cancelled: 'törölve' }[a] || e.allapot;
  return el('button', { class: 'esemeny', onclick: () => esemenyNyit(e) },
    el('span', { class: 'jel' }, jel),
    el('span', {}, el('span', { class: 'cim' }, e.cim), el('small', {}, e.ki || ''),
      el('span', { class: 'megnyit' }, { brief: 'Elolvasom ›', vita: 'Megnyitom a vitát ›', feladat: 'Megnyitom ›' }[e.tipus] || 'Megnyitom ›')),
    el('span', { class: 'jobbra' }, felirat ? allapotChip(felirat, fajta) : null, el('small', {}, relativ(e.ido))));
}

async function esemenyNyit(e) {
  if (e.tipus === 'vita') { nezetValt({ tipus: 'vita', id: e.id }); return; }
  if (e.tipus === 'feladat') { modal(`Feladat #${e.id}`, `${e.cim}\n\n${e.ki} · ${e.allapot}\n\n${e.reszlet || '(nincs leírás)'}`); return; }
  if (e.tipus === 'brief') {
    try {
      const b = await api(`/api/ui/brief/${e.id}`);
      modal(e.cim, b.szoveg, true);
    } catch (err) { hibaKezel(err); }
  }
}

// ── KÖZÖS FELADATOK (ai_task) ─────────────────────────────────
const FOLYTATAS_RE = /^↳ #\d+: /;
const feladatJel = (f) => [f.allapot, f.allapot_szoveg, f.valaszolt, f.szintezis].join('|');

function ugynokPontok(lista) {
  if (!lista?.length) return null;
  const ikon = { kesz: '✓', hiba: '✕', var: '…' };
  const cim = { kesz: 'válaszolt', hiba: 'hibával tért vissza', var: 'még dolgozik' };
  return el('span', { class: 'fu-ugynokok' }, lista.map((u) => el('span', { class: `fu-ugynok ${u.allapot}`, title: `${u.nev}: ${cim[u.allapot]}` }, `${u.nev} ${ikon[u.allapot]}`)));
}

function kozosFeladatSor(f) {
  const cim = f.elozmeny ? f.cim.replace(FOLYTATAS_RE, '') : f.cim;
  const al = [`#${f.id}`, f.elozmeny ? `hozzászólás #${f.elozmeny}-hez` : null, `kiadta: ${f.ki}`, f.reszlet,
    f.fajta === 'hiba' && f.hibakod ? f.hibakod : null].filter(Boolean).join(' · ');
  return el('button', { class: 'esemeny', title: 'Részletek: a feladat, a válaszok, az összefoglaló — és itt szólhatsz bele', onclick: () => feladatNyit(f.id) },
    el('span', { class: 'jel' }, f.elozmeny ? '↳' : '⁂'),
    el('span', {}, el('span', { class: 'cim' }, cim), el('small', {}, al), ugynokPontok(f.ugynokok),
      // 11-29, a Kommandant: „nem látom hol az anyag amit megcsinált - hova kattintok?” — a sor mondja meg, mit nyit
      el('span', { class: 'megnyit' }, f.fajta === 'kesz' ? 'Megnyitom az eredményt ›' : f.fajta === 'hiba' ? 'Megnézem, mi történt ›' : 'Megnézem, hol tart ›')),
    el('span', { class: 'jobbra' }, allapotChip(f.allapot_szoveg, f.fajta), el('small', {}, relativ(f.ido))));
}

// a részletek egy ablakban; a folytatás és az eredeti közt ugyanebben az ablakban lépked, a ✕ / Esc / háttér vissza a táblára
function feladatNyit(id) {
  if (S.feladatAblak) {
    Object.assign(S.feladatAblak, { id, rajzolva: false, jel: null });
    S.feladatAblak.test.replaceChildren(el('div', { class: 'ures' }, 'Betöltés…'));
    feladatTolt();
    return;
  }
  const test = el('div', { class: 'modal-test feladat-test' }, el('div', { class: 'ures' }, 'Betöltés…'));
  const fejCim = el('b', {}, `Közös feladat #${id}`);
  const d = el('dialog', { class: 'modal szeles' },
    el('div', { class: 'modal-fej' }, fejCim, el('button', { class: 'ikon-gomb', 'aria-label': 'Bezár', title: 'Vissza a táblára', onclick: () => d.close() }, '✕')),
    test);
  const fa = { id, d, test, fejCim, jel: null, rajzolva: false, dolgozik: false };
  d.addEventListener('close', () => { d.remove(); if (S.feladatAblak === fa) S.feladatAblak = null; });
  d.addEventListener('click', (ev) => { if (ev.target === d) d.close(); });
  document.body.append(d);
  d.showModal();
  S.feladatAblak = fa;
  feladatTolt();
}

async function feladatTolt() {
  const fa = S.feladatAblak;
  if (!fa) return;
  const id = fa.id;
  let j;
  try {
    j = await api(`/api/ui/feladat/${id}`);
  } catch (e) {
    if (e instanceof Hiba401 || S.feladatAblak !== fa || fa.id !== id) return;
    fa.test.replaceChildren(el('div', { class: 'kartya-hiba' }, e.message),
      el('div', { class: 'kartya-gombok', style: 'margin-top:12px' }, el('button', { class: 'gomb gomb-kicsi', onclick: () => fa.d.close() }, 'Vissza a táblára')));
    return;
  }
  if (S.feladatAblak !== fa || fa.id !== id) return;
  // frissítéskor a lenyitott részek, a görgetés és a félig megírt hozzászólás marad
  const nyitott = fa.rajzolva ? new Set([...fa.test.querySelectorAll('details[data-kulcs]')].filter((x) => x.open).map((x) => x.dataset.kulcs)) : null;
  const vazlat = fa.rajzolva ? (fa.test.querySelector('textarea')?.value || '') : '';
  const gorges = fa.rajzolva ? fa.test.scrollTop : 0;
  fa.jel = feladatJel(j);
  fa.fejCim.textContent = `#${j.id} · ${j.elozmeny ? j.cim.replace(FOLYTATAS_RE, '↳ ') : j.cim}`;
  fa.test.replaceChildren(...feladatReszletek(j, nyitott, vazlat));
  fa.test.scrollTop = gorges;
  fa.rajzolva = true;
}

const resz = (cim, ...gyerekek) => el('section', { class: 'feladat-resz' }, el('div', { class: 'szakasz-cim' }, cim), ...gyerekek);

function feladatReszletek(j, nyitott, vazlat) {
  const nyit = (kulcs, alap) => (nyitott ? nyitott.has(kulcs) : alap);
  const nodes = [el('div', { class: 'feladat-fej' }, allapotChip(j.allapot_szoveg, j.fajta),
    el('span', {}, `kiadta: ${j.ki} · ${napCimke(j.ido)} ${oraPerc(j.ido)}${j.kesz_ido ? ` · kész: ${oraPerc(j.kesz_ido)}` : ''}`),
    ugynokPontok(j.ugynokok))];
  if (j.reszlet) nodes.push(el('div', { class: 'halk', style: 'margin-top:4px' }, j.reszlet));
  if (j.hibakod) nodes.push(el('div', { class: 'kartya-hiba' }, `Hibakód: ${j.hibakod}`));
  if (j.elozmeny_feladat) {
    nodes.push(el('div', { class: 'feladat-kapcs' }, 'Ez a hozzászólásod folytatása ennek: ',
      el('button', { class: 'link-gomb', onclick: () => feladatNyit(j.elozmeny_feladat.id) }, `← #${j.elozmeny_feladat.id} ${j.elozmeny_feladat.cim}`)));
  }
  // 11-29, a Kommandant: „nekem ott kéne ahol meg akarom nézni kattintásra … a dokumentumot azóta is keresem”:
  // az eredmény ITT olvasható (lent, legfelül), a letöltés csak másolat — beszédes fájlnévvel, és megmondja, hova került
  const fajlnev = `bridge-feladat-${j.id}-${String(j.cim || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)}`;
  const letoltve = (nev) => () => ertesit(`Letöltve: ${nev} — a böngésző Letöltések mappájában találod (Ctrl+J megnyitja a listát).`);
  const gombok = el('div', { class: 'kartya-gombok feladat-gombok' });
  if (j.export) gombok.append(el('a', { class: 'gomb gomb-kicsi', href: j.export, download: `${fajlnev}.docx`, onclick: letoltve(`${fajlnev}.docx`) }, 'Másolat Wordben (letöltés)'));
  for (const f of j.fajlok || []) {
    const nev = `${fajlnev}.${String(f.formatum).toLowerCase()}`;
    gombok.append(el('a', { class: 'gomb gomb-kicsi', href: f.url, download: nev, onclick: letoltve(nev) }, `${f.nev} · ${String(f.formatum).toUpperCase()} (letöltés)`));
  }
  if (j.hozzaszolas) nodes.push(resz('A hozzászólásod', el('div', { class: 'feladat-szoveg feladat-hozzaszolas' }, j.hozzaszolas)));
  const sz = j.szintezis;
  nodes.push(resz(sz ? 'Az eredmény' : 'Összefoglaló', sz
    ? [el('div', { class: 'feladat-meta' }, sz.modell ? el('span', { class: 'modell', title: 'a szintézist író modell' }, sz.modell) : el('span', {}, sz.szerep || ''),
      sz.hibakod ? allapotChip(sz.hibakod, 'hiba') : null, el('span', {}, oraPerc(sz.ido))),
    el('div', { class: 'feladat-szoveg eredmeny-lap', html: md(sz.szoveg || '') })]
    : el('div', { class: 'ures' }, j.fajta === 'fut' ? 'Még készül — ha kész, itt lesz (az ablak magától frissül).' : 'Nem készült összefoglaló.')));
  if (gombok.childNodes.length) nodes.push(gombok);
  nodes.push(resz('A feladat', el('div', { class: 'feladat-szoveg', html: md(j.leiras || '(nincs leírás)') }),
    j.kontextus ? el('details', { class: 'feladat-kontextus', 'data-kulcs': 'kontextus', open: nyit('kontextus', false) },
      el('summary', {}, `Amit kontextusként kaptak (${j.kontextus.length.toLocaleString('hu-HU')} karakter)`),
      el('div', { class: 'feladat-szoveg' }, j.kontextus)) : null));
  const valaszok = (j.valaszok || []).map((v, i) => {
    const kulcs = `v:${v.ugynok}:${i}`;
    return el('details', { class: 'feladat-valasz', 'data-kulcs': kulcs, open: nyit(kulcs, !sz) },
      el('summary', {}, avatar(v.ugynok, { kicsi: true }), el('b', {}, v.nev),
        v.modell ? el('span', { class: 'modell', title: 'a kért modell; ha a kapu tartaléka válaszolt, a válasz végén ott a jegyzet' }, v.modell) : null,
        v.hibas ? allapotChip(v.hibakod || 'hibás', 'hiba') : null,
        el('span', { class: 'halk jobbra' }, oraPerc(v.ido))),
      el('div', { class: 'feladat-szoveg', html: md(v.szoveg || '') }));
  });
  const varnak = (j.ugynokok || []).filter((u) => u.allapot === 'var')
    .map((u) => el('div', { class: 'feladat-var' }, avatar(u.id, { kicsi: true }), `${u.nev} — még dolgozik…`));
  nodes.push(resz(`Az ügynökök válaszai · ${j.valaszolt}${j.vart ? `/${j.vart}` : ''}`,
    valaszok.length || varnak.length ? [valaszok, varnak]
      : el('div', { class: 'ures' }, j.fajta === 'fut' ? 'Dolgoznak rajta — a válaszok itt jelennek meg (az ablak magától frissül).' : 'Nincs válasz.')));
  if ((j.folytatasok || []).length) {
    nodes.push(resz('Hozzászólásaid és a folytatások', j.folytatasok.map((f) => el('button', { class: 'esemeny', onclick: () => feladatNyit(f.id) },
      el('span', { class: 'jel' }, '↳'),
      el('span', {}, el('span', { class: 'cim' }, f.hozzaszolas || '(a hozzászólás szövege nem olvasható)'), el('small', {}, `#${f.id} · ${relativ(f.ido)}`)),
      el('span', { class: 'jobbra' }, allapotChip(f.allapot_szoveg, f.fajta))))));
  }
  nodes.push(hozzaszolasUrlap(j, vazlat));
  nodes.push(el('div', { class: 'kartya-gombok', style: 'margin-top:14px' },
    el('button', { class: 'gomb gomb-kicsi', onclick: () => S.feladatAblak?.d.close() }, 'Vissza a táblára')));
  return nodes;
}

// HOZZÁSZÓLÁS (11-23, a Kommandant: „abba is bele kéne tudnom szólni”): folytató közös feladat indul, a szövegeddel
// legfelül és a korábbi válaszokkal; az ablak rögtön a folytatásra lép (onnan link vissza ide).
function hozzaszolasUrlap(j, vazlat) {
  const ta = el('textarea', { rows: '3', maxlength: '4000', 'aria-label': 'Hozzászólás az ügynököknek',
    placeholder: 'Szólj bele: mit nézzenek meg újra, mi hiányzik, merre menjenek tovább…' });
  ta.value = vazlat || '';
  const kuld = el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'submit', disabled: !ta.value.trim() }, 'Elküldöm az ügynököknek');
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  ta.addEventListener('input', () => { kuld.disabled = !ta.value.trim(); });
  const urlap = el('form', { class: 'feladat-urlap' }, ta,
    el('div', { class: 'kartya-gombok' }, kuld, el('span', { class: 'halk' }, j.mod === 'dispatch'
      ? 'Folytató feladat indul: mindegyik ügynök a saját részét folytatja, a szövegeddel legfelül.'
      : 'Folytató feladat indul: mindhárom ügynök megkapja, a korábbi válaszokkal együtt.')), hiba);
  urlap.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const szoveg = ta.value.trim();
    if (!szoveg) return;
    const fa = S.feladatAblak;
    kuld.disabled = true; ta.disabled = true; hiba.hidden = true;
    if (fa) fa.dolgozik = true;
    try {
      const r = await api(`/api/ui/feladat/${j.id}/hozzaszolas`, { method: 'POST', body: { szoveg } });
      if (fa) fa.dolgozik = false;
      ertesit(`Elküldve — a folytatás: #${r.id}. Az ügynökök dolgoznak rajta.`);
      feladatNyit(r.id);
      frissit({}).catch(() => {});
    } catch (e) {
      if (fa) fa.dolgozik = false;
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      kuld.disabled = false; ta.disabled = false;
    }
  });
  return resz('Szólj bele', urlap);
}

function modal(cim, szoveg, mdvel = false) {
  const d = el('dialog', { class: 'modal' },
    el('div', { class: 'modal-fej' }, el('b', {}, cim), el('button', { class: 'ikon-gomb', 'aria-label': 'Bezár', onclick: () => d.close() }, '✕')),
    el('div', { class: 'modal-test', html: mdvel ? md(szoveg) : esc(szoveg) }));
  d.addEventListener('close', () => d.remove());
  d.addEventListener('click', (ev) => { if (ev.target === d) d.close(); });
  document.body.append(d);
  d.showModal();
}

function koltesBlokk(k) {
  const fej = el('div', { class: 'szakasz-cim' }, 'LLM-költés');
  if (!k) return el('section', { class: 'blokk' }, fej, el('div', { class: 'ures' }, 'Nincs adat.'));
  if (!k.elerheto) {
    return el('section', { class: 'blokk' }, fej, el('div', { class: 'meroora' },
      el('div', { class: 'halk' }, 'Az Anthropic-kapu ki van kapcsolva (nincs kulcs): minden a SiliconFlow-on megy.')));
  }
  const arany = k.keret_usd ? Math.min(1, k.koltes_usd / k.keret_usd) : 0;
  const sorok = Object.entries(k.modellek || {}).map(([szint, modell]) => {
    const s = (k.szintenkent || {})[szint] || { hivasok: 0, usd: 0 };
    return el('tr', {}, el('td', {}, SZINT_NEV[szint] || szint, ' ', el('small', {}, modell)), el('td', {}, `${s.hivasok}×`), el('td', {}, `$${Number(s.usd).toFixed(3)}`));
  });
  return el('section', { class: 'blokk' }, fej, el('div', { class: 'meroora' },
    el('div', { class: 'nagy' }, `$${Number(k.koltes_usd).toFixed(2)} `, el('small', {}, `/ $${Number(k.keret_usd).toFixed(0)} · ${k.honap}`)),
    el('div', { class: 'sav' }, el('i', { class: arany > 0.9 ? 'forro' : arany > 0.7 ? 'meleg' : '', style: `width:${(arany * 100).toFixed(1)}%` })),
    el('div', { class: 'halk' }, `${k.hivasok} hívás · elsődleges: ${k.elsodleges}${k.keret_kimerult ? ' · ⚠ a havi keret elfogyott' : ''}`),
    el('table', { class: 'szint-tabla' }, el('tbody', {}, sorok)),
    strategiaiSor(k.strategiai),
    el('div', { class: 'halk', style: 'margin-top:6px' }, k.megjegyzes || '')));
}

// KASSZA (11-30, Opus-prompt 10): a Kommandant pénze a szolgáltatóknál — egyenleg, hány napra elég, honnan és mikori a
// szám. Az ismeretlen kimondva (soha nem 0). Ami a te lépésedre vár (kézi egyenleg, feltöltés), bíbor. Csak olvasás: a kézi
// egyenleget szóban adod meg Clausnak („a SiliconFlow-egyenleg 12 dollár”).
const KASSZA_SZINT = { ok: ['rendben', 'kesz'], figy: ['hamarosan fogy', 'var'], veszely: ['feltöltés kell', 'hiba'],
  ismeretlen: ['ismeretlen', 'semleges'], nincs: ['nincs adat', 'semleges'], koltes: ['utólag fizetett', 'semleges'] };
const KASSZA_NYITOTT = new Set();
const kasszaIdo = (t) => (t ? relativ(new Date(t * 1000).toISOString()) : '');
const kasszaPenz = (v, p) => `${Number(v).toLocaleString('hu-HU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${p || 'USD'}`;

function kasszaSor(x) {
  const [szintNev, szintFajta] = KASSZA_SZINT[x.szint] || [x.szint, 'semleges'];
  let osszeg;
  if (x.n402) osszeg = 'elfogyott';
  else if (x.egyenleg != null) osszeg = `${x.becsult ? '~' : ''}${kasszaPenz(x.egyenleg, x.penznem)}`;
  else if (x.fajta === 'koltes' && x.havi_eddig != null) osszeg = kasszaPenz(x.havi_eddig, 'USD');
  else osszeg = x.szint === 'ismeretlen' ? 'ismeretlen' : '—';
  const al = [];
  if (x.n402 && x.egyenleg != null) al.push(`402 ${kasszaIdo(x.n402.elso)} óta · az utolsó becslés ~${kasszaPenz(x.egyenleg, x.penznem)} volt`);
  else if (x.n402) al.push(`402 ${kasszaIdo(x.n402.elso)} óta`);
  else if (x.napok_hatra != null) al.push(`kb. ${Math.round(x.napok_hatra)} napra elég`);
  else if (x.egyenleg != null) al.push('fogyási ütem még nincs');
  if (x.fajta === 'koltes' && x.havi_eddig != null) al.push(`e havi költés${x.kemeny_limit != null ? ` · kemény limit ${kasszaPenz(x.kemeny_limit, 'USD')}` : ''}`);
  if (x.napi_fogyas && !x.n402) al.push(`napi ${Number(x.napi_fogyas).toFixed(2)}`);
  if (x.as_of && !x.n402) al.push(`${x.forras === 'kezi' ? 'kézi' : x.forras === 'becsles' ? 'becslés' : 'API'} · ${kasszaIdo(x.as_of)}`);
  const nyitva = KASSZA_NYITOTT.has(x.nev);
  const var_ = Boolean(x.kell) || x.szint === 'veszely' || x.szint === 'figy';
  const reszlet = [
    x.n402 ? el('div', {}, `A szolgáltató 402-t adott ${kasszaIdo(x.n402.elso)} (utoljára ${kasszaIdo(x.n402.utolso)}). Feltöltés után magától zárul.`) : null,
    x.mod === 'kezi' ? el('div', {}, `Kézi egyenlegből becsülve: a mért költés × ${Number(x.szorzo || 1).toFixed(2)} fogy le belőle.`) : null,
    x.mod === 'api' ? el('div', {}, 'A szolgáltató API-ja adja az egyenleget.') : null,
    x.orak_hatra != null ? el('div', {}, `A Hostman szerint ${Math.round(x.orak_hatra)} órára elég.`) : null,
    x.kemeny_limit != null ? el('div', {}, `A kemény limitnél (${kasszaPenz(x.kemeny_limit, 'USD')}) a szolgáltatások leállnak.`) : null,
    x.megjegyzes ? el('div', { class: 'halk' }, x.megjegyzes) : null].filter(Boolean);
  // a sor (név, összeg, állapot) és alatta az al-sor meg a bíbor teendő a summary-ben: becsukva is látszanak
  return el('details', { class: `kassza-sor${var_ ? ' var' : ''}`, open: nyitva && reszlet.length ? true : null,
    ontoggle: (ev) => { if (ev.target.open) KASSZA_NYITOTT.add(x.nev); else KASSZA_NYITOTT.delete(x.nev); } },
    el('summary', {},
      el('b', {}, x.nev),
      el('span', { class: 'kassza-osszeg' }, osszeg),
      allapotChip(x.n402 ? '402' : szintNev, x.n402 ? 'hiba' : szintFajta),
      al.length ? el('span', { class: 'kassza-al' }, al.join(' · ')) : null,
      x.kell ? el('span', { class: 'kassza-kell' }, x.kell) : null),
    reszlet.length ? el('div', { class: 'kassza-reszlet' }, reszlet) : null);
}

function kasszaBlokk(k) {
  if (!k) return null;
  const fej = el('div', { class: 'szakasz-cim' }, el('span', {}, 'Kassza'),
    k.var ? el('span', { class: 'szamlalo sarga', title: 'a te lépésedre vár (feltöltés vagy kézi egyenleg)' }, k.var) : null);
  const dom = (k.domainek || []).map((d) => el('div', { class: `kassza-domain${d.szint === 'veszely' || d.szint === 'figy' ? ' var' : ''}` },
    el('span', {}, d.nev),
    el('span', { class: 'halk', title: d.hiba || null }, d.lejar ? `lejár ${new Date(d.lejar * 1000).toLocaleDateString('hu-HU')} · ${Math.round(d.napok_hatra)} nap${d.forras === 'kezi' ? ' · kézi' : ''}`
      : 'lejárat ismeretlen (nincs RDAP)')));
  return el('section', { class: 'blokk' }, fej, el('div', { class: 'meroora kassza' },
    (k.sorok || []).length ? k.sorok.map(kasszaSor) : el('div', { class: 'ures' }, 'Nincs figyelt szolgáltató.'),
    dom.length ? el('div', { class: 'kassza-domainek' }, dom) : null,
    el('div', { class: 'halk kassza-lab' }, `Riasztás ${(k.kuszobok || [7, 3]).join(' és ')} napnál, 402-nél azonnal · napi kör ${k.kor_ora ?? 9}:00 után`
      + (k.utolso_kor ? ` · utoljára ${kasszaIdo(k.utolso_kor)}` : ' · még nem futott')),
    k.pg === false ? el('div', { class: 'tanulo-figy' }, '⚠ Nincs Postgres: a Kassza csak memóriában él — újraindításkor elvész.') : null,
    k.bekapcsolva === false ? el('div', { class: 'tanulo-figy' }, 'A Kassza ki van kapcsolva (KASSZA=0).') : null));
}

// A stratégiai mód (Opus) napi kerete (2026-11-24, strategiai.py): ma mennyi ment el belőle.
function strategiaiSor(s) {
  if (!s) return null;
  const arany = s.keret_usd ? Math.min(1, s.koltes_usd / s.keret_usd) : 0;
  return el('div', { class: 'strategiai-keret', style: 'margin-top:8px' },
    el('div', {}, '🎖 Stratégiai mód ma: ', el('b', {}, `$${Number(s.koltes_usd).toFixed(2)}`),
      ` / $${Number(s.keret_usd).toFixed(2)} · ${s.hivasok} hívás`, s.kimerult ? ' · ⚠ a napi keret elfogyott' : ''),
    el('div', { class: 'sav' }, el('i', { class: arany > 0.9 ? 'forro' : arany > 0.7 ? 'meleg' : '', style: `width:${(arany * 100).toFixed(1)}%` })));
}

// TANULÓ (11-29, Opus-prompt 01/7): a kör-nyomokból tanult szintválasztó — mód, nyomok, eltérés a kézi szinttáblától
// a jelentés szövegével. Csak olvasás: az élesítés (`TANULO_MOD=el`) a Kommandant döntése, nem a kártyáé; ezért
// nincs rajta gomb. Az eltérés a döntésedre vár (bíbor jel), amíg a tanuló nem éles.
const TANULO_MOD = {
  arnyek: ['Árnyék', 'csak figyel és jelent; a kézi tábla dönt.'],
  ki: ['Ki', 'nem szól bele; a kézi tábla dönt.'],
  el: ['Éles', 'a javaslata érvényes; a védett osztályok lejjebb nem mennek.'],
};
const TANULO_IRANY = { le: ['↓', 'az olcsóbb szint mérten elég'], fel: ['↑', 'a magasabb szint mérten kell'], fel_proba: ['↑?', 'a magasabb szint próbára'] };
const darab = (x) => Number(x || 0).toLocaleString('hu-HU');
const osztalyNev = (o) => String(o || '').replace('|', ' · ');

function tanuloPenz(usd) {
  const v = Number(usd || 0);
  if (!v) return null;
  return v > 0 ? `Megtakarítás körönként: $${v.toFixed(4)}` : `Többletköltés körönként: $${(-v).toFixed(4)}`;
}

function tanuloElteres(d) {
  const [nyil, mit] = TANULO_IRANY[d.irany] || ['·', ''];
  const penz = tanuloPenz(d.megtakaritas_usd);
  return el('li', { class: 'tanulo-elteres' },
    el('div', { class: 'tanulo-sor' },
      el('span', { class: 'tanulo-nyil', role: 'img', 'aria-label': mit || 'eltérés', title: mit }, nyil),
      el('b', {}, osztalyNev(d.osztaly)),
      el('span', { class: 'tanulo-szint' }, `${SZINT_NEV[d.tabla_szint] || d.tabla_szint} → ${SZINT_NEV[d.javasolt] || d.javasolt}`)),
    d.indok ? el('div', { class: 'tanulo-indok' }, d.indok) : null,
    penz ? el('div', { class: 'tanulo-penz' }, penz) : null);
}

function tanuloBlokk(t) {
  const fej = el('div', { class: 'szakasz-cim' }, 'Tanuló');
  if (!t) return el('section', { class: 'blokk' }, fej, el('div', { class: 'ures' }, 'A tanuló állapota most nem olvasható.'));
  const [modNev, modMit] = TANULO_MOD[t.mod] || [t.mod || 'ismeretlen mód', ''];
  const vj = t.visszajelzes_30nap || {};
  const elteresek = t.elteresek || [];
  const gyanus = t.gyanus || [];
  const nodes = [
    el('div', { class: 'tanulo-mod' }, el('b', {}, `${modNev}: `), modMit,
      t.felfedezes ? el('span', { class: 'halk' }, ` Felfedezés: a körök ${t.felfedezes}%-a egy szinttel lejjebb fut.`) : null),
    t.pg === false ? el('div', { class: 'tanulo-figy' }, '⚠ Nincs Postgres: a nyom csak memóriában él — újraindításkor elvész.') : null,
    el('div', { class: 'tanulo-szamok' }, `${darab(t.nyomok_30nap)} nyom (30 nap) · ebből ${darab(t.minositett_30nap)} minősített · 👍 ${darab(vj.plusz)} · 👎 ${darab(vj.minusz)}`),
  ];
  if (!t.osztalyok && !elteresek.length && !gyanus.length) {
    nodes.push(el('div', { class: 'ures' }, 'Még nincs elég nyom.'));
  } else {
    const donteseVar = t.mod !== 'el';
    if (elteresek.length) {
      nodes.push(el('div', { class: 'tanulo-cim' }, el('span', {}, `Eltérés a kézi táblától: ${elteresek.length}`),
        donteseVar ? allapotChip('Döntésedre vár', 'var') : allapotChip('Érvényben', 'semleges')));
      nodes.push(el('ul', { class: `tanulo-lista${donteseVar ? ' var' : ''}` }, elteresek.map(tanuloElteres)));
    } else {
      nodes.push(el('div', { class: 'tanulo-szamok' }, 'Nincs eltérés a kézi táblától.'));
    }
    if (gyanus.length) {
      nodes.push(el('ul', { class: 'tanulo-lista' }, gyanus.map((g) => el('li', { class: 'tanulo-gyanus' },
        '⚠ Gyanús: ', el('b', {}, osztalyNev(g.osztaly)), g.indok ? ` — ${g.indok}` : ''))));
    }
  }
  nodes.push(el('div', { class: 'halk' }, t.keszult
    ? `A tábla készült: ${relativ(t.keszult)} · ${darab(t.osztalyok)} osztály, ${darab(t.nyomok)} nyomból`
    : 'A tábla még nem készült el; éjjel 03:30-kor frissül.'));
  if (t.jelentes && t.osztalyok) {
    nodes.push(el('details', { class: 'tanulo-jelentes' }, el('summary', {}, 'A jelentés szövege'),
      el('div', { class: 'tanulo-jelentes-szoveg' }, t.jelentes)));
  }
  return el('section', { class: 'blokk' }, fej, el('div', { class: 'meroora tanulo' }, nodes));
}

// ── ADATFORRÁSOK (2026-11-29, Opus-prompt 05) ─────────────────
// A Kommandant külső szolgáltatásai a Bridge keresőjében (`sajat_adat`): forrásonként a dokumentumszám, az utolsó
// szinkron, a hiba; Csatlakoztatás, Szinkron most, Leválasztás. Ami a Kommandant jelenlétét kéri (kulcs, fiók, OAuth),
// bíbor. A titok mezője küldéskor azonnal ürül; az OAuth-link csak ide jön, új lapon nyílik.
const AD_MOD = { futar: 'a futáron át, a gépedről', oauth: 'Google-belépéssel', token: 'integrációs kulccsal', jelszo: 'alkalmazásjelszóval', lista: 'hírfolyam-címekkel' };
const oraPercJovo = (iso) => (iso ? new Date(ms(iso)).toLocaleTimeString('hu-HU', { hour: '2-digit', minute: '2-digit' }) : '');

function adatRajzol(m) {
  const lap = el('div', { class: 'mt-lap ad-lap' });
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'A külső szolgáltatásaid a Bridge keresőjében. '),
    'Claus a „sajat_adat” eszközzel keres bennük — csak Claude-modell látja, a kínaiak nem. A tudásbázisod a gépeden marad, és a munkádról szól; ez a kettő nem keveredik.',
    el('div', { class: 'halk' }, `${m.osszes || 0} dokumentum · tár: ${m.pg ? 'Postgres' : 'memória — újraindításkor elvész'} · szinkron ${m.periodus_perc || 30} percenként, egymás után`
      + (m.szinkron_ki ? ' · most KI (ADAT_SZINKRON=0)' : ''))));
  if (!m.szef?.nyitva) {
    lap.append(el('div', { class: 'szef-zarva' }, el('b', {}, 'A széfkulcs hiányzik — a te döntésed. '),
      'Token és jelszó csak vele menthető (SZEF_KULCS: te hozod létre, és te őrzöd a másolatát). Addig a gépedről jövő jegyzetek és a hírfolyamok mennek.'));
  }
  lap.append(el('div', { class: 'ad-lista' }, (m.forrasok || []).map(adForras)));
  S.ref.atirat.replaceChildren(lap);
}

async function adKuld(ut, body, gomb) {
  if (gomb) gomb.disabled = true;
  try {
    const j = await api(ut, { method: 'POST', body });
    if (j?.link) {
      window.open(j.link, '_blank', 'noopener');
      ertesit(j.uzenet || 'Megnyitottam az engedélyező lapot.');
    } else ertesit(j?.uzenet || 'Rendben.');
    tortenetBetolt().catch(hibaKezel);
    frissit({}).catch(() => {});
  } catch (e) { hibaKezel(e); } finally { if (gomb) gomb.disabled = false; }
}

function adForras(f) {
  const allapot = !f.be ? 'nincs csatlakoztatva'
    : f.hiba ? `a legutóbbi szinkron hibás: ${f.hiba}`
      : f.fut ? 'a szinkron fut a gépeden…'
        : f.utolso_szinkron ? `utolsó szinkron: ${relativ(f.utolso_szinkron)}` : 'az első szinkronra vár';
  const kov = f.be && f.kovetkezo ? ` · következő: ${oraPercJovo(f.kovetkezo)}` : '';
  const gombok = el('div', { class: 'gomb-sor' });
  let urlap = null;
  if (f.be) {
    gombok.append(
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (ev) => adKuld('/api/ui/adat/szinkron', { nev: f.nev }, ev.target) }, 'Szinkron most'),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', onclick: (ev) => {
        if (!confirm(`Leválasztod: ${f.cim}? A ${f.darab} dokumentum és a belépés törlődik a Bridge-ből.`)) return;
        adKuld('/api/ui/adat/levalaszt', { nev: f.nev }, ev.target);
      } }, 'Leválasztás'));
  } else if (f.mod === 'token' || f.mod === 'jelszo' || f.mod === 'lista') {
    const mezo = (cimke, attrs) => el('label', { class: 'urlap-mezo' }, cimke, el(attrs.tag || 'input', attrs));
    urlap = el('form', { class: 'urlap szef-urlap ad-urlap', autocomplete: 'off' },
      f.mod === 'token' ? mezo('A Notion-integráció kulcsa (Notion → Beállítások → Kapcsolatok → Integrációk)', { name: 'token', type: 'password', required: true, autocomplete: 'off' }) : null,
      f.mod === 'jelszo' ? el('div', { class: 'urlap-sor' }, mezo('E-mail-cím', { name: 'email', required: true, inputmode: 'email' }),
        mezo('Alkalmazásjelszó', { name: 'jelszo', type: 'password', required: true, autocomplete: 'new-password' })) : null,
      f.mod === 'lista' ? mezo('Hírfolyam-címek, soronként egy (https://…)', { tag: 'textarea', name: 'feeds', required: true, rows: '3', spellcheck: 'false' }) : null,
      el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-fo', type: 'submit' }, 'Csatlakoztatás')));
    urlap.addEventListener('submit', (ev) => {
      ev.preventDefault();
      const d = Object.fromEntries(new FormData(urlap));
      if (urlap.token) urlap.token.value = '';
      if (urlap.jelszo) urlap.jelszo.value = '';            // a titok azonnal ki a mezőből
      adKuld('/api/ui/adat/csatlakoztat', { nev: f.nev, ...d }, urlap.querySelector('button[type=submit]'));
    });
  } else {
    gombok.append(el('button', { class: 'gomb gomb-fo', type: 'button', onclick: (ev) => adKuld('/api/ui/adat/csatlakoztat', { nev: f.nev }, ev.target) },
      f.mod === 'oauth' ? (f.belepes ? 'Csatlakoztatás (a meglévő Google-belépéssel)' : 'Csatlakoztatás') : 'Bekapcsolom'));
  }
  const hiany = (f.hianyzik || []).filter((h) => h.mi !== 'megjegyzés');
  const megj = (f.hianyzik || []).filter((h) => h.mi === 'megjegyzés');
  return el('section', { class: `ad-forras${f.be ? ' be' : ''}${f.be && f.hiba ? ' hibas' : ''}` },
    el('div', { class: 'ad-fej' },
      el('div', { class: 'szef-nev' }, el('b', {}, f.cim), el('span', { class: 'halk' }, `${f.leiras} · ${AD_MOD[f.mod] || f.mod}`)),
      el('span', { class: 'ad-szam', title: 'dokumentum a Bridge keresőjében' }, `${f.darab} dok.`)),
    el('div', { class: `ad-allapot${f.be && f.hiba ? ' hiba' : ''}` }, allapot + kov,
      f.fiok ? el('span', { class: 'halk' }, ` · fiók: ${f.fiok}`) : null,
      f.belepes_forras === 'GOOGLE_TOKEN_JSON' ? el('span', { class: 'halk' }, ' · a meglévő Google-belépéssel (nem kell újra belépned)') : null,
      f.nyilvanos ? el('span', { class: 'chip', title: 'nyilvános forrás: a találata kínai modellnek is mehet' }, 'nyilvános') : null),
    f.feeds?.length ? el('div', { class: 'halk ad-feeds' }, f.feeds.join(' · ')) : null,
    hiany.length ? el('ul', { class: 'ad-hiany' }, el('li', { class: 'ad-hiany-cim' }, 'Ami hozzá kell — a te lépésed:'),
      hiany.map((h) => el('li', {}, el('b', {}, h.mi), ' — ', h.teendo))) : null,
    megj.length ? el('div', { class: 'halk' }, megj.map((h) => h.teendo).join(' ')) : null,
    urlap, gombok.childElementCount ? gombok : null);
}

// ── ELŐKÉSZÍTÉS (2026-11-29, Opus-prompt 08/A) ────────────────
// A Bridge napközbeni előkészítése (elokeszites.py): változásra fut, és ahol nyitott teendőt talál, annak a kész munkája
// itt gyűlik — tervezet, bizonyíték (linkkel), határidő, állapot; ha kifelé hatna, a teendő a bizalmi kapu ítéletével
// (magától semmi nem fut le). Ami a Kommandant döntésére vár (a még meg nem nyitott ügy, a munkapadon váró javaslat, a
// csendes órák kérdése), bíbor (--needs); az elsődleges gomb — „Megnyitom” — arany (.gomb-fo, --accent).
const EK_DONTES = { kerdez: 'kérdezne tőled', fut: 'futna (állandó utasítás fedi)', elutasit: 'elutasítaná', biro: 'a bíró döntené' };
const ekIdo = (iso) => (iso ? new Date(ms(iso)).toLocaleString('hu-HU', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '');
function elokeszitesRajzol(m, kertId) {
  const lap = el('div', { class: 'mt-lap ek-lap' });
  const k = m.keret || {};
  const cs = m.csendes || {};
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Amit napközben előre megcsináltam. '),
    'Ha a leveleidben, a naptáradban, a saját adatforrásaidban vagy a feladataidban valami változik, megnézem, van-e belőle teendőd — és ha van, a kész munka itt vár. Kifelé semmit nem teszek: ami küldést kívánna, abból javaslat lesz.',
    el('div', { class: 'halk' }, `mód: ${m.mod_nev} · e hónap $${(k.usd || 0).toFixed(2)} / $${(k.keret || 5).toFixed(0)}`
      + (k.foglalt ? ` (+$${k.foglalt.toFixed(2)} folyamatban)` : '') + ` · függőben: ${m.fuggo || 0} tétel · bizalmi kapu: ${m.bizalom_nev || m.bizalom}`)));
  if (m.mod === 'arnyek') {
    lap.append(el('div', { class: 'ek-sav' }, el('b', {}, 'Árnyékfutás. '),
      'Értesítést nem küldök: az ügyek itt gyűlnek, és mindegyiken látod, mit küldtem volna. Egy hét után te döntesz az élesítésről (ELOKESZITES=el).'));
  }
  if (!cs.beallitva) {
    lap.append(el('div', { class: 'szef-zarva' }, el('b', {}, 'A csendes óráid még nincsenek megadva — a te döntésed. '),
      'Amíg nincsenek, éles módban sem küldök értesítést; a kabinban minden ugyanígy vár. Megadása: ELOKESZITES_CSENDES=ÓÓ:PP-ÓÓ:PP.'));
  } else {
    lap.append(el('div', { class: 'halk ek-csendes' }, `csendes órák: ${cs.ertek}${cs.most ? ' · most csend van: az értesítés és az új felmérés vár' : ''}`));
  }
  lap.append(ekMeres(m.meres || {}));
  const er = erBlokk(m.erintettseg);
  if (er) lap.append(er);
  lap.append(el('div', { class: 'ek-forrasok' }, (m.forrasok || []).map((f) => el('span', {
    class: `chip${f.hiba && !f.nincs ? ' ek-hiba' : ''}`, title: f.hiba || `${f.periodus_perc} percenként nézem, modell nélkül`,
  }, `${f.cim}: ${f.nincs ? 'nincs bekötve' : f.hiba ? 'hiba' : f.utolso_siker ? `nézve ${relativ(f.utolso_siker)}` : 'első nézésre vár'}`))));
  const ugyek = m.ugyek || [];
  const elo = ugyek.filter((u) => u.allapot === 'nyitott' || u.allapot === 'halasztva');
  const zart = ugyek.filter((u) => u.allapot === 'lezarva' || u.allapot === 'elvetve');
  if (!elo.length) lap.append(el('div', { class: 'ures' }, 'Most nincs nyitott előkészített ügy. Ha egy levélből, eseményből vagy feladatból teendőd lesz, itt találod a kész munkát.'));
  lap.append(el('div', { class: 'ek-lista' }, elo.map((u) => ekUgy(u, String(u.id) === String(kertId || '')))));
  if (zart.length) {
    lap.append(el('details', { class: 'ek-zart', open: zart.some((u) => String(u.id) === String(kertId || '')) || null },
      el('summary', {}, `Lezárt és elvetett (${zart.length})`),
      el('div', { class: 'ek-lista' }, zart.map((u) => ekUgy(u, String(u.id) === String(kertId || ''))))));
  }
  S.ref.atirat.replaceChildren(lap);
  if (kertId) lap.querySelector(`[data-ugy="${CSS.escape(String(kertId))}"]`)?.scrollIntoView({ block: 'start' });
}
function ekMeres(me) {
  const stat = (ertek, cimke, var_ = false) => el('div', { class: `ek-stat${var_ ? ' var' : ''}` }, el('b', {}, String(ertek)), el('span', {}, cimke));
  return el('div', {},
    el('div', { class: 'ek-meres' },
      stat(me.keszult || 0, `ügy készült (${me.nap || 14} nap)`), stat(me.megnyitott || 0, 'megnyitottad'),
      stat(me.elvetett || 0, 'nem kellett', me.javitando), stat(`${Math.round((me.elvetesi_arany || 0) * 100)}%`, 'elvetési arány', me.javitando),
      stat(`$${(me.usd || 0).toFixed(2)}`, `${me.hivasok || 0} modellhívás`), stat(me.utolso_ora_hivasok || 0, 'hívás az elmúlt órában')),
    me.javitando ? el('div', { class: 'ej-figyel' }, el('b', {}, 'Javítandó: '),
      'két hét után az előkészítések több mint fele nem kellett. A szűrőt és a megfigyelő promptját javítom; az új változat csak a tanuló kapujának igenjével marad.') : null,
    me.valtozas ? el('div', { class: 'halk' }, `A promptváltás ítélete (${me.valtozas.cel}): ${me.valtozas.ok ? 'marad' : 'nem marad'} — ${me.valtozas.indok}`) : null);
}
function ekUgy(u, nyitva) {
  const terv = el('details', { class: 'ek-tervezet', open: nyitva || null }, el('summary', {}, 'A kész munka'),
    el('div', { class: 'ek-md', html: md(u.tervezet || '') }));
  const kartya = el('section', { class: `ek-ugy ${u.allapot}${u.var_dontesre ? ' var' : ''}`, 'data-ugy': String(u.id) });
  const gombok = el('div', { class: 'gomb-sor' });
  if (u.allapot === 'nyitott' || u.allapot === 'halasztva') {
    gombok.append(
      el('button', { class: 'gomb gomb-fo', type: 'button', title: 'A kész munka itt nyílik meg', onclick: (ev) => {
        terv.open = true;
        terv.scrollIntoView({ block: 'nearest' });
        if (!u.megnyitva) { u.megnyitva = true; kartya.classList.remove('var'); ekKuld(u.id, 'megnyit', ev.currentTarget, { csendes: true }); }
      } }, 'Megnyitom'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Holnap újra elém kerül', onclick: (ev) => ekKuld(u.id, 'halaszt', ev.currentTarget) }, 'Halaszd'),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', title: 'Lezárom; csak valóban új fejleményre hozom vissza', onclick: (ev) => ekKuld(u.id, 'elvet', ev.currentTarget) }, 'Nem kell'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Ebből a fajtából kevesebbet készítek elő (az ügy nyitva marad)', onclick: (ev) => ekKuld(u.id, 'kevesebb', ev.currentTarget) }, 'Kevesebb ilyet'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Elintézted: lezárom', onclick: (ev) => ekKuld(u.id, 'lezar', ev.currentTarget) }, 'Kész'));
  } else {
    gombok.append(el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (ev) => ekKuld(u.id, 'ujranyit', ev.currentTarget) }, 'Újranyitom'));
  }
  const t = u.teendo;
  const teendo = t ? el('div', { class: `ek-teendo${t.draft_id ? ' var' : ''}` },
    el('b', {}, `Teendő: ${t.muvelet_nev}${t.cimzett ? ` → ${t.cimzett}` : ''}. `),
    t.miert ? `${t.miert} ` : '',
    t.feladat?.id ? el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'A teendő a feladat-főkönyvben: a lépése a bizalmi kapun megy',
      onclick: () => { ir('kabin.fk_nyit', Number(t.feladat.id)); fokonyvLinkNyit(); } }, `Feladat ${t.feladat.jel || `#F${t.feladat.id}`} ›`)
    : t.draft_id ? el('span', {}, `Javaslat a munkapadon (#${t.draft_id}): ott döntesz, magától nem fut le.`)
      : t.dontes ? el('span', { class: 'halk' }, `${t.arnyek ? 'A bizalmi kapu árnyékban ' : 'A bizalmi kapu '}${EK_DONTES[t.dontes] || t.dontes}${t.indok ? ` — ${t.indok}` : ''}. Nem futott le.`)
        : el('span', { class: 'halk' }, 'Még a kapu előtt. Nem futott le.'),
    t.hiba ? el('span', { class: 'halk' }, ` ${t.hiba}`) : null) : null;
  const e = u.ertesites || {};
  // a DOM `append` a null-t „null” szövegként írná ki: a hiányzó részek kimaradnak
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, `#E${u.id}`), el('b', {}, u.cim),
      el('span', { class: 'chip' }, u.fajta_nev), u.surgos ? el('span', { class: 'chip ek-surgos' }, 'sürgős') : null,
      u.hatarido ? el('span', { class: 'chip ek-hatarido', title: 'a forrás szerinti határidő' }, `határidő: ${ekIdo(u.hatarido)}`) : null,
      u.allapot !== 'nyitott' ? el('span', { class: 'chip' }, u.allapot === 'halasztva' && u.halasztva_ig ? `halasztva ${ekIdo(u.halasztva_ig)}-ig` : u.allapot_nev) : null,
      el('span', { class: 'halk ek-ido' }, relativ(u.frissitve))),
    el('div', { class: 'ek-megall' }, u.megallapitas),
    (u.bizonyitek || []).length ? el('div', { class: 'ek-biz' }, el('span', { class: 'halk' }, 'Bizonyíték:'),
      u.bizonyitek.map((b) => (b.link
        ? el('a', { class: 'chip', href: b.link, target: '_blank', rel: 'noopener noreferrer', title: `${b.forras_nev}: megnyitás` }, `${b.forras_nev} · ${b.cim || b.id}`)
        : el('span', { class: 'chip' }, `${b.forras_nev} · ${b.cim || b.id}`)))) : null,
    teendo,
    el('div', { class: `ek-ert${e.allapot === 'var' || e.allapot === 'bizonytalan' ? ' var' : ''}`, title: e.elonezet || '' },
      e.szoveg || '', e.ido ? ` · ${relativ(e.ido)}` : ''),
    terv, gombok].filter(Boolean));
  return kartya;
}
async function ekKuld(id, muvelet, gomb, { csendes = false } = {}) {
  if (gomb) gomb.disabled = true;
  try {
    const j = await api('/api/ui/elokeszites/dont', { method: 'POST', body: { id, muvelet } });
    if (!csendes) {
      ertesit(j?.uzenet || 'Rendben.');
      tortenetBetolt().catch(hibaKezel);
    }
    frissit({}).catch(() => {});
  } catch (e) { hibaKezel(e); } finally { if (gomb) gomb.disabled = false; }
}

// ── ÉRINTETTSÉG (2026-11-30, Opus-prompt 15) ──────────────────
// Az előkészítés lapján, a jelzések fölött: a figyelt horgok (jogszabályhely + §, a forrásirat vagy az ügy, meddig él,
// figyelhető-e) és a friss találatok (mi változott, mikortól, a megítélés a szó szerinti idézettel). A jelzés maga ügy a
// listában (forrás: Érintettség). Ami nem figyelhető (rendelet), bíbor betűvel: a Kommandant tudja meg.
const ER_ITELET = { erint: 'érinti', nem_erint: 'nem érinti', bizonytalan: 'bizonytalan' };
function erBlokk(er) {
  if (!er || !Array.isArray(er.horgok)) return null;
  const t = er.talalatok || [];
  const p = ((er.meres || {}).parok || {})['jogszabalyhely×lexonomics'] || {};
  const stat = (ertek, cimke, var_ = false) => el('div', { class: `ek-stat${var_ ? ' var' : ''}` }, el('b', {}, String(ertek)), el('span', {}, cimke));
  // alapból zárva: a jelzés maga ügy a listában (az a teendő); ez a rész a háttér — mit figyelek, és miért
  return el('details', { class: 'ek-zart er-blokk' },
    el('summary', {}, `⚖ Érintettség — ${er.elo || 0} figyelt jogszabályhely`
      + (er.nem_figyelheto ? ` (${er.nem_figyelheto} nem figyelhető)` : '') + ` · ${t.length} találat`),
    el('div', { class: 'halk er-bev' }, 'Az irataidban, a nyitott ügyeidben és a kérésedre hivatkozott §-okat figyelem a Lexonomicsban. '
      + 'Ha egy változik, megítélem, érinti-e az iratot; ha igen, a jelzés ügyként a listában vár. Jogi értelmezést nem adok.'),
    el('div', { class: 'halk' }, `mód: ${er.mod_nev || er.mod} · tár: ${er.tartos ? 'Postgres' : 'memória (újraindulásig)'} · küszöb: ${er.kuszob || 1} szó`
      + ` · illesztő: ${(er.illesztok || []).filter((x) => x.reteg).map((x) => `${x.fajta_nev} → ${x.reteg_nev}`).join(', ') || '—'}`
      + ` · a többi horogfajta (cég, entitás, hely, ticker, dátum, tárgy) illesztője a következő párokban jön`),
    el('div', { class: 'ek-meres' }, stat(p.talalat || 0, `találat (${(er.meres || {}).nap || 28} nap)`),
      stat(p.erint || 0, 'érinti'), stat(p.bizonytalan || 0, 'bizonytalan'), stat(p.nem_erint || 0, 'nem érinti'),
      stat(p.megnyitott || 0, 'megnyitottad'), stat(p.elvetett || 0, 'nem kellett', p.zaj)),
    p.zaj ? el('div', { class: 'ej-figyel' }, el('b', {}, 'Tartósan zaj: '), p.javaslat || '') : null,
    el('div', { class: 'szakasz-cim' }, 'Figyelt jogszabályhelyek'),
    er.horgok.length ? el('div', { class: 'er-lista' }, er.horgok.map(erHorog))
      : el('div', { class: 'ures' }, 'Még nincs horog. Új irat, egy nyitott ügy vagy a szavad („figyeld a Ptk. 6:163-at”) hozza.'),
    t.length ? el('div', { class: 'szakasz-cim' }, 'Találatok') : null,
    t.length ? el('div', { class: 'er-lista' }, t.map(erTalalat)) : null);
}
function erHorog(h) {
  const f = h.forras || {};
  return el('div', { class: `er-sor ${h.allapot}`, title: (h.tortenet || []).map((x) => `${relativ(x.ido)}: ${x.mi}`).join('\n') },
    el('span', { class: 'ek-szam' }, h.jel), el('b', {}, h.hivatkozas),
    el('span', { class: 'chip' }, h.allapot_nev),
    f.link && /^(https?:|\/)/.test(f.link)
      ? el('a', { class: 'chip', href: f.link, target: '_blank', rel: 'noopener noreferrer', title: `${f.fajta_nev}: megnyitás` }, `${f.fajta_nev} · ${f.cim}`)
      : el('span', { class: 'chip' }, f.cim && f.cim !== f.fajta_nev ? `${f.fajta_nev} · ${f.cim}` : f.fajta_nev),
    el('span', { class: 'halk' }, `${h.tol || '?'} → ${h.ig || 'nyitott'}`),
    el('span', { class: `chip${h.fedes === 'nincs' ? ' er-nincs' : ''}`, title: h.fedes_ok || h.fedes_nev }, h.fedes === 'nincs' ? 'nem figyelhető' : h.fedes === 'law_events' ? 'law_events' : 'időállapotok'),
    el('span', { class: 'halk er-miert' }, h.modszer_nev + (h.lezaras_ok ? ` · ${h.lezaras_ok}` : '')));
}
function erTalalat(x) {
  return el('div', { class: `er-sor ${x.itelet || 'uj'}` },
    el('span', { class: 'ek-szam' }, x.horog), el('b', {}, `${x.hivatkozas} · ${x.nap}`),
    el('span', { class: `chip${x.itelet === 'erint' ? ' er-erint' : ''}` }, ER_ITELET[x.itelet] || 'megítélésre vár'),
    el('span', { class: 'halk' }, `${x.valtozas} (${x.meret} szó) → ${x.irat}`),
    x.forras ? el('a', { class: 'chip', href: x.forras, target: '_blank', rel: 'noopener noreferrer', title: 'a változás forrása (NJT)' }, 'NJT') : null,
    x.indok ? el('div', { class: 'er-indok' }, x.indok, x.idezet ? el('q', {}, x.idezet) : null) : null);
}

// ── LEJÁRATOK (2026-11-30, Opus-prompt 12/2) ──────────────────
// Az irattár (irattar.py): a feltöltésekből, a levélmellékletekből és a saját adatforrásokból kiolvasott lejáratok, dátum
// szerint. Minden kártyán a típus, a dátum, a forrásirat (linkkel), az idézet és a környezete, a bizonyosság és az
// emlékeztető. Ami a Kommandant döntésére vár — a kérdés (nem biztos) és a függő naptár-javaslat —, bíbor (--needs); az
// elsődleges gomb arany (.gomb-fo): „Jó a dátum” a kérdésnél, „Beírom a naptárba” a javaslatnál (a meglévő draft_dont
// úton; magától semmi nem kerül a naptárba).
const LJ_FAJTA = { feltoltes: 'feltöltés', level: 'levélmelléklet', level_kep: 'levél képmelléklete', adat: 'adatforrás' };
const ljNap = (n) => (n === 0 ? 'ma' : n === 1 ? 'holnap' : n < 0 ? `${-n} napja` : `${n} nap múlva`);
function lejaratokRajzol(m, kertId) {
  const lap = el('div', { class: 'mt-lap ek-lap' });
  const cs = m.csendes || {};
  const f = m.forras || {};
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Az irataidból kiolvasott lejáratok. '),
    'Ha feltöltesz egy iratot, mellékletes levél jön, vagy egy saját dokumentumod változik, kiolvasom belőle a lejáratot — előbb kóddal, és csak ha az semmit nem talál, modellel. Ami nem biztos, azt megkérdezem. Naptárba csak az igened ír.',
    el('div', { class: 'halk' }, `mód: ${m.mod_nev} · átnézett irat: ${m.atnezett || 0}`
      + (m.utolso_atnezes ? ` (utoljára ${relativ(m.utolso_atnezes)})` : '') + ` · sorban: ${m.fuggo || 0}`
      + ` · ${f.nincs ? 'az iratforrás nincs bekötve' : f.hiba ? `forráshiba: ${f.hiba}` : f.utolso_siker ? `forrás nézve ${relativ(f.utolso_siker)}` : 'első nézésre vár'}`
      + ` · ${f.periodus_perc || 15} percenként · ${m.tartos ? 'Postgres' : 'memória (újraindulásig)'}`)));
  if (m.mod === 'arnyek') {
    lap.append(el('div', { class: 'ek-sav' }, el('b', {}, 'Árnyékfutás. '),
      'Értesítést nem küldök: a lejáratok itt gyűlnek, és mindegyiken látod, mit küldtem volna. A naptár-javaslatot itt vagy a munkapadon hagyhatod jóvá.'));
  }
  if (cs.beallitva) lap.append(el('div', { class: 'halk ek-csendes' }, `csendes órák: ${cs.ertek} — akkor csak a ma vagy holnap lejáróról szólok${cs.most ? ' · most csend van' : ''}`));
  const lista = m.lejaratok || [];
  const elo = lista.filter((x) => ['kerdes', 'javaslat', 'naptarban'].includes(x.allapot));
  const zart = lista.filter((x) => ['elvetve', 'lejart'].includes(x.allapot));
  const var_ = elo.filter((x) => x.var_dontesre).length;
  if (var_) lap.append(el('div', { class: 'szef-zarva' }, el('b', {}, `${var_} lejárat vár a döntésedre. `),
    'A kérdésnél nézd meg az idézetet: jó-e a dátum. A javaslatnál egy kattintás, és beírom a naptárba az emlékeztetővel.'));
  if (!elo.length) lap.append(el('div', { class: 'ures' }, m.atnezett ? 'Az átnézett iratokban most nincs közelgő lejárat.' : 'Még egy iratot sem néztem át: amíg nem jön új irat, a lejárataidról nem tudok — ez ismeretlen, nem „nincs”.'));
  lap.append(el('div', { class: 'ek-lista' }, elo.map((x) => ljKartya(x, String(x.id) === String(kertId || '')))));
  if (zart.length) {
    lap.append(el('details', { class: 'ek-zart', open: zart.some((x) => String(x.id) === String(kertId || '')) || null },
      el('summary', {}, `Elvetett és lejárt (${zart.length})`),
      el('div', { class: 'ek-lista' }, zart.map((x) => ljKartya(x, String(x.id) === String(kertId || ''))))));
  }
  const iratok = m.iratok || [];
  if (iratok.length) {
    lap.append(el('details', { class: 'ek-zart lj-iratok' }, el('summary', {}, `Átnézett iratok (${iratok.length} a legutóbbiakból)`),
      el('div', { class: 'lj-irat-lista' }, iratok.map((i) => el('div', { class: 'lj-irat' },
        el('div', { class: 'ek-fej' },
          i.link ? el('a', { class: 'chip', href: i.link, target: '_blank', rel: 'noopener noreferrer', title: 'a forrásirat megnyitása' }, `${LJ_FAJTA[i.fajta] || i.fajta} · ${i.cim || i.ref}`)
            : el('span', { class: 'chip' }, `${LJ_FAJTA[i.fajta] || i.fajta} · ${i.cim || i.ref}`),
          i.modell ? el('span', { class: 'chip' }, 'modell is olvasta') : null,
          el('span', { class: 'halk ek-ido' }, i.ido ? relativ(new Date(i.ido * 1000).toISOString()) : '')),
        el('div', { class: 'halk' }, [
          (i.talalt || []).length ? `talált: ${(i.talalt || []).map((t) => `#L${t.id} ${m.tipusok?.[t.tipus] || t.tipus} ${t.datum}${t.biztos ? '' : ' (kérdés)'}`).join('; ')}` : 'lejáratot nem talált',
          (i.kiszurt || []).length ? ` · kiszűrve: ${(i.kiszurt || []).map((k) => `${k.datum || '?'} — ${k.ok}`).join('; ')}` : '',
          i.megjegyzes ? ` · ${i.megjegyzes}` : ''].join('')))))));
  }
  S.ref.atirat.replaceChildren(lap);
  if (kertId) lap.querySelector(`[data-lejarat="${CSS.escape(String(kertId))}"]`)?.scrollIntoView({ block: 'start' });
}
function ljKartya(x, nyitva) {
  const kartya = el('section', { class: `ek-ugy lj-kartya ${x.allapot}${x.var_dontesre ? ' var' : ''}`, 'data-lejarat': String(x.id) });
  const gombok = el('div', { class: 'gomb-sor' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const fc = x.forras || {};
  if (x.allapot === 'kerdes') {
    const mezo = el('input', { class: 'lj-datum', type: 'date', value: x.datum, 'aria-label': 'a helyes dátum' });
    gombok.append(
      el('button', { class: 'gomb gomb-fo', type: 'button', title: 'A dátum jó: naptár-javaslat lesz belőle (még nem írom be)', onclick: (ev) => ljKuld(x.id, 'jo', ev.currentTarget, hiba) }, 'Jó a dátum'),
      el('span', { class: 'lj-mas' }, mezo, el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Ezzel a dátummal lesz javaslat', onclick: (ev) => ljKuld(x.id, 'datum', ev.currentTarget, hiba, mezo.value) }, 'Más a dátum')),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', title: 'Nem lejárat: nem kerül a naptárba', onclick: (ev) => ljKuld(x.id, 'nem', ev.currentTarget, hiba) }, 'Nem lejárat'));
  } else if (x.allapot === 'javaslat' && x.draft_id && x.draft_statusz === 'pending') {
    gombok.append(
      el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Beírom a naptárba, emlékeztetővel', onclick: (ev) => ljNaptar(x, 'approve', ev.currentTarget, hiba) }, 'Beírom a naptárba'),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', title: 'Nem kerül a naptárba', onclick: (ev) => ljNaptar(x, 'reject', ev.currentTarget, hiba) }, 'Nem kell'));
  } else if (x.allapot === 'javaslat' && !x.draft_id) {
    // a javaslat sora nem jött létre (adatbázis-hiba): újra kérhető
    gombok.append(el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Naptár-javaslat ebből a lejáratból', onclick: (ev) => ljKuld(x.id, 'jo', ev.currentTarget, hiba) }, 'Kérem a naptár-javaslatot'));
  } else if (x.allapot === 'javaslat' && x.draft_statusz === 'approved') {
    gombok.append(el('span', { class: 'halk' }, 'Jóváhagytad, de a beírás nem sikerült — a munkapadon újrapróbálható.'));
  }
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, x.jel), el('b', {}, x.tipus_nev),
      el('span', { class: 'chip ek-hatarido', title: x.datum }, x.datum_szoveg),
      el('span', { class: `chip${x.surgos ? ' ek-surgos' : ''}` }, ljNap(x.hatra)),
      el('span', { class: `chip lj-allapot ${x.allapot}` }, x.allapot_nev),
      el('span', { class: 'halk ek-ido' }, x.kiolvasva ? `kiolvasva ${relativ(x.kiolvasva)}` : '')),
    x.allapot === 'kerdes' ? el('div', { class: 'ek-teendo var' }, el('b', {}, 'Nem biztos: '), x.ok || 'kérdés', '. Jól olvastam?') : null,
    el('div', { class: 'ek-biz' }, el('span', { class: 'halk' }, 'Forrásirat:'),
      fc.link ? el('a', { class: 'chip', href: fc.link, target: '_blank', rel: 'noopener noreferrer', title: `${fc.fajta_nev}: megnyitás` }, `${fc.fajta_nev} · ${fc.cim || fc.ref}`)
        : el('span', { class: 'chip' }, `${fc.fajta_nev} · ${fc.cim || fc.ref}`),
      fc.targy ? el('span', { class: 'halk' }, `„${fc.targy}”`) : null,
      (x.tovabbi || []).length ? el('span', { class: 'halk' }, `+ ${(x.tovabbi || []).length} további irat`) : null),
    x.idezet ? el('blockquote', { class: 'lj-idezet' }, x.idezet) : null,
    x.kornyezet && x.kornyezet !== x.idezet ? el('details', { class: 'ek-tervezet', open: nyitva || null }, el('summary', {}, 'Az irat ezen a helyen'),
      el('div', { class: 'ek-md' }, x.kornyezet)) : null,
    el('div', { class: 'halk lj-meta' }, `${x.bizonyossag_nev} · ${x.modszer_nev} · emlékeztető: ${x.emlekezteto}`),
    x.ertesites ? el('div', { class: `ek-ert${x.ertesites.startsWith('az értesítés vár') ? ' var' : ''}`, title: x.ertesites_elonezet || '' }, x.ertesites) : null,
    gombok.childElementCount ? gombok : null, hiba].filter(Boolean));
  return kartya;
}
async function ljKuld(id, muvelet, gomb, hiba, datum = '') {
  gomb.disabled = true; hiba.hidden = true;
  try {
    const j = await api('/api/ui/lejaratok/dont', { method: 'POST', body: { id, muvelet, datum } });
    ertesit(j?.uzenet || 'Rendben.');
    await tortenetBetolt();
    frissit({}).catch(() => {});
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message; gomb.disabled = false;
  }
}
async function ljNaptar(x, dontes, gomb, hiba) {
  gomb.disabled = true; hiba.hidden = true;
  try {
    const j = await api('/api/ui/draft/dont', { method: 'POST', body: { id: x.draft_id, dontes } });
    const r = j.eredmeny || {};
    ertesit(dontes === 'reject' ? `${x.jel}: nem kerül a naptárba.` : r.status === 'created' ? `${x.jel} a naptárban, emlékeztetővel.` : `${x.jel}: jóváhagyva (${r.status || '?'}).`);
    await tortenetBetolt();
    frissit({}).catch(() => {});
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message; gomb.disabled = false;
  }
}

// ── EMBEREK (2026-11-30, Opus-prompt 12/6) ──────────────────
// A személyréteg (emberek.py): a személyek (azonosítók, utolsó kapcsolat forrással és időponttal, következő találkozó,
// az azonos nevű KÜLÖN személy), a nyitott ígéretek mindkét irányban (idézettel, forrással, határidővel), ki vár tőled
// választ, és a közelgő találkozók előzménye (helyben olvasható). Ami a Kommandant döntésére vár — az egyezési kérdés
// és a nem biztos ígéret —, bíbor (--needs); az elsődleges gomb arany (.gomb-fo). Üzenetet a lap nem küld.
const EM_FAJTA = { level: 'levél', naptar: 'naptár', adat: 'adatforrás', feladat: 'feladat-főkönyv', tanu: 'telefonhívás', ful: 'felvett megbeszélés' };
// a jövőbeli időpont (találkozó) nap és óra szerint — a `relativ` csak a múltra jó („most” lenne belőle)
const emIdopont = (iso) => (iso && ms(iso) > Date.now() + S.eltolas
  ? new Date(ms(iso)).toLocaleString('hu-HU', { month: 'short', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit' })
  : relativ(iso));
const emNap = (n) => (n === 0 ? 'ma' : n === 1 ? 'holnap' : n < 0 ? `${-n} napja lejárt` : `${n} nap múlva`);
function emLink(href, szoveg, title) {
  return href && /^(https?:)?\//.test(href)
    ? el('a', { class: 'chip', href, target: href.startsWith('/') ? null : '_blank', rel: 'noopener noreferrer', title: title || 'megnyitás' }, szoveg)
    : el('span', { class: 'chip' }, szoveg);
}
function emKapcsolat(k) {
  if (!k || !k.ido) return el('span', { class: 'halk' }, 'nincs adat');
  return el('span', { class: 'em-kapcsolat' }, el('span', { class: 'halk' }, `${relativ(k.ido)} · ${k.irany_nev || ''}`),
    emLink(k.link, `${k.fajta_nev} · ${k.cim || '(cím nélkül)'}`, 'a forrás megnyitása'));
}
function emberekRajzol(m, kertId) {
  const lap = el('div', { class: 'mt-lap ek-lap em-lap' });
  const f = m.forras || {};
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Az embereid: utolsó kapcsolat, ígéretek mindkét irányban, előzmény a találkozó előtt. '),
    'A leveleidből, a naptáradból, a saját adatforrásaidból és a feladatokból olvasom ki, előbb kóddal. Azonos nevű embereket soha nem vonok össze: ha két rekord ugyanaz lehet, megkérdezem. Üzenetet nem küldök.',
    el('div', { class: 'halk' }, `mód: ${m.mod_nev} · személy: ${m.osszes_szemely || 0} · átnézett: ${m.atnezett || 0}`
      + (m.utolso_atnezes ? ` (utoljára ${relativ(m.utolso_atnezes)})` : '') + ` · sorban: ${m.fuggo || 0}`
      + ` · ${f.nincs ? 'a forrás nincs bekötve' : f.hiba ? `forráshiba: ${f.hiba}` : f.utolso_siker ? `forrás nézve ${relativ(f.utolso_siker)}` : 'első nézésre vár'}`
      + ` · ${f.periodus_perc || 15} percenként · ${m.tartos ? 'Postgres' : 'memória (újraindulásig)'}`),
    el('div', { class: 'halk' }, `Amit nem látok: ${m.tanu || 'a telefonhívásokat'}.`)));
  const ker = m.kerdesek || [];
  const igeretek = m.igeretek || [];
  const igVar = igeretek.filter((x) => x.var_dontesre);
  const var_ = ker.length + igVar.length;
  if (var_) lap.append(el('div', { class: 'szef-zarva' }, el('b', {}, `${var_} dolog vár a döntésedre. `),
    'Az egyezési kérdésnél nézd meg a két címet: ugyanaz az ember-e. A nem biztos ígéretnél nézd meg az idézetet.'));
  if (ker.length) {
    lap.append(el('div', { class: 'szakasz-cim' }, `Ugyanaz az ember? (${ker.length})`),
      el('div', { class: 'ek-lista' }, ker.map(emKerdesKartya)));
  }
  const elozm = m.elozmenyek || [];
  if (elozm.length) {
    lap.append(el('div', { class: 'szakasz-cim' }, `Előzmény a találkozó előtt (${elozm.length})`),
      el('div', { class: 'ek-lista' }, elozm.map((u) => el('section', { class: 'ek-ugy em-elozmeny' },
        el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, `#E${u.id}`), el('b', {}, u.cim),
          u.hatarido ? el('span', { class: 'chip ek-hatarido' }, emIdopont(u.hatarido)) : null),
        el('div', {}, u.megallapitas),
        el('details', { class: 'ek-tervezet', open: true }, el('summary', {}, 'Az előzmény'),
          el('div', { class: 'ek-md', html: md(u.tervezet || '') })),
        el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Az előkészítés lapján: halasztás, lezárás',
          onclick: () => nezetValt({ tipus: 'elokeszites', id: String(u.id) }) }, 'Megnyitom az Előkészítésben'))))));
  }
  const var2 = m.valaszra_var || [];
  if (var2.length) {
    lap.append(el('div', { class: 'szakasz-cim' }, `Válaszra vár tőled (${var2.length})`),
      el('div', { class: 'lj-irat-lista' }, var2.map((v) => el('div', { class: 'lj-irat em-var' },
        el('div', { class: 'ek-fej' }, el('b', {}, `${v.szemely?.jel || ''} ${v.szemely?.nev || ''}`),
          emLink(v.link, `levél · ${v.targy || '(tárgy nélkül)'}`, 'a levélszál megnyitása'),
          el('span', { class: 'halk ek-ido' }, v.ido ? relativ(v.ido) : '')),
        v.idezet ? el('blockquote', { class: 'lj-idezet' }, v.idezet) : null))));
  }
  const nyitott = igeretek;
  lap.append(el('div', { class: 'szakasz-cim' }, `Nyitott ígéretek (${nyitott.length})`));
  if (!nyitott.length) lap.append(el('div', { class: 'ures' }, m.atnezett ? 'A látott forrásokban most nincs nyitott ígéret.' : 'Még semmit nem néztem át: az ígéreteidről nem tudok — ez ismeretlen, nem „nincs”.'));
  else lap.append(el('div', { class: 'ek-lista' }, nyitott.map(emIgeretKartya)));
  const szemelyek = m.szemelyek || [];
  lap.append(el('div', { class: 'szakasz-cim' }, `Személyek (${m.osszes_szemely || szemelyek.length})`));
  if (!szemelyek.length) lap.append(el('div', { class: 'ures' }, 'Még egy személyt sem láttam: amíg nem jön levél vagy találkozó, az embereidről nem tudok.'));
  else lap.append(el('div', { class: 'lj-irat-lista' }, szemelyek.map((x) => emSzemelyKartya(x, String(x.id) === String(kertId || '')))));
  S.ref.atirat.replaceChildren(lap);
  if (kertId) lap.querySelector(`[data-szemely="${CSS.escape(String(kertId))}"]`)?.scrollIntoView({ block: 'start' });
}
function emSzemelyKartya(x, nyitva) {
  const kartya = el('div', { class: `lj-irat em-szemely${nyitva ? ' kert' : ''}`, 'data-szemely': String(x.id) });
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, x.jel), el('b', {}, x.nev),
      ...(x.emailek || []).map((e) => el('span', { class: 'chip em-cim' }, e)),
      x.igeret_te ? el('span', { class: 'chip', title: 'a te nyitott ígéreteid felé' }, `te ígértél: ${x.igeret_te}`) : null,
      x.igeret_o ? el('span', { class: 'chip', title: 'az ő nyitott ígéretei feléd' }, `ő ígért: ${x.igeret_o}`) : null,
      (x.valaszra_var || []).length ? el('span', { class: 'chip em-var-chip' }, `válaszra vár: ${(x.valaszra_var || []).length}`) : null),
    el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'Utolsó kapcsolat:'), emKapcsolat(x.utolso)),
    x.kovetkezo ? el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'Következő találkozó:'),
      emLink(x.kovetkezo.link, `${x.kovetkezo.kezdet ? emIdopont(x.kovetkezo.kezdet) : ''} · ${x.kovetkezo.cim}`, 'a naptárban')) : null,
    ...(x.azonos_nevu || []).map((a) => el('div', { class: 'em-sor em-azonos' }, el('b', {}, 'Azonos vagy hasonló nevű, KÜLÖN személy: '),
      `${a.jel} ${a.nev}${(a.emailek || []).length ? ` (${a.emailek.join(', ')})` : ''}`)),
    (x.kapcsolatok || []).length > 1 ? el('details', { class: 'ek-zart', open: nyitva || null }, el('summary', {}, `Legutóbbi kapcsolatok (${x.kapcsolatok.length})`),
      el('div', { class: 'em-kapcsolatok' }, x.kapcsolatok.map((k) => el('div', { class: 'em-sor' }, emKapcsolat(k))))) : null,
  ].filter(Boolean));
  return kartya;
}
function emKerdesKartya(k) {
  const kartya = el('section', { class: 'ek-ugy em-kartya var', 'data-kerdes': String(k.id) });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const fel = (o, cim) => (o ? el('div', { class: 'em-fel' }, el('span', { class: 'halk' }, cim), el('b', {}, `${o.jel} ${o.nev}`),
    el('div', {}, (o.emailek || []).map((e) => el('span', { class: 'chip em-cim' }, e))),
    el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'utolsó:'), emKapcsolat(o.utolso))) : null);
  const gombok = k.fajta === 'nev'
    ? [el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Igen, ő az: ebből a forrásból ezentúl hozzá kötöm', onclick: (ev) => emKuld('kerdes', k.id, 'ugyanaz', ev.currentTarget, hiba) }, 'Igen, ő az'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Nem ő: nem kötöm hozzá, és nem kérdezem újra', onclick: (ev) => emKuld('kerdes', k.id, 'kulon', ev.currentTarget, hiba) }, 'Nem ő')]
    : [el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Egy ember: a két rekord egy lesz (a címek, a kapcsolatok, az ígéretek)', onclick: (ev) => emKuld('kerdes', k.id, 'ugyanaz', ev.currentTarget, hiba) }, 'Ugyanaz'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Két külön ember: külön maradnak, és nem kérdezem újra', onclick: (ev) => emKuld('kerdes', k.id, 'kulon', ev.currentTarget, hiba) }, 'Külön személy')];
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, k.jel),
      el('b', {}, k.fajta === 'nev' ? `„${k.nev}” — ő az?` : 'Ugyanaz az ember?'),
      el('span', { class: 'chip lj-allapot kerdes' }, 'a döntésedre vár'),
      el('span', { class: 'halk ek-ido' }, k.letrehozva ? relativ(k.letrehozva) : '')),
    el('div', { class: 'ek-teendo var' }, el('b', {}, 'Miért kérdezem: '), k.ok || '', '. Név alapján magától soha nem vonom össze.'),
    el('div', { class: 'em-vs' }, k.fajta === 'nev' ? el('div', { class: 'em-fel' }, el('span', { class: 'halk' }, 'csak név'), el('b', {}, k.nev),
      emLink(k.forras?.link, `${k.forras?.fajta_nev || ''} · ${k.forras?.cim || ''}`, 'a forrás megnyitása')) : fel(k.a, 'az új rekord'),
    fel(k.b, k.fajta === 'nev' ? 'a jelölt' : 'a meglévő rekord')),
    el('div', { class: 'gomb-sor' }, ...gombok), hiba].filter(Boolean));
  return kartya;
}
function emIgeretKartya(x) {
  const kartya = el('section', { class: `ek-ugy em-kartya${x.var_dontesre ? ' var' : ''}`, 'data-igeret': String(x.id) });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const fc = x.forras || {};
  const gombok = x.var_dontesre
    ? [el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Igen, ez ígéret: nyitott marad', onclick: (ev) => emKuld('igeret', x.id, 'igeret', ev.currentTarget, hiba) }, 'Igen, ígéret'),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', title: 'Nem ígéret: elvetem', onclick: (ev) => emKuld('igeret', x.id, 'elvetve', ev.currentTarget, hiba) }, 'Nem ígéret')]
    : [el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Megvan: lezárom', onclick: (ev) => emKuld('igeret', x.id, 'teljesitve', ev.currentTarget, hiba) }, 'Teljesítve'),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', title: 'Nem ígéret: elvetem', onclick: (ev) => emKuld('igeret', x.id, 'elvetve', ev.currentTarget, hiba) }, 'Nem ígéret')];
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, x.jel), el('b', {}, x.ki_nev),
      x.szemely ? el('span', {}, `${x.szemely.jel} ${x.szemely.nev}`) : null,
      x.mikorra ? el('span', { class: `chip ek-hatarido${x.lejart ? ' em-lejart' : ''}`, title: x.mikorra_szo ? `a levél szava: „${x.mikorra_szo}”` : x.mikorra }, `${x.mikorra} · ${emNap(x.hatra)}`) : null,
      x.var_dontesre ? el('span', { class: 'chip lj-allapot kerdes' }, 'nem biztos') : null,
      el('span', { class: 'halk ek-ido' }, fc.ido_iso ? relativ(fc.ido_iso) : '')),
    el('div', {}, x.mit),
    x.var_dontesre ? el('div', { class: 'ek-teendo var' }, el('b', {}, 'Nem biztos: '), x.ok || 'kérdés', '. Ígéret ez?') : null,
    x.idezet ? el('blockquote', { class: 'lj-idezet' }, x.idezet) : null,
    el('div', { class: 'ek-biz' }, el('span', { class: 'halk' }, 'Forrás:'), emLink(fc.link, `${fc.fajta_nev} · ${fc.cim || fc.ref || ''}`, 'a forrás megnyitása')),
    el('div', { class: 'halk lj-meta' }, `${x.bizonyossag_nev} · ${x.modszer_nev}`),
    el('div', { class: 'gomb-sor' }, ...gombok), hiba].filter(Boolean));
  return kartya;
}
async function emKuld(fajta, id, muvelet, gomb, hiba) {
  gomb.disabled = true; hiba.hidden = true;
  try {
    const j = await api('/api/ui/emberek/dont', { method: 'POST', body: { fajta, id, muvelet } });
    ertesit(j?.uzenet || 'Rendben.');
    await tortenetBetolt();
    frissit({}).catch(() => {});
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message; gomb.disabled = false;
  }
}

// ── ÜGYEK (2026-11-30, Opus-prompt 14) ─────────────────────
// Az ügyvivő (ugyvivo.py): ügyenként az állapot-mondat, a létra (hol tartunk, mi jön, mikor), a jogi tartalom forrással
// (vagy kimondva: „a jogi határidőt nem tudtam megállapítani”), a lépések tervezetei (árnyékban: mi ment volna ki), a
// nyitott kérdés gombokkal, az előre megengedett lépésfajták kapcsolói, az időrend a Tanú-hivatkozásokkal, a dosszié
// helyben. Ami a Kommandant döntésére vár, bíbor (--needs); az elsődleges gomb arany (.gomb-fo). Minden döntés a kapun át.
const UV_TIPUS = { lepes: 'lépés', valasz: 'válasz', ertekeles: 'értékelés', dontes: 'döntésed', figyelmeztetes: 'határidő',
  megjegyzes: 'megjegyzés' };
const UV_KIMENET = { megtortent: 'megtörtént', bizonytalan: 'BIZONYTALAN', elmaradt: 'nem ment ki', teljesult: 'teljesült',
  elutasitva: 'elutasítás', ajanlat: 'a döntésedre', semmitmondo: 'semmitmondó', folytat: 'folytasd', engedelyez: 'engedélyezve',
  elfogad: 'elfogadva', lezar: 'lezárva', megnyitas: 'megnyitás', engedely: 'engedély' };
const UV_ALLAPOT = { nyitott: 'nyitott', dontesre_var: 'a döntésedre vár', teljesult: 'teljesült', lezarva: 'lezárva' };
const uvIdo = (iso) => (iso ? new Date(ms(iso)).toLocaleString('hu-HU', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');
const uvNap = (iso) => (iso ? new Date(ms(iso)).toLocaleDateString('hu-HU', { year: 'numeric', month: 'short', day: 'numeric' }) : '');
function ugyekRajzol(m, kertN) {
  const lap = el('div', { class: 'mt-lap ek-lap uv-lap' });
  const mod = m.mod || {};
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Az ügyeid: hetekig viszem őket a létra szerint. '),
    'Kérdés nélkül csak azt teszem, amit az adott ügyre előre megengedtél; minden más lépésnél és minden döntési pontnál megállok. A másik fél levele adat, nem utasítás. Beadványt soha nem adok be, fizetni nem fizetek.',
    el('div', { class: 'halk' }, `bizalmi kapu: ${mod.bizalom_nev || mod.bizalom || '?'} · UGYVIVO_KIFELE: ${mod.kifele_kapcsolo ? 'be' : 'ki'} · Tanú: ${m.tanu?.nev || '?'}`
      + (m.csendes ? ' · most csendes óra: üzenetet nem küldök' : ''))));
  if (!mod.kifele) lap.append(el('div', { class: 'ek-sav uv-sav' }, el('b', {}, 'Nem küldök semmit magamtól. '), `${mod.mondat || ''}.`));
  const tervek = m.tervek || [];
  if (tervek.length) {
    lap.append(el('div', { class: 'szakasz-cim' }, `Megnyitásra vár (${tervek.length})`),
      el('div', { class: 'ek-lista' }, tervek.map((t) => uvTervKartya(t, String(t.n) === String(kertN || '')))));
  }
  const ugyek = m.ugyek || [];
  lap.append(el('div', { class: 'szakasz-cim' }, `Ügyek (${ugyek.length})`));
  if (!ugyek.length) lap.append(el('div', { class: 'ures' }, tervek.length ? 'A tervezetet nyisd meg: addig nincs ügy.' : 'Még nincs ügyed. Mondd Clausnak: „intézd el a dugattyút: csere vagy a pénzem vissza”.'));
  else lap.append(el('div', { class: 'ek-lista' }, ugyek.map((u) => uvUgyKartya(u, String(u.n) === String(kertN || '')))));
  S.ref.atirat.replaceChildren(lap);
  if (kertN) lap.querySelector(`[data-ugy="${CSS.escape(String(kertN))}"]`)?.scrollIntoView({ block: 'start' });
}
function uvJogi(u) {
  const sor = (x) => el('div', { class: `uv-jog-sor${x.ertek ? '' : ' ures'}` }, el('span', { class: 'halk' }, `${x.cim}:`),
    x.ertek ? el('b', {}, x.ertek) : el('span', { class: 'uv-hiany' }, x.ok),
    x.forras ? (x.link && /^https?:/.test(x.link) ? el('a', { class: 'chip', href: x.link, target: '_blank', rel: 'noopener noreferrer', title: 'a hatályos szöveg' }, x.forras)
      : el('span', { class: 'chip' }, x.forras)) : null,
    x.idezet ? el('blockquote', { class: 'lj-idezet' }, x.idezet) : null);
  return el('details', { class: 'ek-tervezet uv-jog', open: u.jogi_hiany || null },
    el('summary', {}, u.jogi_hiany ? `Jogi tartalom — ${u.hatarido_hiany}` : 'Jogi tartalom (forrással)'),
    el('div', { class: 'uv-jog-lista' }, ...(u.jogi || []).map(sor), el('div', { class: 'halk' }, `${u.kod_valasztotta}. Nem jogi tanács.`)));
}
function uvLetra(u) {
  return el('ol', { class: 'uv-letra' }, (u.letra || []).map((l) => el('li', { class: `uv-lepcso ${l.allapot || 'jon'}` },
    el('span', { class: 'uv-pont', 'aria-hidden': 'true' }, l.allapot === 'kesz' ? '✓' : l.allapot === 'most' ? '▶' : '·'),
    el('span', { class: 'uv-lepcso-nev' }, l.nev),
    el('span', { class: 'chip' }, l.fajta_nev || l.fajta),
    l.dontesi_pont ? el('span', { class: 'chip uv-dontesi' }, 'döntési pont') : null,
    l.allapot === 'kesz' && l.ido ? el('span', { class: 'halk' }, uvNap(l.ido))
      : l.allapot === 'most' && l.esedekes ? el('span', { class: 'halk' }, `várok: ${uvNap(l.esedekes)}-ig`)
        : el('span', { class: 'halk' }, `utána ${l.varakozas_nap} nap várakozás`),
    l.jogalap ? el('span', { class: 'halk uv-jogalap', title: l.forras || '' }, l.jogalap) : null)));
}
function uvEngedelyek(u, terv, valasztott) {
  const sor = el('div', { class: 'uv-engedely' }, el('span', { class: 'halk' }, terv ? 'Kérdés nélkül megteheted ebben az ügyben:' : 'Előre megengedve ebben az ügyben:'));
  for (const f of u.engedheto || []) {
    const be = terv ? valasztott.has(f.fajta) : f.be;
    const gomb = el('button', {
      class: `gomb gomb-kicsi uv-kapcsolo${be ? ' be' : ''}`, type: 'button', 'aria-pressed': be ? 'true' : 'false',
      title: f.megjegyzes || (be ? 'kérdés nélkül megteheti — kattints, és ezt is megkérdezi' : 'most megkérdez — kattints, ha kérdés nélkül is megteheti'),
      onclick: async (ev) => {
        if (terv) {
          if (valasztott.has(f.fajta)) valasztott.delete(f.fajta); else valasztott.add(f.fajta);
          ev.currentTarget.classList.toggle('be'); ev.currentTarget.setAttribute('aria-pressed', valasztott.has(f.fajta) ? 'true' : 'false');
          return;
        }
        await uvKuld({ n: u.n, muvelet: 'dont', dontes: 'fajta', fajta: f.fajta, be: !f.be }, ev.currentTarget, sor.querySelector('.kartya-hiba'));
      },
    }, `${be ? '☑' : '☐'} ${f.nev}`);
    sor.append(gomb);
  }
  sor.append(el('span', { class: 'halk uv-nem' }, `nem választható: ${(u.nem_valaszthato || []).join(', ')}`),
    el('div', { class: 'kartya-hiba', hidden: true }));
  return sor;
}
function uvTervKartya(t, kert) {
  const kartya = el('section', { class: `ek-ugy var uv-kartya${kert ? ' kert' : ''}`, 'data-ugy': String(t.n) });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const valasztott = new Set();
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, t.jel), el('b', {}, t.cim),
      el('span', { class: 'chip lj-allapot kerdes' }, 'megnyitásra vár'), el('span', { class: 'halk ek-ido' }, relativ(t.letrehozva))),
    el('div', { class: 'ek-megall' }, `${t.fel}${t.fel_cim ? ` <${t.fel_cim}>` : ''} — ${t.cel}`),
    (t.elfogadhato || []).length ? el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'A nevedben elfogadhatom:'), t.elfogadhato.join(' · ')) : null,
    (t.bizonyitekok || []).length ? el('div', { class: 'ek-biz' }, el('span', { class: 'halk' }, 'Bizonyíték:'),
      ...t.bizonyitekok.map((b) => el('span', { class: 'chip', title: b.forras ? `forrás: ${b.forras}` : 'forrás nélkül' }, `${b.mi}: ${b.ertek}`))) : null,
    (t.hianyzik || []).length ? el('div', { class: 'ek-teendo var' }, el('b', {}, 'Hiányzik — ezt meg kell adnod, nem találom ki: '), t.hianyzik.join('; '), '.') : null,
    uvJogi(t),
    el('details', { class: 'ek-tervezet', open: true }, el('summary', {}, 'A létra'), uvLetra(t)),
    el('div', { class: 'ek-teendo var' }, el('b', {}, 'Mit tehetek meg kérdés nélkül ebben az ügyben? '), 'Egyenként jelöld. A külső fórum és a fizetés nem választható: azokról mindig te döntesz.'),
    uvEngedelyek(t, true, valasztott),
    el('div', { class: 'gomb-sor' },
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Nem nyitok ügyet', onclick: (ev) => uvKuld({ n: t.n, muvelet: 'terv_elvet' }, ev.currentTarget, hiba) }, 'Elvetem'),
      el('button', { class: 'gomb gomb-fo', type: 'button', title: 'Az ügy megnyílik; kérdés nélkül csak a bejelölt lépésfajták mehetnek (a bizalmi kapun át)',
        onclick: (ev) => uvKuld({ n: t.n, muvelet: 'nyit', engedett: [...valasztott] }, ev.currentTarget, hiba) }, 'Megnyitom')),
    hiba].filter(Boolean));
  return kartya;
}
function uvKerdes(u, hiba) {
  const t = u.teendo || {};
  if (!u.fel_cim && ['nyitott', 'dontesre_var'].includes(u.allapot)) {
    const cim = el('input', { class: 'uv-cim', type: 'email', placeholder: 'a másik fél e-mail-címe', autocomplete: 'off' });
    return [el('div', { class: 'ek-teendo var' }, el('b', {}, 'Hiányzik: '), 'a másik fél e-mail-címe — enélkül levelet nem írhatok. Nem találom ki.'),
      el('div', { class: 'gomb-sor' }, cim, el('button', { class: 'gomb gomb-fo', type: 'button',
        onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'cim', szoveg: cim.value }, ev.currentTarget, hiba) }, 'Mentem'))];
  }
  const d = (dontes, felirat, fo, extra = {}, title = '') => el('button', { class: `gomb ${fo ? 'gomb-fo' : 'gomb-kicsi'}`, type: 'button', title,
    onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes, ...extra }, ev.currentTarget, hiba) }, felirat);
  if (u.allapot === 'dontesre_var') {
    return [el('div', { class: 'ek-teendo var' }, el('b', {}, 'A döntésedre vár: '), t.indok || ''),
      el('div', { class: 'gomb-sor' }, d('lezar', 'Lezárom', false), d('folytat', 'Nem fogadom el — folytasd', false, {}, 'a létra megy tovább'),
        d('elfogad', 'Elfogadom', true, {}, 'az ügy teljesültként lezárul'))];
  }
  if (t.mit === 'ertekel' && u.ertekeles_hiba) {
    return [el('div', { class: 'ek-teendo var' }, el('b', {}, 'A választ nem tudtam értékelni — értékeld te: '), 'mit jelent a célodhoz képest?'),
      el('div', { class: 'gomb-sor' }, ...[['semmitmondo', 'Semmitmondó'], ['elutasitva', 'Elutasítás'], ['ajanlat', 'Ajánlat']].map(([k, f]) => d('ertekel', f, false, { kimenet: k })),
        d('ertekel', 'Teljesült', true, { kimenet: 'teljesult' }))];
  }
  if (t.mit === 'kerdez' && t.bizonytalan) {
    return [el('div', { class: 'ek-teendo var' }, el('b', {}, 'Bizonytalan: '), `${t.indok}. Nézd meg az elküldött leveleid közt.`),
      el('div', { class: 'gomb-sor' }, d('lezar', 'Lezárom', false), d('folytat', 'Nem ment ki — küldd újra', false), d('kiment', 'Kiment — lépj tovább', true, {}, 'nem küldöm újra'))];
  }
  if (t.mit === 'kerdez' && t.lepcso) {
    // a telefont és az űrlapot a Bridge nem teszi meg (a telefonos ügyintéző még nem él; az űrlap a tiéd): ott a fő gomb
    // a „Felhívtam” / „Kitöltöttem”; levélnél és a beadvány előkészítésénél az engedély
    const kezi = ['hivas', 'urlap'].includes(t.lepcso_fajta);
    const kezzel = el('textarea', { class: 'uv-kezzel', rows: 2, placeholder: t.lepcso_fajta === 'hivas' ? 'Mit mondtak? (ez lesz a válaszuk)' : 'Mit tettél? (elhagyható)' });
    const kezGomb = el('button', { class: `gomb ${kezi ? 'gomb-fo' : 'gomb-kicsi'}`, type: 'button', title: 'Te tetted meg a lépést; a létra továbblép',
      onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'kezzel', szoveg: t.lepcso_fajta === 'hivas' ? 'felhívtam' : kezzel.value,
        valasz: t.lepcso_fajta === 'hivas' ? kezzel.value : '' }, ev.currentTarget, hiba) },
    t.lepcso_fajta === 'hivas' ? 'Felhívtam' : t.lepcso_fajta === 'urlap' ? 'Kitöltöttem' : 'Megtettem magam');
    return [el('div', { class: 'ek-teendo var' }, el('b', {}, t.dontesi_pont ? 'Döntési pont: ' : 'Megálltam: '), `${t.indok}.`),
      t.lepcso_fajta === 'hivas' ? el('div', { class: 'halk' }, 'A telefonos ügyintéző még nem él: ha hívsz, írd be, mit mondtak — ez lesz a válaszuk, és értékelem.') : null,
      t.dontesi_pont ? null : kezzel,
      el('div', { class: 'gomb-sor' }, d('lezar', 'Lezárom', false),
        kezi ? kezGomb : null,
        kezi ? null : t.dontesi_pont ? null : kezGomb,
        kezi ? null : d('engedelyez', t.dontesi_pont ? 'Készítsd elő (beadni nem fogom)' : 'Engedélyezem ezt a lépést', true, { lepcso: t.lepcso },
          'csak ezt az egy lépést — legközelebb újra kérdezek'))].filter(Boolean);
  }
  if (t.mit === 'kerdez') {
    return [el('div', { class: 'ek-teendo var' }, el('b', {}, 'Rád várok: '), t.indok || ''),
      el('div', { class: 'gomb-sor' }, d('lezar', 'Lezárom', false), d('folytat', 'Folytasd', true))];
  }
  return [];
}
function uvLepesKartya(u, x, hiba) {
  const vege = !['tervezet', 'javaslat', 'kezzel_var', 'fut', 'elokeszitve', 'bizonytalan'].includes(x.allapot);
  const var_ = ['tervezet', 'javaslat', 'kezzel_var'].includes(x.allapot);
  const gombok = [];
  if (x.allapot === 'javaslat' && x.draft_id) {
    gombok.push(el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (ev) => uvDraft(x.draft_id, 'reject', ev.currentTarget, hiba) }, 'Elvetem'),
      el('button', { class: 'gomb gomb-fo', type: 'button', title: 'pontosan ez a levél megy ki, egyszer', onclick: (ev) => uvDraft(x.draft_id, 'approve', ev.currentTarget, hiba) }, 'Jóváhagyom, küldd'));
  } else if (x.allapot === 'tervezet') {
    gombok.push(el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'új tervezet a mostani állapotból', onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'ujra' }, ev.currentTarget, hiba) }, 'Új tervezet'),
      el('button', { class: 'gomb gomb-fo', type: 'button', title: 'te küldted el; a létra továbblép', onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'kezzel', szoveg: 'elküldtem magam' }, ev.currentTarget, hiba) }, 'Elküldtem magam'));
  } else if (['elvetve', 'elavult', 'elutasitva', 'hiba'].includes(x.allapot)) {
    gombok.push(el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'ujra' }, ev.currentTarget, hiba) }, 'Új tervezet'));
  }
  const fg = x.anyag?.forgatokonyv;
  return el('details', { class: `ek-tervezet uv-lepes ${x.allapot}${var_ ? ' var' : ''}`, open: var_ || null },
    el('summary', {}, `${x.lepcso_nev} — ${x.allapot_nev}`, x.to ? ` → ${x.to}` : '', x.draft_id ? ` (#${x.draft_id})` : ''),
    x.indok ? el('div', { class: `ek-ert${var_ ? ' var' : ''}` }, x.indok) : null,
    x.subject ? el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'Tárgy:'), el('b', {}, x.subject)) : null,
    x.body ? el('div', { class: 'ek-md' }, x.body) : null,
    x.hang ? el('div', { class: 'halk' }, `szöveg: ${x.hang}`) : null,
    fg ? el('div', { class: 'ek-md' }, `Nyitómondat: ${fg.nyito}\n\nAzonosítók: ${Object.entries(fg.azonositok || {}).map(([k, v]) => `${k}: ${v}`).join(' · ')}\n\nIdőrend:\n${(fg.idorend || []).join('\n') || '—'}`) : null,
    x.anyag?.szoveg ? el('div', { class: 'ek-md' }, x.anyag.szoveg) : null,
    x.anyag?.miert_kezzel ? el('div', { class: 'halk' }, x.anyag.miert_kezzel) : null,
    x.message_id ? el('div', { class: 'halk' }, `Gmail-azonosító: ${x.message_id}`) : null,
    vege && !gombok.length ? null : el('div', { class: 'gomb-sor' }, ...gombok));
}
function uvUgyKartya(u, kert) {
  const nyitott = ['nyitott', 'dontesre_var'].includes(u.allapot);
  const kartya = el('section', { class: `ek-ugy uv-kartya${u.var ? ' var' : ''}${nyitott ? '' : ' lezarva'}${kert ? ' kert' : ''}`, 'data-ugy': String(u.n) });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const dosszie = el('div', { class: 'uv-dosszie', hidden: true });
  const lepesek = (u.lepesek || []).filter((x) => !['kesz', 'kezzel_kesz'].includes(x.allapot) || kert);
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, u.jel), el('b', {}, u.cim),
      el('span', { class: `chip uv-allapot ${u.allapot}` }, UV_ALLAPOT[u.allapot] || u.allapot),
      el('span', { class: 'halk' }, `${u.fel}${u.fel_cim ? ` <${u.fel_cim}>` : ''}`),
      el('span', { class: 'halk ek-ido' }, u.valtozott ? relativ(u.valtozott) : '')),
    el('div', { class: 'ek-megall' }, u.allapot_mondat || ''),
    ...uvKerdes(u, hiba),
    ...(u.fuggo_levelek || []).map((f) => el('div', { class: 'ek-teendo var' }, el('b', {}, 'Ide tartozik ez a levél? '),
      `${f.felado || '?'} — „${f.targy || ''}” (${f.ok}). `, f.kivonat ? el('div', { class: 'halk' }, f.kivonat) : null,
      el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'level_nem', level_id: f.id }, ev.currentTarget, hiba) }, 'Nem ide'),
        el('button', { class: 'gomb gomb-fo', type: 'button', onclick: (ev) => uvKuld({ n: u.n, muvelet: 'dont', dontes: 'level_ide', level_id: f.id }, ev.currentTarget, hiba) }, 'Ide tartozik')))),
    ...lepesek.map((x) => uvLepesKartya(u, x, hiba)),
    el('details', { class: 'ek-tervezet', open: kert || null }, el('summary', {}, `A létra — ${u.hol + 1}/${(u.letra || []).length}. lépcső`), uvLetra(u)),
    uvJogi(u),
    u.vegso ? el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'Végső határidő:'), el('b', {}, uvNap(u.vegso.datum)), el('span', { class: 'halk' }, u.vegso.forras)) : null,
    nyitott ? uvEngedelyek(u, false) : null,
    el('details', { class: 'ek-tervezet uv-idorend' }, el('summary', {}, `Időrend (${(u.idorend || []).length})`),
      el('ol', { class: 'uv-esemenyek' }, (u.idorend || []).slice().reverse().map((e) => el('li', { class: `uv-esemeny ${e.tipus}` },
        el('span', { class: 'halk' }, uvIdo(e.ido)), el('b', {}, UV_TIPUS[e.tipus] || e.tipus),
        e.lepcso ? el('span', { class: 'chip' }, e.lepcso) : null, e.kimenet ? el('span', { class: `chip uv-kimenet ${e.kimenet}` }, UV_KIMENET[e.kimenet] || e.kimenet) : null,
        el('span', { class: 'uv-esemeny-szoveg' }, e.szoveg || ''),
        ...(e.bizonyitek || []).map((b) => el('span', { class: 'chip uv-biz', title: b.startsWith('tanu:') ? 'a Tanú sora (hash-láncolt napló)' : 'hivatkozás' }, b)))))),
    dosszie,
    el('div', { class: 'gomb-sor' },
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'a Tanú láncának ellenőrzése', onclick: (ev) => uvLanc(u, ev.currentTarget, hiba) }, 'Lánc ellenőrzése'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Word-másolat a Studióban (szerkeszthető)', onclick: (ev) => uvStudio(u, ev.currentTarget, hiba) }, 'Word a Studióban'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'időrend, levelek, jogalap — itt, helyben', onclick: (ev) => uvDosszie(u, dosszie, ev.currentTarget, hiba) }, 'Dosszié')),
    hiba].filter(Boolean));
  return kartya;
}
async function uvKuld(body, gomb, hiba) {
  if (gomb) gomb.disabled = true;
  if (hiba) hiba.hidden = true;
  try {
    const j = await api('/api/ui/ugyek/dont', { method: 'POST', body });
    ertesit(j?.uzenet ? `${j.uzenet}${j.allapot_mondat ? ` ${j.allapot_mondat}` : ''}` : 'Rendben.');
    await tortenetBetolt();
    frissit({}).catch(() => {});
  } catch (e) {
    if (e instanceof Hiba401) return;
    if (hiba) { hiba.hidden = false; hiba.textContent = e.message; }
    if (gomb) gomb.disabled = false;
  }
}
async function uvDraft(id, dontes, gomb, hiba) {
  gomb.disabled = true; hiba.hidden = true;
  try {
    await api('/api/ui/draft/dont', { method: 'POST', body: { id, dontes } });
    ertesit(dontes === 'approve' ? 'Elküldve (pontosan egyszer).' : 'Elvetve: nem megy ki.');
    await tortenetBetolt();
    frissit({}).catch(() => {});
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message; gomb.disabled = false;
  }
}
async function uvDosszie(u, hely, gomb, hiba) {
  if (!hely.hidden) { hely.hidden = true; return; }
  gomb.disabled = true;
  try {
    const j = await api(`/api/ui/ugyek/dosszie?n=${encodeURIComponent(u.n)}`);
    hely.replaceChildren(el('div', { class: 'ek-md uv-dosszie-md', html: md(j.markdown || '') }));
    hely.hidden = false;
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message;
  } finally { gomb.disabled = false; }
}
async function uvStudio(u, gomb, hiba) {
  gomb.disabled = true;
  try {
    const j = await api('/api/ui/ugyek/dosszie', { method: 'POST', body: { n: u.n } });
    const link = j.edit_url || j.letoltes_url;
    ertesit(`A dosszié elkészült: ${j.name || ''}${j.megjegyzes ? ` (${j.megjegyzes})` : ''}`);
    if (link) window.open(link, '_blank', 'noopener');
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message;
  } finally { gomb.disabled = false; }
}
async function uvLanc(u, gomb, hiba) {
  gomb.disabled = true;
  try {
    const j = await api('/api/ui/ugyek/lanc', { method: 'POST', body: { n: u.n } });
    ertesit(j.ep ? `A Tanú lánca ép: ${j.n} sor, ebből ${j.targy_n || 0} ehhez az ügyhöz (${j.tartos ? 'Postgres' : 'memória'}).`
      : `A Tanú lánca SÉRÜLT: ${j.hiba || `a(z) #${j.hibas_id} sor nem illik`}.`, !j.ep);
  } catch (e) {
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message;
  } finally { gomb.disabled = false; }
}

// ── GÉP — PARANCSNAPLÓ (2026-11-29, Opus-prompt 07/B) ────────
// A Bridge saját homokozója (homokozo_bekotes.py): feladatonként (kör szerint) a futások — parancs, kilépési kód,
// kimenet, be- és kimeneti fájl (a kimenet a meglévő /api/uploads/<id>/download úton jön le). Ami a Kommandant döntése
// (a hálózatos futtatás bekapcsolása), bíbor; a bukott futás az állapotszín (--problem), a feladat akkor jelölt, ha az
// utolsó futása bukott.
const GEP_HIVO = { feldwebel: 'Feldwebel', hatter: 'háttér (ügynök)' };
const gepKb = (b) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((b || 0) / 1024))} KB`);
const gepElsoSor = (kod) => String(kod || '').split('\n').find((x) => x.trim() && !x.trim().startsWith('#'))?.trim().slice(0, 90) || 'Python';
function gepRajzol(m) {
  const lap = el('div', { class: 'mt-lap gep-lap' });
  const h = m.halozat || {}; const k = m.korlatok || {};
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'A Bridge saját gépe: Python a zárkában. '),
    'Hálózat nélkül fut, a munkamappa feladatonként eldobható; kulcs, széf, adatbázis nem jut be. A repót, linket, fájlt a Bridge hozza be, a kész fájl feltöltés lesz — innen letölthető, Telegramra Claus küldi.',
    el('div', { class: 'halk' }, `zárka: ${m.zarka?.elerheto ? `él (Landlock ABI ${m.zarka.abi})` : 'NEM elérhető — kód nem fut'} · ${k.ido_s || 45} s, ${k.mem_gb || 2} GB, legfeljebb ${k.ki_db || 8} kimeneti fájl · napló: ${m.tar || '?'}`)));
  lap.append(h.engedett
    ? el('div', { class: 'gep-halozat be' }, el('b', {}, 'Hálózatos futtatás: BE. '), 'A zárka a 443-as portra kapcsolódhat; minden ilyen futás előtt a bizalmi kapu kérdez. Saját fájl ilyenkor nem mehet be.')
    : el('div', { class: 'szef-zarva gep-halozat' }, el('b', {}, 'Hálózatos futtatás: KI — a te döntésed. '),
      `Bekapcsolni két lépés: éles bizalmi kapu (BIZALOM_MOD=el; most: ${h.kapu_nev || h.kapu || '?'}) és ${h.valtozo || 'GEP_HALOZAT'}=1. Addig a gép csak hálózat nélkül fut — ez a mai munkához elég.`));
  if (m.hiba) lap.append(el('div', { class: 'ad-allapot hiba' }, `A napló nem olvasható: ${m.hiba}`));
  const fl = m.feladatok || [];
  if (!fl.length) lap.append(el('div', { class: 'ures' }, 'Még nem futott semmi. Ha Claus a gépén dolgozik, itt látod: mit futtatott, és mi lett a kimenete.'));
  lap.append(el('div', { class: 'gep-lista' }, fl.map(gepFeladat)));
  S.ref.atirat.replaceChildren(lap);
}
function gepFeladat(f) {
  const cim = f.feladat || f.futasok?.[0]?.cel || 'Feladat';
  const utolso = f.futasok?.[f.futasok.length - 1];
  return el('section', { class: `gep-feladat${utolso && utolso.kilepes !== 0 ? ' hibas' : ''}` },
    el('div', { class: 'gep-fej' }, el('b', {}, cim),
      el('span', { class: 'halk' }, `${GEP_HIVO[f.hivo] || f.hivo || '?'} · ${relativ(f.ido)} · ${f.futasok.length} futás${f.hibas ? ` · ${f.hibas} hibával` : ''}`)),
    f.futasok.map((x, i) => gepFutas(x, i === f.futasok.length - 1)));
}
function gepFutas(x, nyitva) {
  const ok = x.kilepes === 0;
  const allapot = x.idotullepes ? 'időtúllépés' : ok ? 'kilépés 0' : `kilépés ${x.kilepes ?? '?'}`;
  const fajlSor = (cimke, lista, link) => (lista?.length ? el('div', { class: 'gep-fajlok' }, el('span', { class: 'gep-cimke' }, cimke),
    lista.map((f) => (link && f.upload_id
      ? el('a', { class: 'chip gep-le', href: `/api/uploads/${f.upload_id}/download`, download: f.nev, title: `letöltés: ${f.nev}` }, `⤓ ${f.nev} · ${gepKb(f.meret)}`)
      : el('span', { class: 'chip', title: f.forras || '' }, `${f.nev} · ${gepKb(f.meret)}`)))) : null);
  return el('details', { class: `gep-futas${ok ? '' : ' hibas'}`, open: nyitva || null },
    el('summary', {}, el('span', { class: `gep-allapot ${ok ? 'kesz' : 'hiba'}` }, allapot),
      el('span', { class: 'gep-mit' }, x.cel || gepElsoSor(x.kod)),
      el('span', { class: 'halk' }, `${x.ido_s ?? '?'} s${x.halozat ? ' · hálózattal' : ''} · ${oraPerc(x.ido)}`)),
    fajlSor('Be', x.be, false), fajlSor('Ki', x.ki, true),
    el('div', { class: 'gep-cimke' }, 'Parancs'), el('pre', { class: 'gep-pre' }, x.kod || ''),
    el('div', { class: 'gep-cimke' }, 'Kimenet'), el('pre', { class: 'gep-pre' }, x.stdout || '(üres)'),
    x.stderr ? [el('div', { class: 'gep-cimke' }, 'Hibakimenet'), el('pre', { class: 'gep-pre hiba' }, x.stderr)] : null,
    x.ki_kihagyva?.length ? el('div', { class: 'halk' }, `Kimaradt (túl nagy vagy túl sok): ${x.ki_kihagyva.join(', ')}`) : null);
}

// ── SZOLGÁLTATÁSOK (2026-11-29, Opus-prompt 07/C) ─────────────
// A Kommandant által felvett MCP-szerverek (mcp_bekotes.py). A felvétel, a token beírása, az olvasónak jelölés és a
// leválasztás a Kommandant keze; a Bridge a beszélgetésben csak linket ad ide. A token mezője küldéskor azonnal ürül
// (a „helyi cím” megerősítéséig a lapon marad egy változóban); URL-t a link nem hoz, csak a megjelenő nevet. Ami a
// Kommandant döntésére vár (széfkulcs, az írás bekapcsolása, a még írásnak számító eszköz, a helyi cím), bíbor.
const SZ_MP_ISO = (mp) => (mp ? new Date(mp * 1000).toISOString() : '');
const szAzon = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '_')
  .replace(/^[^a-z]+/, '').replace(/_+$/, '').slice(0, 24);
function szolgaltatasRajzol(m) {
  const lap = el('div', { class: 'mt-lap sz-lap' });
  const iras = m.iras || {};
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Beköthető szolgáltatások (MCP-szerverek). '),
    'Az URL-t és a tokent te írod be ide; a tárba csak titkosítva kerülnek, és a modell soha nem látja őket — csak a szolgáltatás nevét, a gazdagépét és az eszközök nevét. Kínai modell nem kapja meg az eszközeit.',
    el('div', { class: 'halk' }, `tár: ${m.tar || '?'} · ${(m.szerverek || []).length} felvett · írás: ${iras.engedett ? 'engedett (a kapu kérdez)' : 'nincs élesítve'}`
      + (m.claude ? '' : ' · most nem Claude az elsődleges modell: a felvett eszközök addig nem mennek ki'))));
  if (!m.szef?.nyitva) {
    lap.append(el('div', { class: 'szef-zarva' }, el('b', {}, 'A széfkulcs hiányzik — a te döntésed. '), m.szef?.teendo || ''));
  }
  lap.append(iras.engedett
    ? el('div', { class: 'gep-halozat be' }, el('b', {}, 'Írás: BE. '), 'Az írás osztályú eszköz minden hívás előtt a bizalmi kapun megy át: a kapu kérdez, te hagyod jóvá.')
    : el('div', { class: 'szef-zarva' }, el('b', {}, 'Írás: KI — a te döntésed. '),
      `Egy felvett szolgáltatás eszköze írás, amíg olvasónak nem jelölöd. Az írás bekapcsolása két lépés: éles bizalmi kapu (BIZALOM_MOD=el; most: ${iras.kapu_nev || iras.kapu || '?'}) és ${iras.valtozo || 'MCP_BEKOTES'}=1. Addig csak az olvasónak jelölt eszközök futnak.`));
  if (m.hiba) lap.append(el('div', { class: 'ad-allapot hiba' }, `A tár nem olvasható: ${m.hiba}`));
  const sorok = m.szerverek || [];
  lap.append(el('h3', { class: 'szef-cim' }, 'Felvett szolgáltatások'),
    sorok.length ? el('div', { class: 'ad-lista' }, sorok.map(szSzerver))
      : el('div', { class: 'ures' }, 'Még nincs felvett szolgáltatás. Mondd Clausnak: „kösd be a …-t”, vagy vedd fel itt lent.'));
  lap.append(el('h3', { class: 'szef-cim' }, 'Új szolgáltatás'), szUrlap(m));
  lap.append(el('h3', { class: 'szef-cim' }, 'Beépített (a kódban)'), el('div', { class: 'szef-lista' }, (m.beepitett || []).map((b) => el('div', { class: 'szef-sor' },
    el('div', { class: 'szef-nev' }, el('b', {}, b.nev), el('span', { class: 'halk' }, b.eredet)),
    el('span', { class: `chip${b.bekotve ? ' sz-olvaso' : ''}` }, b.bekotve ? 'bekötve' : 'nincs kulcs')))));
  S.ref.atirat.replaceChildren(lap);
}

async function szKuld(ut, body, gomb) {
  if (gomb) gomb.disabled = true;
  try {
    const j = await api(ut, { method: 'POST', body });
    tortenetBetolt().catch(hibaKezel);
    frissit({}).catch(() => {});
    return j;
  } finally { if (gomb) gomb.disabled = false; }
}

function szSzerver(s) {
  const u = s.utolso;
  const allapot = [`hitelesítés: ${s.hitelesites_nev}${s.fejlec_nev ? ` (${s.fejlec_nev})` : ''}`, s.token ? 'token: titkosítva' : null,
    `felvéve: ${relativ(SZ_MP_ISO(s.felveve))}`, s.frissitve && s.frissitve - s.felveve > 5 ? `lista: ${relativ(SZ_MP_ISO(s.frissitve))}` : null,
    u ? `utolsó hívás: ${u.eszkoz} · ${relativ(SZ_MP_ISO(u.ido))}${u.ok ? '' : ` — ${u.hiba || 'hiba'}`}` : null].filter(Boolean).join(' · ');
  const eszkozok = el('ul', { class: 'sz-eszkozok' }, s.eszkozok.map((e) => el('li', { class: 'sz-eszkoz' },
    el('span', { class: 'sz-eszkoz-nev' }, `${e.nev}(${e.parameterek.map((p) => (e.kotelezo.includes(p) ? p : `${p}?`)).join(', ')})`),
    e.leiras ? el('span', { class: 'halk sz-eszkoz-leiras' }, e.leiras) : null,
    el('button', {
      class: `sz-jel ${e.olvaso ? 'sz-olvaso' : 'sz-iras'}`, type: 'button', 'aria-pressed': e.olvaso ? 'true' : 'false',
      title: e.olvaso ? 'Olvasó: kérdés nélkül fut. Kattints, ha mégis írásnak számít.' : 'Írás: csak éles kapuval, a jóváhagyásoddal fut. Kattints, ha csak olvas.',
      onclick: async (ev) => {
        if (!e.olvaso && !confirm(`Olvasónak jelölöd: ${e.nev}?\n\nOlvasóként kérdés nélkül fut, mint a többi olvasó eszköz. Csak akkor jelöld, ha nem ír, nem küld, nem töröl és nem fizet.`)) return;
        try { await szKuld('/api/ui/mcp/olvaso', { nev: s.nev, eszkoz: e.nev, olvaso: !e.olvaso }, ev.target); ertesit(e.olvaso ? `${e.nev}: írás.` : `${e.nev}: olvasó.`); } catch (x) { hibaKezel(x); }
      },
    }, e.olvaso ? 'olvasó' : 'írás — jóváhagyással'))));
  return el('section', { class: `ad-forras be${u && !u.ok ? ' hibas' : ''}` },
    el('div', { class: 'ad-fej' },
      el('div', { class: 'szef-nev' }, el('b', {}, s.cim), el('span', { class: 'halk' }, `${s.eszkoz_nev} · ${s.eredet}${s.helyi ? ' · helyi cím (te erősítetted meg)' : ''}`)),
      el('span', { class: 'ad-szam', title: 'olvasónak jelölt / összes eszköz' }, `${s.olvaso_db}/${s.eszkozok.length} olvasó`)),
    el('div', { class: `ad-allapot${u && !u.ok ? ' hiba' : ''}` }, allapot),
    s.leiras ? el('div', { class: 'halk' }, `Claus ezt látja róla: ${s.leiras}`) : null,
    s.kihagyva ? el('div', { class: 'halk' }, `${s.kihagyva} eszköz kimaradt (szabálytalan név, vagy 80 fölött).`) : null,
    eszkozok,
    el('div', { class: 'gomb-sor' },
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: async (ev) => {
        try {
          const j = await szKuld('/api/ui/mcp/frissit', { nev: s.nev }, ev.target);
          ertesit(j.uj?.length || j.eltunt?.length ? `Új: ${j.uj.join(', ') || '—'} · eltűnt: ${j.eltunt.join(', ') || '—'}. Az új eszköz írásnak számít.` : 'A lista nem változott.');
        } catch (x) { hibaKezel(x); }
      } }, 'Eszközlista frissítése'),
      el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', onclick: async (ev) => {
        if (!confirm(`Leválasztod: ${s.cim}? A cím és a token törlődik a Bridge-ből; Claus a következő körtől nem látja.`)) return;
        try { await szKuld('/api/ui/mcp/levalaszt', { nev: s.nev }, ev.target); ertesit('Leválasztva.'); } catch (x) { hibaKezel(x); }
      } }, 'Leválasztás')));
}

function szUrlap(m) {
  const elo = olvas('kabin.sz_nev', '');
  try { localStorage.removeItem('kabin.sz_nev'); } catch { /* privát mód */ }
  const mezo = (cimke, { tag, opciok, ...attrs }) => el('label', { class: 'urlap-mezo' }, cimke, el(tag || 'input', attrs, ...(opciok || [])));
  const hit = mezo('Hitelesítés', { tag: 'select', name: 'hitelesites', opciok: [
    el('option', { value: 'bearer' }, 'Bearer token (Authorization)'), el('option', { value: 'fejlec' }, 'Saját fejléc (pl. X-API-Key)'),
    el('option', { value: 'nincs' }, 'Nincs (nyilvános szerver)')] });
  const fejlec = mezo('A fejléc neve', { name: 'fejlec_nev', placeholder: 'X-API-Key', autocomplete: 'off', spellcheck: 'false' });
  fejlec.hidden = true;
  const token = mezo('Token', { name: 'token', type: 'password', autocomplete: 'new-password', spellcheck: 'false' });
  const helyi = el('label', { class: 'sz-helyi', hidden: true }, el('input', { type: 'checkbox', name: 'helyi' }),
    el('span', {}, el('b', {}, 'Helyi cím. '), 'Ez a saját gépem vagy a belső hálózatom címe, és magam írtam be.'));
  const f = el('form', { class: 'urlap szef-urlap', autocomplete: 'off' },
    el('div', { class: 'urlap-sor' }, mezo('Megjelenő név', { name: 'cim', required: true, maxlength: '60', placeholder: 'Linear', value: elo || null }),
      mezo('Azonosító (Claus eszköze: mcp_…)', { name: 'nev', required: true, maxlength: '24', pattern: '[a-z][a-z0-9_]{1,23}', placeholder: 'linear', value: elo ? szAzon(elo) || null : null, spellcheck: 'false' })),
    mezo('A szerver címe (MCP, streamable HTTP)', { name: 'url', required: true, placeholder: 'https://mcp.example.com/mcp', inputmode: 'url', spellcheck: 'false', autocomplete: 'off' }),
    el('div', { class: 'urlap-sor' }, hit, fejlec), token,
    mezo('Mire való? (egy mondat — Claus ezt látja róla)', { name: 'leiras', maxlength: '200', placeholder: 'Feladatkezelő: a csapat nyitott ügyei' }),
    helyi,
    el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-fo', type: 'submit', disabled: !m.szef?.nyitva }, 'Felveszem')));
  const valt = () => { const v = f.hitelesites.value; fejlec.hidden = v !== 'fejlec'; token.hidden = v === 'nincs'; };
  f.hitelesites.addEventListener('change', valt);
  f.cim.addEventListener('input', () => { if (!f.nev.dataset.kezi) f.nev.value = szAzon(f.cim.value); });
  f.nev.addEventListener('input', () => { f.nev.dataset.kezi = '1'; });
  f.url.addEventListener('input', () => { if (/^http:\/\//i.test(f.url.value.trim())) helyi.hidden = false; });
  let fuggoToken = '';                       // a „helyi cím” megerősítéséig — a mezőből már kikerült
  f.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    d.helyi = f.helyi.checked;
    d.token = d.token || fuggoToken;
    f.token.value = '';                       // a titok azonnal ki a mezőből
    const gomb = f.querySelector('button[type=submit]');
    gomb.disabled = true;
    try {
      const j = await api('/api/ui/mcp/felvesz', { method: 'POST', body: d });
      fuggoToken = '';
      f.reset(); valt(); helyi.hidden = true; helyi.classList.remove('kerdes');
      ertesit(`Felvéve: ${j.szerver?.cim} — ${j.szerver?.eszkozok?.length || 0} eszköz. Jelöld ki, melyik olvasó.`);
      tortenetBetolt().catch(hibaKezel);
      frissit({}).catch(() => {});
    } catch (x) {
      if (x.adat?.helyi_kerdes) {
        fuggoToken = d.token;
        helyi.hidden = false; helyi.classList.add('kerdes');
        ertesit(x.message, true);
        f.helyi.focus();
      } else { fuggoToken = ''; hibaKezel(x); }
    } finally { gomb.disabled = !m.szef?.nyitva; }
  });
  return f;
}

// ── CSATORNÁK KÁRTYA (2026-11-29, Opus-prompt 05) ─────────────
// A munkapadon: él / kimaradt és miért, a bejövő irány (engedélylista), a küldés (élesítve? — a kapu és a csatorna
// kapcsolója), az eldobott üzenetek. Ami a Kommandant döntésére vár (csatorna, előzmény, fiókok), bíbor.
const CS_ALLAPOT = { 'él': 'kesz', kimaradt: 'hiba', 'nem indult': 'hiba', 'indul…': 'fut', 'nincs kérve': '' };
function csatornakBlokk(c) {
  if (!c) return null;
  const fej = el('div', { class: 'szakasz-cim' }, el('span', {}, 'Csatornák'),
    el('span', { class: 'halk', title: 'ide megy a NOTRUF, a reggeli helyzet, a Nachtschicht és a közlés-figyelő' }, `értesítés: ${c.elsodleges === 'telegram' ? 'Telegram' : c.elsodleges}`));
  const kert = (c.lista || []).filter((x) => x.kert);
  const sorok = (c.lista || []).map((x) => {
    const var_ = x.kert && x.hianyzik?.length;
    return el('details', { class: `cs-sor${var_ ? ' var' : ''}` },
      el('summary', {}, el('b', {}, x.cim),
        el('span', { class: `cs-allapot ${CS_ALLAPOT[x.allapot] ?? ''}` }, x.allapot),
        x.kuldes_el ? el('span', { class: 'chip', title: 'a válasz és az értesítés kimehet' }, 'küld') : null,
        x.hianyzik?.length ? el('span', { class: 'halk' }, `${x.hianyzik.length} hiányzik`) : null),
      el('div', { class: 'cs-reszlet' },
        x.ok ? el('div', { class: 'cs-ok' }, `Miért nem indult: ${x.ok}`) : null,
        el('div', {}, `Bejövő: ${x.bejovo}`), el('div', {}, `Küldés: ${x.kuldes}`),
        x.hook ? el('div', { class: 'halk' }, `Webhook: ${x.hook}`) : null,
        x.hianyzik?.length ? el('ul', { class: 'ad-hiany' }, x.hianyzik.map((h) => el('li', {}, el('b', {}, h.valtozo), ' — ', h.teendo))) : null));
  });
  const dontes = [];
  if (!kert.length) dontes.push(`Melyik csatorna éljen először (CSATORNAK) — az alap sorrend: ${(c.sorrend || []).map((n) => (c.lista.find((x) => x.nev === n) || {}).cim || n).join(' → ')}.`);
  if (c.elozmeny_forras === 'alap') dontes.push('Az előzmény közös a Telegrammal (alap, mint a kabinban) — vagy külön (CSATORNA_ELOZMENY=kulon).');
  if (c.kapu !== 'el') dontes.push(`A küldés csak éles kapuval megy: a bizalmi kapu most ${c.kapu_nev} (BIZALOM_MOD).`);
  return el('section', { class: 'blokk' }, fej, el('div', { class: 'meroora csatornak' },
    el('div', { class: 'tanulo-szamok' }, `Telegram: a meglévő úton · új csatorna: ${kert.length ? kert.map((x) => x.cim).join(', ') : 'egy sem'} · `
      + `${c.korok || 0} kör · ${c.eldobott || 0} idegen üzenet eldobva · ${c.nem_eles || 0} válasz nélkül (küldés nincs élesítve)`),
    dontes.length ? el('ul', { class: 'cs-dontes' }, el('li', { class: 'ad-hiany-cim' }, 'A te döntésed:'), dontes.map((d) => el('li', {}, d))) : null,
    sorok));
}

// ── FRISSÍTÉS ─────────────────────────────────────────────────
async function frissit({ tortenet = false } = {}) {
  const a = await api('/api/ui/allapot');
  if (a.most) S.eltolas = ms(a.most) - Date.now();
  const valtozott = a.utolso_id !== S.utolsoId;
  S.utolsoId = a.utolso_id;
  S.adat = a;
  balRajzol();
  fejlecRajzol();
  munkapadRajzol();
  // a nyitott közös feladat magától frissül, ha a listában változott (új válasz, összefoglaló, kész) — gépelés közben nem
  const fa = S.feladatAblak;
  if (fa?.jel && !fa.dolgozik) {
    const f = (a.kozos_feladatok || []).find((x) => x.id === fa.id);
    const gepel = fa.test.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA';
    if (f && feladatJel(f) !== fa.jel && !gepel) feladatTolt().catch(hibaKezel);
  }
  if (S.nezet.tipus === 'ugynok' && feladatE(S.nezet.id)) {
    if (!feladatUgynok(S.nezet.id)) { nezetValt({ tipus: 'ugynok', id: 'feldwebel' }); return; }
    ugynokPanelRajzol();
  }
  const kulcs = nezetKulcs();
  if (S.nezet.tipus === 'vita' && ['fut', 'vegrehajtas'].includes(S.vita?.pyramid?.allapot)) await tortenetBetolt({ csendes: true });
  if ((tortenet || valtozott) && !S.futok[kulcs] && S.nezet.tipus !== 'vita' && !LAP_NEZET.includes(S.nezet.tipus)) {
    await tortenetBetolt({ csendes: true });
  }
}

function hibaKezel(e) {
  if (e instanceof Hiba401) return;
  console.warn(e);
  ertesit(e.message || String(e), true);
}

// VISSZA: belépés nélkül megnyitott védett lap (régi műszerfal, Telegramban kapott link) → a szerver ide küld
// `?vissza=…`-val; a belépés után oda megyünk vissza. Csak saját, relatív útra (nincs nyitott átirányítás).
const VISSZA_ERVENY_MS = 15 * 60 * 1000;
function visszaJo(v) { return typeof v === 'string' && /^\/(?!\/)[^\\\s]*$/.test(v) && (v.startsWith('/dashboard') || v.startsWith('/api/')); }
function visszaMegjegyez() {
  const v = new URLSearchParams(location.search).get('vissza');
  if (!v) return;
  if (visszaJo(v)) ir('kabin.vissza', { v, t: Date.now() });
  history.replaceState(null, '', '/app/');
}
function visszaUgras() {
  const m = olvas('kabin.vissza', null);
  if (!m) return false;
  try { localStorage.removeItem('kabin.vissza'); } catch { /* privát mód */ }
  if (!visszaJo(m.v) || Date.now() - (m.t || 0) > VISSZA_ERVENY_MS) return false;
  location.replace(m.v);
  return true;
}

async function indit() {
  try {
    S.adat = await api('/api/ui/allapot');
  } catch (e) {
    if (!(e instanceof Hiba401)) {
      document.getElementById('gyoker').replaceChildren(el('div', { class: 'atirat-ures' }, el('b', {}, 'A Bridge most nem válaszol'), e.message));
    }
    return;
  }
  if (visszaUgras()) return;
  if (S.adat.most) S.eltolas = ms(S.adat.most) - Date.now();
  S.utolsoId = S.adat.utolso_id;
  const mentett = olvas('kabin.nezet', null);
  if (mentett?.tipus === 'szef') { mentett.tipus = 'bongeszo'; delete mentett.id; }   // a Széf a Böngésző lap alá költözött
  const atv = olvas('kabin.atvetel', null);
  if (atv && Date.now() - (atv.t || 0) < 30 * 60 * 1000) {
    try { localStorage.removeItem('kabin.atvetel'); } catch { /* privát mód */ }
    S.nezet = { tipus: 'bongeszo', id: atv.id };
  } else if (mentett && (mentett.tipus === 'postalada' || mentett.tipus === 'mittettem' || LAP_NEZET.includes(mentett.tipus) || (mentett.tipus === 'ugynok' && (UGYNOK[mentett.id] || feladatUgynok(mentett.id))) || mentett.tipus === 'vita')) S.nezet = mentett;
  kabinEpit();
  balRajzol(); fejlecRajzol(); munkapadRajzol();
  S.ref.atirat.replaceChildren(el('div', { class: 'atirat-ures' }, 'Betöltés…'));
  tortenetBetolt().catch((e) => {
    if (S.nezet.tipus === 'vita') nezetValt({ tipus: 'ugynok', id: 'feldwebel' });
    else hibaKezel(e);
  });
  clearInterval(S.idozito);
  S.idozito = setInterval(() => { if (document.visibilityState === 'visible') frissit({}).catch(hibaKezel); }, 12000);
  // 12-12: az Áttekintés számai (fejléc, bal sáv) és — ha nyitva van — maga a nézet
  clearInterval(S.at.idozito);
  S.at.idozito = setInterval(() => { if (document.visibilityState === 'visible') attekintesFrissit({}); }, AT_PERIODUS_MS);
  if (S.nezet.tipus !== 'attekintes') attekintesFrissit({});
}

document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && S.idozito) { frissit({}).catch(hibaKezel); attekintesFrissit({}); }
  olvasKuld();                       // 12-02: a háttérben kész kör most lett olvasott
});
addEventListener('keydown', (e) => { if (e.key === 'Escape') fiokZar(); });
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/app/sw.js', { scope: '/app/' }).catch(() => {});
temaAlkalmaz(olvas('kabin.tema', 'auto'));
// 12-02: az OpenUI-felület gombjai a kabin útjain mennek (openui.js); a belső link nézetet vált, a „vissza” visszahoz
openuiBeallit({
  kuldes, ertesit, api,
  chatbe: () => { if (S.nezet.tipus !== 'ugynok' || !UGYNOK[S.nezet.id] || S.nezet.id === 'faber') nezetValt({ tipus: 'ugynok', id: 'feldwebel' }); },
  nezetre: (ut) => {
    history.replaceState({ ouNezet: { ...S.nezet } }, '');
    history.pushState({}, '', ut);
    nezetParam();
    const uj = olvas('kabin.nezet', S.nezet);
    history.replaceState({ ouNezet: uj }, '');
    nezetValt(uj);
  },
});
addEventListener('popstate', (ev) => { if (ev.state?.ouNezet) nezetValt(ev.state.ouNezet); });
visszaMegjegyez();
atvetelMegjegyez();
nezetParam();
indit();

// ── FÜL (2026-11-30, Opus-prompt 12/7) ──────────────────────
// A felvett megbeszélés (ful.py). MAGÁTÓL SEMMI NEM HALLGAT: a mikrofont csak a „Felvétel” gomb (arany) kéri el, és amíg
// a felvétel megy, a lap tetején — minden nézetben — jól látható jelzés áll (● FELVÉTEL, az eltelt idő, Leállítás). A
// felvétel `darab_s` másodperces darabokban, `atfedes_s` átfedéssel töltődik fel (két felvevő fut egyszerre az
// átfedés idejére); a darab azonnal megy, sorban, így a lap bezárása sem viszi el, ami már megvan. A hangfájl
// feltöltése ELŐTT a hossz, az átíró és az ára kimondva. A teendő-javaslat a meglévő `/api/ui/draft/dont` úton dől el.
const FUL = { rec: null, fajl: null };
const fulPerc = (mp) => { mp = Math.max(0, Math.round(mp)); const o = Math.floor(mp / 3600), p = Math.floor(mp % 3600 / 60), s = mp % 60;
  return o ? `${o}:${String(p).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${String(p).padStart(2, '0')}:${String(s).padStart(2, '0')}`; };
const fulHossz = (mp) => (mp < 60 ? `${Math.round(mp)} mp` : mp < 3600 ? `${Math.round(mp / 60)} perc` : `${Math.floor(mp / 3600)} óra ${Math.round(mp % 3600 / 60)} perc`);

function fulJelzes() {
  const r = FUL.rec;
  let sav = document.getElementById('ful-jelzes');
  if (!r) { sav?.remove(); document.body.classList.remove('ful-megy'); return; }
  if (!sav) {
    sav = el('div', { id: 'ful-jelzes', class: 'ful-jelzes', role: 'status', 'aria-live': 'polite' });
    document.body.append(sav);
  }
  document.body.classList.add('ful-megy');
  const eltelt = (performance.now() - r.kezdet) / 1000;
  sav.replaceChildren(
    el('span', { class: 'ful-pont', 'aria-hidden': 'true' }),
    el('b', {}, r.leall ? 'FELVÉTEL LEZÁRVA — feltöltés…' : 'FELVÉTEL'),
    el('span', { class: 'ful-ido' }, fulPerc(eltelt)),
    el('span', { class: 'halk ful-darab' }, `${r.jel} · ${r.feltoltve} darab feltöltve${r.hiba ? ` · ${r.hiba}` : ''}`),
    r.leall ? null : el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'button', onclick: fulLeallit,
      title: 'A felvétel leáll; ami még nincs fent, feltöltöm, aztán átírom' }, '■ Leállítás'),
    el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => nezetValt({ tipus: 'ful', id: String(r.id) }),
      title: 'A felvétel lapja' }, 'Megnézem'));
}

function fulElhagy(e) {
  if (FUL.rec) { e.preventDefault(); e.returnValue = 'A felvétel még megy.'; }
}

async function fulInditas(cim, resztvevok, hiba) {
  if (FUL.rec) return;
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    hiba.hidden = false; hiba.textContent = 'Ez a böngésző nem tud hangot felvenni (MediaRecorder kell).';
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
  } catch (e) {
    hiba.hidden = false; hiba.textContent = `A mikrofont nem kaptam meg: ${e.message || e.name}. Engedélyezd a böngészőben, és nyomd meg újra.`;
    return;
  }
  const mime = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4'].find((m) => MediaRecorder.isTypeSupported?.(m)) || '';
  let j;
  try {
    j = await api('/api/ui/ful/uj', { method: 'POST', body: { cim, resztvevok, kezdet_ms: Date.now(), mime } });
  } catch (e) {
    stream.getTracks().forEach((t) => t.stop());
    if (e instanceof Hiba401) return;
    hiba.hidden = false; hiba.textContent = e.message;
    return;
  }
  FUL.rec = { stream, id: j.id, jel: j.jel, mime, n: 0, kezdet: performance.now(), darabMs: (j.darab_s || 300) * 1000,
    atfedesMs: (j.atfedes_s || 3) * 1000, aktiv: [], kesz: {}, kov: 0, kuld: false, feltoltve: 0, hiba: '', leall: false };
  fulDarabIndit(FUL.rec);
  FUL.rec.ora = setInterval(fulJelzes, 1000);
  window.addEventListener('beforeunload', fulElhagy);
  S.cimEredeti = S.cimEredeti || document.title;
  document.title = `● Felvétel — ${S.cimEredeti}`;
  fulJelzes();
  balRajzol();
  tortenetBetolt({ csendes: true });
}

function fulDarabIndit(r) {
  const n = r.n++;
  const kezdet = performance.now() - r.kezdet;
  const mr = new MediaRecorder(r.stream, { ...(r.mime ? { mimeType: r.mime } : {}), audioBitsPerSecond: 32000 });
  const reszek = [];
  const d = { mr, n, kezdet };
  mr.ondataavailable = (e) => { if (e.data && e.data.size) reszek.push(e.data); };
  mr.onstop = () => {
    r.aktiv = r.aktiv.filter((x) => x !== d);
    r.kesz[n] = { blob: new Blob(reszek, { type: mr.mimeType || r.mime || 'audio/webm' }), kezdet,
      hossz: performance.now() - r.kezdet - kezdet, probak: 0 };
    if (r.leall && !r.aktiv.length) r.stream.getTracks().forEach((t) => t.stop());   // a mikrofon jelzése is kialszik
    fulKuldes(r);
  };
  mr.start(1000);
  r.aktiv.push(d);
  // a következő darab az átfedéssel ELŐBB indul; ez a darab az átfedés végén áll le
  d.idozito = setTimeout(() => {
    if (r.leall) return;
    fulDarabIndit(r);
    d.leallito = setTimeout(() => { if (mr.state !== 'inactive') mr.stop(); }, r.atfedesMs);
  }, r.darabMs - r.atfedesMs);
}

async function fulKuldes(r) {
  if (r.kuld) return;
  r.kuld = true;
  try {
    while (r.kesz[r.kov]) {
      const n = r.kov;
      const x = r.kesz[n];
      const utolso = r.leall && !r.aktiv.length && n === r.n - 1;
      const fd = new FormData();
      fd.append('fajl', x.blob, `ful_${r.id}_${n + 1}.${(x.blob.type || '').includes('mp4') ? 'm4a' : (x.blob.type || '').includes('ogg') ? 'ogg' : 'webm'}`);
      fd.append('id', String(r.id)); fd.append('n', String(n));
      fd.append('kezdet_ms', String(Math.round(x.kezdet))); fd.append('hossz_ms', String(Math.round(x.hossz)));
      fd.append('utolso', utolso ? '1' : '0');
      try {
        const v = await fetch('/api/ui/ful/darab', { method: 'POST', credentials: 'same-origin', body: fd });
        const j = await v.json().catch(() => ({}));
        if (v.status === 401) { r.hiba = 'a belépés lejárt — lépj be újra, a felvétel helyben megvan'; break; }
        if (!v.ok) throw new Error(j.hiba || `HTTP ${v.status}`);
        delete r.kesz[n];
        r.kov += 1; r.feltoltve += 1; r.hiba = '';
        if (utolso) { fulVege(r); return; }
      } catch (e) {
        x.probak += 1;
        r.hiba = `a(z) ${n + 1}. darab feltöltése nem ment (${x.probak}. próba): ${e.message}`;
        fulJelzes();
        if (x.probak >= 5) break;
        await new Promise((ok) => setTimeout(ok, 3000 * x.probak));
      }
    }
  } finally {
    r.kuld = false;
    fulJelzes();
  }
  // ha a leállítás után minden lement, de a záró jelzés elmaradt: kimondott lezárás (különben a cron zárná 20 perc után)
  if (r.leall && !r.aktiv.length && r.kov === r.n && FUL.rec === r) {
    api('/api/ui/ful/dont', { method: 'POST', body: { id: r.id, muvelet: 'lezar' } }).catch(() => {}).finally(() => fulVege(r));
  }
}

function fulLeallit() {
  const r = FUL.rec;
  if (!r || r.leall) return;
  r.leall = true;
  for (const d of [...r.aktiv]) {
    clearTimeout(d.idozito); clearTimeout(d.leallito);
    if (d.mr.state !== 'inactive') d.mr.stop();
  }
  fulJelzes();
}

function fulVege(r) {
  if (FUL.rec !== r) return;
  clearInterval(r.ora);
  FUL.rec = null;
  window.removeEventListener('beforeunload', fulElhagy);
  if (S.cimEredeti) document.title = S.cimEredeti;
  fulJelzes();
  ertesit(`${r.jel}: a felvétel fent van, átírom.`);
  balRajzol();
  nezetValt({ tipus: 'ful', id: String(r.id) });
}

function fulFajlHossz(fajl) {
  return new Promise((ok) => {
    const url = URL.createObjectURL(fajl);
    const a = new Audio();
    const vege = (mp) => { URL.revokeObjectURL(url); ok(Number.isFinite(mp) ? mp : 0); };
    a.preload = 'metadata';
    a.onloadedmetadata = () => vege(a.duration);
    a.onerror = () => vege(0);
    setTimeout(() => vege(0), 8000);
    a.src = url;
  });
}

function fulRajzol(m, r) {
  const lap = el('div', { class: 'mt-lap ek-lap ful-lap' });
  lap.append(el('div', { class: 'mt-bevezeto' },
    el('b', {}, 'Megbeszélés vagy hívás → átirat → teendő-javaslat → tudásbázis. '),
    'Csak akkor hallgatok, ha te indítod: a „Felvétel” gombbal (itt, a mikrofonnal), egy feltöltött hangfájllal, vagy Telegramon a „fül” feliratú hanggal. A teendők javaslatok: te döntesz róluk, kifelé semmit nem küldök.',
    el('div', { class: 'halk' }, `Átíró: ${m.atiro_nev} — ${m.atiro_ar}${m.atiro_felho ? ' (felhő)' : ''}. `
      + `Beszélők: ${m.beszelok}. Tudásbázis: ${m.tudasbazis_ut}.`),
    el('div', { class: 'halk' }, m.hang_megorzes ? 'A hangfájlt MEGŐRZÖM (FUL_HANG_MEGORZES be van kapcsolva).'
      : `A hangfájlt az átírás után törlöm, csak az átirat marad.${m.atiro === 'studio' ? ' A Studio a feltöltött hangot a saját munkaterületén 30 napig tartja (a Studio szabálya).' : ''}`
      + ` · ${m.tartos ? 'Postgres' : 'memória (újraindulásig)'}`)));
  if (r && !r.hiba) lap.append(fulReszlet(r));
  else if (r && r.hiba) lap.append(el('div', { class: 'ures' }, `A felvétel nem nyílik meg: ${r.hiba}`));
  // ── a vezérlő: felvétel és feltöltés ──
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const cim = el('input', { class: 'ful-mezo', placeholder: 'Mi ez? (pl. „Bérleti szerződés — Kovács Éva”)', maxlength: '160', 'aria-label': 'A felvétel címe' });
  const resz = el('input', { class: 'ful-mezo', placeholder: 'Résztvevők e-mail-címe, vesszővel (elhagyható)', maxlength: '600', 'aria-label': 'Résztvevők' });
  const fajlInput = el('input', { type: 'file', accept: 'audio/*,video/mp4,video/webm,.m4a,.mp3,.ogg,.oga,.opus,.wav,.webm,.flac', hidden: true });
  const ajanlatHely = el('div', {});
  fajlInput.onchange = async () => {
    const fajl = fajlInput.files?.[0];
    fajlInput.value = '';
    if (!fajl) return;
    if (fajl.size > m.max_darab_bajt) { hiba.hidden = false; hiba.textContent = `A fájl túl nagy (${Math.round(fajl.size / 1048576)} MB, legfeljebb ${Math.round(m.max_darab_bajt / 1048576)} MB).`; return; }
    hiba.hidden = true;
    const hossz = await fulFajlHossz(fajl);
    let aj = null;
    try { aj = await api(`/api/ui/ful/ajanlat?hossz_s=${Math.round(hossz)}`); } catch (e) { if (e instanceof Hiba401) return; }
    const gombok = el('div', { class: 'gomb-sor' });
    const kuld = async () => {
      gombok.querySelectorAll('button').forEach((b) => { b.disabled = true; });
      const fd = new FormData();
      fd.append('fajl', fajl, fajl.name); fd.append('cim', cim.value.trim()); fd.append('resztvevok', resz.value.trim());
      fd.append('hossz_s', String(Math.round(hossz)));
      if (fajl.lastModified && hossz && Date.now() - fajl.lastModified < 30 * 86400e3) fd.append('kezdet_ms', String(Math.round(fajl.lastModified - hossz * 1000)));
      try {
        const v = await fetch('/api/ui/ful/feltolt', { method: 'POST', credentials: 'same-origin', body: fd });
        if (v.status === 401) { belepesNezet(); return; }
        const j = await v.json().catch(() => ({}));
        if (!v.ok) throw new Error(j.hiba || `HTTP ${v.status}`);
        ertesit(`${j.jel}: feltöltve, átírom.`);
        nezetValt({ tipus: 'ful', id: String(j.id) });
      } catch (e) {
        hiba.hidden = false; hiba.textContent = e.message;
        gombok.querySelectorAll('button').forEach((b) => { b.disabled = false; });
      }
    };
    gombok.append(el('button', { class: 'gomb gomb-fo', type: 'button', onclick: kuld, title: 'Feltöltöm és átírom' }, 'Átírom'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => ajanlatHely.replaceChildren() }, 'Mégse'));
    ajanlatHely.replaceChildren(el('div', { class: 'ek-ugy ful-ajanlat' },
      el('div', { class: 'ek-fej' }, el('b', {}, fajl.name), el('span', { class: 'chip' }, `${Math.round(fajl.size / 1024)} KB`),
        hossz ? el('span', { class: 'chip' }, fulHossz(hossz)) : el('span', { class: 'chip' }, 'a hossza nem olvasható')),
      el('div', {}, aj ? aj.szoveg : 'Az árat nem kaptam meg.'),
      aj && !aj.bekotve ? el('div', { class: 'kartya-hiba' }, `Ez az átíró nincs bekötve: ${aj.hiany}`) : null,
      el('div', { class: 'halk' }, 'Előbb nézd meg a hosszt és az árat; csak az „Átírom” után töltöm fel.'), gombok));
  };
  const megy = !!FUL.rec;
  lap.append(el('div', { class: 'szakasz-cim' }, 'Új felvétel'),
    el('div', { class: 'ek-ugy ful-vezerlo' }, cim, resz,
      el('div', { class: 'gomb-sor' },
        megy ? el('button', { class: 'gomb gomb-fo ful-felvetel', type: 'button', onclick: fulLeallit }, '■ Leállítás')
          : el('button', { class: 'gomb gomb-fo ful-felvetel', type: 'button', title: 'A böngésző most kéri el a mikrofont; a felvétel jelzése a lap tetején áll, amíg meg nem állítod',
            onclick: () => fulInditas(cim.value.trim(), resz.value.trim(), hiba) }, '● Felvétel'),
        el('button', { class: 'gomb', type: 'button', disabled: megy || null, onclick: () => fajlInput.click(),
          title: 'Egy kész hangfájl (telefonos felvétel, diktafon): előbb megmutatom a hosszát és az árát' }, 'Hangfájl feltöltése'),
        fajlInput),
      el('div', { class: 'halk' }, megy ? `A felvétel megy (${FUL.rec.jel}) — a jelzés a lap tetején áll, bármelyik nézetben vagy.`
        : `A felvétel ${Math.round(m.darab_s / 60)} perces darabokban töltődik fel; a lap bezárása sem viszi el, ami már fent van.`),
      hiba, ajanlatHely));
  const lista = m.felvetelek || [];
  lap.append(el('div', { class: 'szakasz-cim' }, `Felvételek (${lista.length})`));
  if (!lista.length) lap.append(el('div', { class: 'ures' }, 'Még nincs felvétel. Amíg nem indítasz egyet, semmit nem hallok.'));
  else lap.append(el('div', { class: 'lj-irat-lista' }, lista.map((f) => el('button', {
    class: `lj-irat ful-sor${f.var_dontesre ? ' var' : ''}${r && String(r.id) === String(f.id) ? ' kert' : ''}`, type: 'button',
    title: 'Az átirat és a teendők megnyitása', onclick: () => nezetValt({ tipus: 'ful', id: String(f.id) }),
  }, el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, f.jel), el('b', {}, f.cim),
    el('span', { class: `chip ful-allapot ${f.allapot}` }, f.allapot_nev),
    el('span', { class: 'halk ek-ido' }, f.kezdet ? relativ(f.kezdet) : '')),
  el('div', { class: 'em-sor halk' }, `${f.hossz} · ${f.forras_nev} · ${f.mondat} mondat · ${f.teendo} teendő-javaslat`
    + (f.darab > 1 ? ` · ${f.darab_kesz}/${f.darab} darab átírva` : '') + (f.hiba ? ` · ${f.hiba}` : ''))))));
  S.ref.atirat.replaceChildren(lap);
  if (r) lap.querySelector('.ful-reszlet')?.scrollIntoView({ block: 'start' });
}

function fulReszlet(f) {
  const kartya = el('section', { class: 'ek-ugy ful-reszlet' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const dont = async (muvelet, gomb) => {
    gomb.disabled = true;
    try { await api('/api/ui/ful/dont', { method: 'POST', body: { id: f.id, muvelet } }); tortenetBetolt({ csendes: true }); }
    catch (e) { if (e instanceof Hiba401) return; hiba.hidden = false; hiba.textContent = e.message; gomb.disabled = false; }
  };
  const tb = f.tudasbazis || {};
  kartya.append(...[
    el('div', { class: 'ek-fej' }, el('span', { class: 'ek-szam' }, f.jel), el('b', {}, f.cim),
      el('span', { class: `chip ful-allapot ${f.allapot}` }, f.allapot_nev),
      el('span', { class: 'halk ek-ido' }, f.kezdet ? new Date(ms(f.kezdet)).toLocaleString('hu-HU', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '')),
    el('div', { class: 'em-sor halk' }, `${f.hossz} · ${f.forras_nev} · ${f.atiro_nev} · ${f.darab} darab`
      + (f.darab_hiba ? ` (${f.darab_hiba} hibás)` : '')),
    el('div', { class: 'em-sor halk' }, f.hang.megorizve ? 'A hang megőrizve.' : f.hang.torolve
      ? `A hang törölve a Bridge-ből (${relativ(f.hang.torolve)}).${f.hang.studio_marad ? ' A Studio-munkaterületen 30 napig megvan.' : ''}`
      : 'A hang az átírásig a Bridge-ben van, utána törlöm.'),
    f.ar?.szoveg ? el('div', { class: 'em-sor halk' }, f.ar.szoveg) : null,
    f.allapot === 'jovahagyasra_var' ? el('div', { class: 'ek-teendo var' }, el('b', {}, 'A jóváhagyásodra vár: '), f.ar?.szoveg || '',
      el('div', { class: 'gomb-sor' }, el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'button', onclick: (e) => dont('jovahagy', e.currentTarget) }, 'Átírom'),
        el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (e) => dont('elvet', e.currentTarget) }, 'Elvetem'))) : null,
    ['felvesz', 'var', 'atiras', 'utofeldolgozas'].includes(f.allapot) ? el('div', { class: 'em-sor' },
      el('span', { class: 'chip ful-allapot atiras' }, `${f.darab_kesz}/${f.darab} darab átírva`),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => tortenetBetolt({ csendes: true }) }, 'Frissítem')) : null,
    f.hiba ? el('div', { class: 'kartya-hiba' }, f.hiba) : null,
    el('div', { class: 'em-sor halk' }, `Tudásbázis: ${tb.nev || '—'}${tb.ok && tb.allapot !== 'atadva' ? ` (${tb.ok})` : ''}`),
    (f.resztvevok || []).length ? el('div', { class: 'em-sor' }, el('span', { class: 'halk' }, 'Résztvevők:'),
      ...f.resztvevok.map((x) => el('span', { class: 'chip em-cim' }, `${x.nev || ''}${x.email ? ` <${x.email}>` : ''}${x.honnan === 'naptar' ? ' · naptár' : ''}`)),
      (f.emberek?.szemelyek || []).length ? el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => nezetValt({ tipus: 'emberek' }) }, 'Az Emberek lapon') : null) : null,
  ].filter(Boolean));
  const teendok = f.teendok || [];
  if (['kesz'].includes(f.allapot) || teendok.length) {
    kartya.append(el('div', { class: 'szakasz-cim' }, `Teendő-javaslatok (${teendok.length})`));
    if (!teendok.length) kartya.append(el('div', { class: 'ures' }, `Nem jött ki teendő.${f.teendo_info?.ok ? ` (${f.teendo_info.ok})` : ''}`));
    else kartya.append(el('div', { class: 'ek-lista' }, teendok.map(fulTeendo)));
    if (f.teendo_info?.ok && teendok.length) kartya.append(el('div', { class: 'halk' }, f.teendo_info.ok));
  }
  const mondatok = f.mondatok || [];
  kartya.append(el('div', { class: 'szakasz-cim' }, `Átirat (${mondatok.length} mondat)`));
  if (!mondatok.length) kartya.append(el('div', { class: 'ures' }, ['kesz', 'hiba'].includes(f.allapot) ? 'Az átirat üres.' : 'Az átirat még készül.'));
  else kartya.append(el('div', { class: 'ful-atirat' }, mondatok.map((x) => el('div', { class: `ful-mondat${x.hiany ? ' hiany' : ''}` },
    el('span', { class: 'ful-t' }, x.ido), el('span', {}, x.szoveg)))));
  kartya.append(el('details', { class: 'ek-zart' }, el('summary', {}, 'Mi történt vele'),
    el('div', { class: 'em-kapcsolatok' }, (f.tortenet || []).map((x) => el('div', { class: 'em-sor halk' }, `${relativ(x.ido)} · ${x.mi}`)))), hiba);
  return kartya;
}

function fulTeendo(t) {
  const sor = el('div', { class: 'gomb-sor' });
  const hiba = el('div', { class: 'kartya-hiba', hidden: true });
  const fuggo = t.allapot === 'pending';
  const dont = async (dontes) => {
    sor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api('/api/ui/draft/dont', { method: 'POST', body: { id: t.draft_id, dontes } });
      const e = j.eredmeny || {};
      ertesit(dontes === 'reject' ? 'Elvetve.' : e.calendar_created ? 'Jóváhagyva — beírtam a naptárba.' : 'Jóváhagyva.');
      tortenetBetolt({ csendes: true });
    } catch (e) {
      if (e instanceof Hiba401) return;
      hiba.hidden = false; hiba.textContent = e.message;
      sor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };
  if (fuggo && t.draft_id) sor.append(el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'button', onclick: () => dont('approve'),
    title: t.kind === 'calendar' ? 'Beírom a naptáradba' : 'Elfogadom emlékeztetőnek' }, t.kind === 'calendar' ? 'Beírom a naptárba' : 'Elfogadom'),
  el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => dont('reject') }, 'Nem kell'));
  const ki = { kommandant: 'te', partner: 'a partner' }[t.ki_modell || t.ki] || 'a beszélő nem azonosított';
  const allapot = { pending: 'a döntésedre vár', approved: 'jóváhagyva', created: 'beírva a naptárba', rejected: 'elvetve' }[t.allapot] || 'ismeretlen';
  return el('section', { class: `ek-ugy em-kartya${fuggo ? ' var' : ''}` },
    el('div', { class: 'ek-fej' }, el('b', {}, t.mit), t.mikorra ? el('span', { class: 'chip ek-hatarido' }, t.mikorra.replace('T', ' ')) : t.mikorra_szo ? el('span', { class: 'chip' }, `„${t.mikorra_szo}”`) : null,
      el('span', { class: `chip lj-allapot${fuggo ? ' kerdes' : ''}` }, allapot)),
    el('blockquote', { class: 'lj-idezet' }, `[${t.ido || '?'}] „${t.idezet}”`),
    el('div', { class: 'halk' }, `Ki mondta: ${ki} · ${t.modszer === 'kod' ? 'a kód olvasta ki' : 'a modell olvasta ki (az idézet szó szerint az átiratban áll)'}${t.kinek ? ` · kinek: ${t.kinek}` : ''}${t.draft_id ? ` · javaslat #${t.draft_id}` : ''}`),
    sor, hiba);
}
