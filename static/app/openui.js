// OPENUI A KABINBAN (2026-12-02) — az ügynök válaszának ```openui blokkja élő felületté rajzolva.
//
// A Kommandant (12-02): „és a kabinba minden agent tudja használni ezt is”. A nyelvet a felsőbb lang-core elemzője
// olvassa (openui/openui-lang.min.js: előre buildelt, rögzített bundle, React nélkül — lásd openui/UPSTREAM.md); a
// rajzolás ez a fájl: vanilla DOM, a kabin bőrével (app.css `.ou-*`). Build-lépés nincs.
//
// BIZTONSÁG: a generált felület ADAT. Minden szöveg `textContent`-ként megy (nincs innerHTML), a diagram SVG-elemekből
// épül. Kép, iframe, szkript, külső erőforrás nincs a könyvtárban. Link csak gombon: a saját kabin-utunkra (`/app/…`,
// `?nezet=…`) megy, a külső https-link jelölve (↗ domain) és új lapon, minden más letiltva. A gomb és az űrlap SEMMIT
// nem csinál közvetlenül: a mondatát (és az űrlap értékeit) a Bridge-nek küldi (`/api/ui/openui/esemeny`), az a
// Kommandant üzeneteként fut, és a kifelé ható lépés ott csak javaslat lesz a munkapadon (openui_bekotes.kapu_elott).
//
// VALAHOVA + VISSZA: a gomb a válaszhoz visz (új kör ugyanebben az ablakban); a gombnyomás buborékján „↑ a
// felülethez” ugrik vissza a blokkhoz. A belső link a nézetet váltja; a böngésző „vissza”-ja visszahoz.
import * as OU from './openui/openui-lang.min.js';

const K = { kuldes: null, ertesit: null, api: null, nezetre: null, chatbe: null };
export function beallit(fv) { Object.assign(K, fv); }

const SVGNS = 'http://www.w3.org/2000/svg';
const FORRASOK = new Map();
let szamlalo = 0;
let elemzo = null;
const SZAM = new Intl.NumberFormat('hu-HU', { maximumFractionDigits: 2 });

// a md() a blokk helyére ezt a helyőrzőt teszi (a forrás itt marad, nem a DOM-ban); a figyelő rajzolja ki
const unesc = (s) => String(s).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
export function hely(kodEscapelve) {
  const id = String(++szamlalo);
  FORRASOK.set(id, unesc(kodEscapelve));
  return `<div class="ou-hely" data-ou="${id}"></div>`;
}

// FNV-1a: a blokk rövid azonosítója (a gombnyomás erről talál vissza)
export function blokkId(s) {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return h.toString(16).padStart(8, '0');
}

function e(tag, cls, ...gy) {
  const x = document.createElement(tag);
  if (cls) x.className = cls;
  for (const g of gy.flat(Infinity)) if (g != null && g !== false) x.append(g instanceof Node ? g : document.createTextNode(String(g)));
  return x;
}
function s(tag, attrs = {}, ...gy) {
  const x = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) x.setAttribute(k, String(v));
  for (const g of gy) if (g != null) x.append(g instanceof Node ? g : document.createTextNode(String(g)));
  return x;
}
const szam = (v) => (typeof v === 'number' && Number.isFinite(v) ? SZAM.format(v) : v == null ? '–' : String(v));
const elem = (v) => v && typeof v === 'object' && v.type === 'element' && typeof v.typeName === 'string';
const tomb = (v) => (Array.isArray(v) ? v : []);

// TextContent: **félkövér** és `kód` — DOM-csomópontokkal, escape nélkül is biztonságosan (nincs HTML)
function rovidMd(szoveg) {
  const ki = document.createDocumentFragment();
  const re = /\*\*([^*\n]+?)\*\*|`([^`\n]+)`/g;
  let i = 0; let m;
  const t = String(szoveg ?? '');
  while ((m = re.exec(t))) {
    if (m.index > i) ki.append(t.slice(i, m.index));
    ki.append(m[1] != null ? e('strong', null, m[1]) : e('code', null, m[2]));
    i = m.index + m[0].length;
  }
  if (i < t.length) ki.append(t.slice(i));
  return ki;
}

// ── elemzés ────────────────────────────────────────────────────
export function elemez(forras) {
  elemzo ||= OU.createParser(OU.SEMA, OU.GYOKER);
  const r = elemzo.parse(forras);
  const hibak = [];
  const gyoker = OU.evaluateRoot(r, { ctx: { getState: () => null, resolveRef: () => null }, library: { components: {} }, store: null, errors: hibak });
  return { gyoker, hibak: [...(r.meta?.errors || []), ...hibak], hianyos: Boolean(r.meta?.incomplete) };
}

// ── akciók ─────────────────────────────────────────────────────
function sajatUt(u) { return typeof u === 'string' && (/^\/app(\/|\?|$)/.test(u) || /^\?nezet=/.test(u)); }
function kulsoUt(u) { try { const x = new URL(u); return x.protocol === 'https:' ? x : null; } catch { return null; } }

function lepesek(akcio, cimke) {
  const st = tomb(akcio?.steps);
  return st.length ? st : [{ type: 'continue_conversation', message: cimke }];
}

function gombKattint(gomb, ctx, urlapGyujt) {
  const st = lepesek(gomb.props.action, gomb.props.label);
  const nyit = st.find((x) => x.type === 'open_url');
  const mond = st.find((x) => x.type === 'continue_conversation');
  if (mond) {
    let urlap = null;
    if (urlapGyujt) { urlap = urlapGyujt(); if (urlap === false) return; }
    const adat = { gomb: String(gomb.props.label || '').slice(0, 120), uzenet: String(mond.message || gomb.props.label || '').slice(0, 2000),
      urlap: urlap || {}, blokk: ctx.id };
    if (mond.context != null) adat.urlap = { ...adat.urlap, kontextus: JSON.stringify(mond.context).slice(0, 2000) };
    if (!K.kuldes) return;
    K.chatbe?.();
    K.kuldes(esemenySzoveg(adat), [], adat);
    return;
  }
  if (nyit && sajatUt(nyit.url)) { K.nezetre?.(nyit.url.startsWith('?') ? `/app/${nyit.url}` : nyit.url); return; }
  const kulso = nyit && kulsoUt(nyit.url);
  if (kulso) window.open(kulso.href, '_blank', 'noopener,noreferrer');
}

// ugyanaz a szöveg, mint a szerveré (openui_bekotes.esemeny_szoveg) — a buborék a válaszig ezt mutatja
export function esemenySzoveg({ gomb, uzenet, urlap, blokk }) {
  const sorok = [`[Felület · «${gomb}»${blokk ? ` · ou:${blokk}` : ''}]`, (uzenet || '').trim() || gomb];
  const m = Object.entries(urlap || {});
  if (m.length) sorok.push('Űrlap:', ...m.map(([k, v]) => `- ${k}: ${String(v).replace(/\n/g, ' ')}`));
  return sorok.join('\n');
}

// ── komponensek ────────────────────────────────────────────────
const R = {};
function rajzElem(n, ctx) {
  if (Array.isArray(n)) return n.map((x) => rajzElem(x, ctx));
  if (!elem(n)) return typeof n === 'string' || typeof n === 'number' ? e('div', 'ou-szoveg', szam(n)) : null;
  const f = R[n.typeName];
  return f ? f(n.props || {}, ctx, n) : null;
}

R.Card = (p, ctx) => e('section', `ou-kartya ou-${p.variant || 'card'}`, rajzElem(tomb(p.children), ctx));
R.Stack = (p, ctx) => e('div', `ou-stack ou-${p.direction === 'row' ? 'sor' : 'oszlop'} ou-gap-${p.gap || 'm'}`, rajzElem(tomb(p.children), ctx));
R.CardHeader = (p) => e('header', 'ou-fej', p.title ? e('h3', null, p.title) : null, p.subtitle ? e('p', null, p.subtitle) : null);
R.TextContent = (p) => e('p', `ou-szoveg ou-meret-${p.size || 'default'}`, rovidMd(p.text));
R.Callout = (p) => e('div', `ou-callout ou-${p.variant || 'info'}`, e('b', null, p.title || ''), e('span', null, rovidMd(p.description)));
R.Stat = (p) => e('div', 'ou-stat', e('span', 'ou-stat-cimke', p.label || ''),
  e('span', 'ou-stat-ertek', szam(p.value), p.unit ? e('small', null, ` ${p.unit}`) : null),
  p.delta ? e('span', `ou-stat-valt ou-${p.trend || 'flat'}`, p.delta) : null);
R.TagBlock = (p) => e('div', 'ou-cimkek', tomb(p.tags).map((t) => e('span', 'ou-cimke', String(t))));
R.ListBlock = (p) => e(p.variant === 'number' ? 'ol' : 'ul', 'ou-lista', tomb(p.items).filter(elem).map((it) => e('li', null,
  e('span', null, it.props.title || ''), it.props.subtitle ? e('small', null, ` — ${it.props.subtitle}`) : null)));
R.Timeline = (p) => e('ol', 'ou-ido', tomb(p.items).filter(elem).map((it) => e('li', `ou-${it.props.status || 'pont'}`,
  e('span', 'ou-ido-datum', it.props.date || ''), e('b', null, it.props.title || ''), it.props.details ? e('span', 'ou-ido-reszlet', rovidMd(it.props.details)) : null)));

function tablazat(fej, sorok, jobbra, kiemel = new Set()) {
  return e('div', 'ou-tabla-gorget', e('table', 'ou-tabla',
    e('thead', null, e('tr', null, fej.map((h, j) => e('th', jobbra[j] ? 'ou-szam' : null, h)))),
    e('tbody', null, sorok.map((r, i) => e('tr', null, r.map((c, j) => e('td', [jobbra[j] ? 'ou-szam' : '', kiemel.has(`${i}/${j}`) ? 'ou-legjobb' : ''].join(' ').trim() || null, c)))))));
}
R.Table = (p, ctx) => {
  const cols = tomb(p.columns).filter(elem).map((c) => c.props);
  const n = Math.min(Math.max(0, ...cols.map((c) => tomb(c.data).length)), 200);
  const cella = (v) => (elem(v) ? rajzElem(v, ctx) : szam(v));
  return tablazat(cols.map((c) => `${c.label || ''}${c.unit ? ` (${c.unit})` : ''}`),
    Array.from({ length: n }, (_, i) => cols.map((c) => cella(tomb(c.data)[i]))), cols.map((c) => c.type === 'number'));
};
function legjobb(ert, irany) {
  if (irany !== 'higher' && irany !== 'lower') return -1;
  let b = -1;
  ert.forEach((v, i) => { if (typeof v === 'number' && (b < 0 || (irany === 'higher' ? v > ert[b] : v < ert[b]))) b = i; });
  return b;
}
R.CompareTable = (p) => {
  const it = tomb(p.items).map(String);
  const sorok = []; const kiem = new Set();
  tomb(p.rows).filter(elem).forEach((r, i) => {
    const v = tomb(r.props.values);
    const b = legjobb(v, r.props.better);
    if (b >= 0) kiem.add(`${i}/${b + 1}`);
    sorok.push([`${r.props.label || ''}${r.props.unit ? ` (${r.props.unit})` : ''}`, ...it.map((_, j) => szam(v[j]))]);
  });
  return e('div', 'ou-osszevet', tablazat(['', ...it.map((x) => (x === p.best ? `${x} ★` : x))], sorok, [false, ...it.map(() => true)], kiem),
    p.best ? e('p', 'ou-javasolt', 'Javasolt: ', e('b', null, p.best)) : null);
};

// ── diagramok (SVG) ────────────────────────────────────────────
function lepeskoz(max) {
  if (!(max > 0)) return 1;
  const nyers = max / 4; const hat = 10 ** Math.floor(Math.log10(nyers)); const m = nyers / hat;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * hat;
}
function rovidit(t, n) { t = String(t ?? ''); return t.length > n ? `${t.slice(0, n - 1)}…` : t; }
function diagramKeret(p, tartalom, jelmagyarazat) {
  return e('figure', 'ou-diagram', e('figcaption', null, e('b', null, p.title || ''), p.unit ? e('span', null, ` (${p.unit})`) : null),
    tartalom, jelmagyarazat);
}
function jelek(sorozatok) {
  return sorozatok.length > 1 ? e('div', 'ou-jel', sorozatok.map((sr, j) => e('span', null, e('i', `ou-s${j % 6}`), sr.category || ''))) : null;
}
function oszlopVonal(p, fajta) {
  const cimkek = tomb(p.labels).map(String);
  const sor = tomb(p.series).filter(elem).map((x) => x.props);
  const n = cimkek.length; const k = Math.max(sor.length, 1);
  const halmoz = p.variant === 'stacked' && fajta === 'bar';
  const ertek = (sr, i) => { const v = tomb(sr.values)[i]; return typeof v === 'number' && Number.isFinite(v) ? v : null; };
  let max = 0; let min = 0;
  for (let i = 0; i < n; i++) {
    if (halmoz) max = Math.max(max, sor.reduce((a, sr) => a + Math.max(0, ertek(sr, i) || 0), 0));
    else for (const sr of sor) { const v = ertek(sr, i); if (v != null) { max = Math.max(max, v); min = Math.min(min, v); } }
  }
  const lk = lepeskoz(Math.max(max, -min)); const fent = Math.ceil(max / lk) * lk || lk; const lent = Math.floor(min / lk) * lk;
  const W = 640; const H = 300; const bal = 52; const jobb = 12; const teto = 22; const alj = 44;
  const pw = W - bal - jobb; const ph = H - teto - alj;
  const y = (v) => teto + ph * (1 - (v - lent) / (fent - lent || 1));
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, class: 'ou-svg', role: 'img', 'aria-label': `${p.title || 'Diagram'}${p.unit ? ` (${p.unit})` : ''}` });
  for (let v = lent; v <= fent + lk / 2; v += lk) {
    svg.append(s('line', { x1: bal, x2: W - jobb, y1: y(v), y2: y(v), class: 'ou-racs' }));
    svg.append(s('text', { x: bal - 6, y: y(v) + 4, 'text-anchor': 'end', class: 'ou-tengely' }, SZAM.format(v)));
  }
  const sav = pw / Math.max(n, 1);
  const cimkeMax = Math.max(4, Math.floor(sav / 7.5));
  cimkek.forEach((c, i) => {
    const t = s('text', { x: bal + sav * (i + 0.5), y: H - alj + 18, 'text-anchor': 'middle', class: 'ou-tengely' }, rovidit(c, cimkeMax));
    t.append(s('title', {}, c));
    svg.append(t);
  });
  if (fajta === 'bar') {
    const bw = (sav * 0.72) / (halmoz ? 1 : k);
    const alap = new Array(n).fill(0);
    sor.forEach((sr, j) => {
      for (let i = 0; i < n; i++) {
        const v = ertek(sr, i); if (v == null) continue;
        const x = bal + sav * i + sav * 0.14 + (halmoz ? 0 : j * bw);
        const y0 = halmoz ? alap[i] : 0; const y1 = y0 + v;
        const r = s('rect', { x, y: y(Math.max(y0, y1)), width: Math.max(1, bw - 2), height: Math.abs(y(y0) - y(y1)), class: `ou-s${j % 6} ou-rud`, rx: 3 });
        r.append(s('title', {}, `${cimkek[i]} · ${sr.category || ''}: ${szam(v)}${p.unit ? ` ${p.unit}` : ''}`));
        svg.append(r);
        if (k === 1 && n <= 14) svg.append(s('text', { x: x + bw / 2 - 1, y: y(y1) - 5, 'text-anchor': 'middle', class: 'ou-ertek' }, szam(v)));
        if (halmoz) alap[i] = y1;
      }
    });
  } else {
    sor.forEach((sr, j) => {
      const pontok = [];
      for (let i = 0; i < n; i++) { const v = ertek(sr, i); if (v != null) pontok.push([bal + sav * (i + 0.5), y(v), v, i]); }
      svg.append(s('polyline', { points: pontok.map((q) => `${q[0]},${q[1]}`).join(' '), class: `ou-vonal ou-v${j % 6}` }));
      for (const [px, py, v, i] of pontok) {
        const c = s('circle', { cx: px, cy: py, r: 4, class: `ou-s${j % 6}` });
        c.append(s('title', {}, `${cimkek[i]} · ${sr.category || ''}: ${szam(v)}${p.unit ? ` ${p.unit}` : ''}`));
        svg.append(c);
      }
    });
  }
  return diagramKeret(p, svg, jelek(sor));
}
R.BarChart = (p) => oszlopVonal(p, 'bar');
R.LineChart = (p) => oszlopVonal(p, 'line');
R.HorizontalBarChart = (p) => {
  const cimkek = tomb(p.labels).map(String);
  const sor = tomb(p.series).filter(elem).map((x) => x.props);
  const max = Math.max(1e-9, ...sor.flatMap((sr) => tomb(sr.values).filter((v) => typeof v === 'number')));
  const sorok = cimkek.map((c, i) => e('div', 'ou-hsor', e('span', 'ou-hcimke', c),
    e('div', 'ou-hsavok', sor.map((sr, j) => {
      const v = tomb(sr.values)[i];
      const sav = e('div', 'ou-hsav', e('i', `ou-s${j % 6}`), e('span', null, szam(v)));
      sav.firstChild.style.width = `${Math.max(0, Math.min(100, ((typeof v === 'number' ? v : 0) / max) * 100))}%`;
      return sav;
    }))));
  return diagramKeret(p, e('div', 'ou-hdiagram', sorok), jelek(sor));
};
R.PieChart = (p) => {
  const cimkek = tomb(p.labels).map(String);
  const ert = tomb(p.values).map((v) => (typeof v === 'number' && v > 0 ? v : 0));
  const ossz = ert.reduce((a, b) => a + b, 0) || 1;
  const svg = s('svg', { viewBox: '-1.1 -1.1 2.2 2.2', class: 'ou-svg ou-kor', role: 'img', 'aria-label': p.title || 'Diagram' });
  let szog = -Math.PI / 2;
  const belso = p.variant === 'donut' ? 0.58 : 0;
  ert.forEach((v, i) => {
    if (!v) return;
    const d = (v / ossz) * Math.PI * 2; const a2 = szog + d; const nagy = d > Math.PI ? 1 : 0;
    const [x1, y1, x2, y2] = [Math.cos(szog), Math.sin(szog), Math.cos(a2), Math.sin(a2)];
    const ut = belso
      ? `M ${x1} ${y1} A 1 1 0 ${nagy} 1 ${x2} ${y2} L ${x2 * belso} ${y2 * belso} A ${belso} ${belso} 0 ${nagy} 0 ${x1 * belso} ${y1 * belso} Z`
      : (ert.filter(Boolean).length === 1 ? 'M 0 -1 A 1 1 0 1 1 -0.0001 -1 Z' : `M 0 0 L ${x1} ${y1} A 1 1 0 ${nagy} 1 ${x2} ${y2} Z`);
    const sz = s('path', { d: ut, class: `ou-s${i % 6} ou-szelet` });
    sz.append(s('title', {}, `${cimkek[i]}: ${szam(v)}${p.unit ? ` ${p.unit}` : ''} (${SZAM.format(Math.round((v / ossz) * 1000) / 10)}%)`));
    svg.append(sz);
    szog = a2;
  });
  const jm = e('ul', 'ou-jel ou-jel-kor', cimkek.map((c, i) => e('li', null, e('i', `ou-s${i % 6}`), `${c} — ${szam(ert[i])}${p.unit ? ` ${p.unit}` : ''} (${SZAM.format(Math.round((ert[i] / ossz) * 1000) / 10)}%)`)));
  return diagramKeret(p, e('div', 'ou-kor-doboz', svg, jm), null);
};

// ── űrlap és gomb ──────────────────────────────────────────────
function gombElem(b, ctx, urlapGyujt) {
  const st = lepesek(b.props.action, b.props.label);
  const nyit = st.find((x) => x.type === 'open_url');
  const mond = st.find((x) => x.type === 'continue_conversation');
  let felirat = String(b.props.label || 'Tovább');
  let tiltva = false;
  if (!mond && nyit) {
    if (sajatUt(nyit.url)) felirat += ' →';
    else if (kulsoUt(nyit.url)) felirat += ` ↗ ${kulsoUt(nyit.url).hostname}`;
    else tiltva = true;
  }
  const g = e('button', `gomb gomb-kicsi ou-gomb ou-${b.props.variant || 'secondary'}`, felirat);
  g.type = 'button';
  if (tiltva) { g.disabled = true; g.title = 'Ez a link nem nyitható meg a kabinból.'; return g; }
  if (mond) g.title = `Elküldi: „${String(mond.message || b.props.label || '').slice(0, 200)}” — kifelé ható lépés csak jóváhagyással`;
  g.addEventListener('click', () => gombKattint(b, ctx, urlapGyujt));
  return g;
}
R.Button = (p, ctx, n) => gombElem(n, ctx, ctx.urlap);
R.Buttons = (p, ctx) => e('div', `ou-gombok ou-${p.direction === 'column' ? 'oszlop' : 'sor'}`, tomb(p.buttons).filter(elem).map((b) => gombElem(b, ctx, ctx.urlap)));
function mezo(inp) {
  const p = inp.props || {};
  const nev = String(p.name || '').slice(0, 40);
  let x;
  if (inp.typeName === 'TextArea') { x = e('textarea', 'ou-mezo'); x.rows = Math.min(12, Math.max(2, p.rows || 3)); }
  else if (inp.typeName === 'Select') {
    x = e('select', 'ou-mezo', e('option', null, p.placeholder || '—'));
    x.firstChild.value = '';
    for (const o of tomb(p.items).filter(elem)) { const op = e('option', null, o.props.label || o.props.value || ''); op.value = String(o.props.value ?? ''); x.append(op); }
  } else {
    x = e('input', 'ou-mezo');
    x.type = ['text', 'email', 'number', 'date'].includes(p.type) ? p.type : 'text';
    const r = p.rules || {};
    if (r.required) x.required = true;
    if (Number.isFinite(r.maxLength)) x.maxLength = r.maxLength;
    if (Number.isFinite(r.min)) x.min = String(r.min);
    if (Number.isFinite(r.max)) x.max = String(r.max);
  }
  x.name = nev;
  if (p.placeholder && x.tagName !== 'SELECT') x.placeholder = String(p.placeholder);
  return x;
}
R.Form = (p, ctx) => {
  const f = e('form', 'ou-urlap');
  f.noValidate = true;
  f.addEventListener('submit', (ev) => ev.preventDefault());
  for (const fc of tomb(p.fields).filter(elem)) {
    const inp = elem(fc.props.input) ? mezo(fc.props.input) : null;
    const id = `ou-${ctx.id}-${++szamlalo}`;
    if (inp) inp.id = id;
    const cimke = e('label', 'ou-mezo-cimke', fc.props.label || '');
    cimke.htmlFor = id;
    f.append(e('div', 'ou-mezo-sor', cimke, inp, fc.props.hint ? e('small', null, fc.props.hint) : null));
  }
  const gyujt = () => {
    if (!f.reportValidity()) return false;
    const ki = {};
    for (const x of f.querySelectorAll('[name]')) if (x.name && x.value !== '') ki[x.name] = x.value.slice(0, 2000);
    return ki;
  };
  if (elem(p.buttons)) f.append(rajzElem(p.buttons, { ...ctx, urlap: gyujt }));
  return f;
};

// ── a blokk ────────────────────────────────────────────────────
function studioGomb(forras, tema, felirat) {
  const g = e('button', 'gomb gomb-kicsi ou-studio', felirat);
  g.type = 'button';
  g.title = 'Kép (PNG + SVG) és adat a Studióba — előtte minőségkapu';
  g.addEventListener('click', async () => {
    g.disabled = true; const regi = g.textContent; g.textContent = 'Studióba…';
    try {
      const j = await K.api('/api/ui/openui/studio', { method: 'POST', body: { forras, tema } });
      const link = j.edit_url && kulsoUt(j.edit_url);
      const sav = g.closest('.ou-eszkoz');
      const javitva = (j.minoseg?.javitva || []).length ? ` (javítva: ${j.minoseg.javitva.join(', ')})` : '';
      if (link && sav) {
        const a = e('a', 'ou-studio-link', `megnyitás a Studióban ↗ ${link.hostname}`);
        a.href = link.href; a.target = '_blank'; a.rel = 'noopener noreferrer';
        sav.append(a);
      }
      K.ertesit?.(`A Studióban van${javitva}.`);
    } catch (err) {
      const mi = err?.adat?.minoseg?.hibak?.join('; ');
      K.ertesit?.(mi ? `Nem ment át a minőségkapun: ${mi}` : `Nem ment a Studióba: ${err.message}`, true);
    }
    g.disabled = false; g.textContent = regi;
  });
  return g;
}

export function rajzol(forras, cel) {
  const id = blokkId(forras);
  let r;
  try { r = elemez(forras); } catch (err) { r = { gyoker: null, hibak: [{ message: String(err) }] }; }
  const doboz = e('div', 'ou');
  doboz.dataset.ouId = id;
  if (!r.gyoker) {
    const reszlet = e('details', 'ou-hiba', e('summary', null, 'A felületet nem tudtam kirajzolni — a forrása:'), e('pre', null, forras));
    doboz.append(reszlet);
  } else {
    const ctx = { id, urlap: null };
    doboz.append(rajzElem(r.gyoker, ctx));
    const rajzolhato = JSON.stringify(r.gyoker).match(/"typeName":"(BarChart|LineChart|HorizontalBarChart|PieChart|Table|CompareTable|Timeline|Stat)"/);
    if (rajzolhato && K.api) doboz.append(e('div', 'ou-eszkoz', studioGomb(forras, 'vilagos', 'Studióba'), studioGomb(forras, 'sotet', 'sötéten')));
  }
  cel.replaceWith(doboz);
  return doboz;
}

// a gombnyomás buborékja („[Felület · «…» · ou:1a2b3c4d]”) — „↑ a felülethez”: vissza a blokkhoz
function visszaLinkek(gyoker) {
  for (const j of gyoker.querySelectorAll('.jegyzet:not([data-ou-vissza])')) {
    j.dataset.ouVissza = '1';
    const m = /\bou:([0-9a-f]{8})\]/.exec(j.textContent || '');
    if (!m) continue;
    const g = e('button', 'ou-vissza', '↑ a felülethez');
    g.type = 'button';
    g.addEventListener('click', () => {
      const cel = document.querySelector(`.ou[data-ou-id="${m[1]}"]`);
      if (cel) { cel.scrollIntoView({ behavior: 'smooth', block: 'center' }); cel.classList.add('ou-villan'); setTimeout(() => cel.classList.remove('ou-villan'), 1600); }
      else K.ertesit?.('A felület régebbi üzenetben van — a „Régebbi üzenetek” gombbal töltsd be.');
    });
    j.after(g);
  }
}

export function rajzolMind(gyoker = document) {
  for (const h of gyoker.querySelectorAll('.ou-hely[data-ou]')) {
    const f = FORRASOK.get(h.dataset.ou);
    FORRASOK.delete(h.dataset.ou);
    h.removeAttribute('data-ou');
    // a kirajzolt felület magasabb a helyőrzőnél: ami az átirat alján volt, az alján is marad
    const gorgeto = h.closest?.('.atirat');
    const lent = gorgeto && gorgeto.scrollHeight - gorgeto.scrollTop - gorgeto.clientHeight < 140;
    if (f != null) rajzol(f, h);
    if (lent) gorgeto.scrollTop = gorgeto.scrollHeight;
  }
  visszaLinkek(gyoker);
}

if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined') {
  new MutationObserver(() => rajzolMind()).observe(document.documentElement, { childList: true, subtree: true });
}
