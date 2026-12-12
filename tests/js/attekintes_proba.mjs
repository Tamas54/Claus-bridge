// Az Áttekintés nézet végigkattintása — build nélküli node-próba (a tests/test_app_dead_ends.py futtatja; node 18+).
//
//   node tests/js/attekintes_proba.mjs <munkamappa> < bemenet.json
//
// A bemenet: {"adat": <az /api/ui/attekintes válasza>, "ures": <ugyanez üres listákkal>, "lapok": [...], "most": ms}.
// A munkamappába az attekintes.js másolata kerül (`"type": "module"`). Egy kis DOM-utánzaton rajzol, és MINDEN gombot
// megnyom (mindegyiket friss rajzon). Kimenet (JSON): gombonként mi történt — API-hívás (út, törzs, utána frissítés),
// nézetváltás (a cél), görgetés, helyben nyíló megerősítés / válasz (és a „Mégse” visszahozta-e a gombsort), vagy SEMMI
// (zsákutca). A Python-oldal ezt veti össze a kabin valódi útjaival és nézeteivel.
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ITT = path.dirname(fileURLToPath(import.meta.url));
const APP = path.resolve(ITT, '../../static/app');
const MUNKA = process.argv[2];
mkdirSync(MUNKA, { recursive: true });
writeFileSync(path.join(MUNKA, 'package.json'), '{"type":"module"}');
copyFileSync(path.join(APP, 'attekintes.js'), path.join(MUNKA, 'attekintes.js'));

// ── a DOM-utánzat ──
let GYOKER = null;
const GORGETES = [];
class Csomopont {
  constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.parentNode = null; this.listeners = {}; this._value = ''; this.className = ''; }
  append(...x) { for (const c of x) { const n = typeof c === 'string' ? new Szoveg(c) : c; n.parentNode = this; this.children.push(n); } }
  appendChild(c) { this.append(c); return c; }
  replaceChildren(...x) { this.children = []; this.append(...x); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] ||= []).push(f); }
  get hidden() { return 'hidden' in this.attrs; }
  set hidden(v) { if (v) this.attrs.hidden = ''; else delete this.attrs.hidden; }
  get disabled() { return 'disabled' in this.attrs; }
  set disabled(v) { if (v) this.attrs.disabled = ''; else delete this.attrs.disabled; }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
  get id() { return this.attrs.id || ''; }
  set textContent(v) { this.children = [new Szoveg(String(v))]; }
  get textContent() { return this.children.map((c) => c.textContent).join(''); }
  set innerHTML(v) { this._html = String(v); }
  focus() {}
  scrollIntoView() { GORGETES.push(this.id); }
  *bejar() { yield this; for (const c of this.children) if (c instanceof Csomopont && !(c instanceof Szoveg)) yield* c.bejar(); }
  querySelectorAll(sel) {
    const tagek = sel.split(',').map((s) => s.trim().toUpperCase());
    return [...this.bejar()].filter((n) => n !== this && tagek.includes(n.tagName));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  kattint() { for (const f of this.listeners.click || []) f({ currentTarget: this, target: this, preventDefault() {}, stopPropagation() {} }); }
  bevisz(sz) { this.value = sz; for (const f of this.listeners.input || []) f({ target: this }); }
}
class Szoveg extends Csomopont {
  constructor(t) { super('#text'); this.adat = String(t); }
  get textContent() { return this.adat; }
  set textContent(v) { this.adat = String(v); }
}
globalThis.Node = Csomopont;
globalThis.document = {
  createElement: (t) => new Csomopont(t),
  createTextNode: (t) => new Szoveg(t),
  getElementById: (id) => (GYOKER ? [...GYOKER.bejar()].find((n) => n.id === id) || null : null),
  get activeElement() { return null; },
};

// a kabin `el` segédje (static/app/app.js) — ugyanaz a viselkedés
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

const bemenet = JSON.parse(readFileSync(0, 'utf8'));
const M = await import(pathToFileURL(path.join(MUNKA, 'attekintes.js')).href);
const varj = () => new Promise((r) => setTimeout(r, 0));

function kornyezet(hibaval = false) {
  const nyom = { api: [], megnyit: [], frissit: 0, ertesit: [] };
  const h = {
    el, lapok: bemenet.lapok, most: () => bemenet.most,
    api: async (ut, o) => {
      nyom.api.push({ ut, method: o?.method || 'GET', body: o?.body });
      if (hibaval) { const e = new Error('HTTP 409'); e.status = 409; e.adat = { hiba: 'már döntöttél' }; throw e; }
      return { ok: true, uzenet: 'Rendben.' };
    },
    ertesit: (s) => nyom.ertesit.push(s),
    megnyit: (n) => nyom.megnyit.push(n),
    frissit: async () => { nyom.frissit += 1; },
  };
  return { h, nyom };
}

function rajzol(adat, h) {
  GYOKER = document.createElement('div');
  M.attekintesRajzol(GYOKER, adat, h);
  return GYOKER;
}
const gombok = (gy) => gy.querySelectorAll('button');
const cimke = (b) => b.textContent.trim();
const kartyaja = (b) => { let n = b; while (n && !(n.tagName === 'ARTICLE')) n = n.parentNode; return n; };

async function egyGomb(adat, idx) {
  const { h, nyom } = kornyezet();
  const gy = rajzol(adat, h);
  const b = gombok(gy)[idx];
  const k = kartyaja(b);
  const out = { idx, cimke: cimke(b), fajta: b.getAttribute('data-fajta'), azon: k?.getAttribute('data-azon') || null,
    kezelo: (b.listeners.click || []).length, tiltva: b.disabled };
  GORGETES.length = 0;
  b.kattint();
  await varj(); await varj();
  if (nyom.api.length) { Object.assign(out, { eredmeny: 'api', api: nyom.api[0], frissit: nyom.frissit, ertesit: nyom.ertesit.length }); return out; }
  if (nyom.megnyit.length) { Object.assign(out, { eredmeny: 'megnyit', nezet: nyom.megnyit[0] }); return out; }
  if (nyom.frissit) { Object.assign(out, { eredmeny: 'frissit' }); return out; }
  if (GORGETES.length) { Object.assign(out, { eredmeny: 'gorget', cel: GORGETES[0] }); return out; }
  // helyben nyílt: megerősítés vagy válasz — a „Mégse” visszahozza a gombsort, az „Igen” / „Küldés” a meglévő útra megy
  const sor = k ? k.querySelectorAll('button') : [];
  const megse = sor.find((x) => x.getAttribute('data-fajta') === 'megse');
  if (!megse) { out.eredmeny = 'SEMMI'; return out; }
  out.eredmeny = 'helyben';
  out.ta = !!k.querySelector('textarea');
  out.kerdes = k.querySelectorAll('p').map((p) => p.textContent).join(' | ');
  megse.kattint();
  out.megse_vissza = k.querySelectorAll('button').map(cimke).includes(out.cimke);
  // újra nyit, és most jóváhagy
  const b2 = k.querySelectorAll('button').find((x) => cimke(x) === out.cimke);
  b2.kattint();
  const ta = k.querySelector('textarea');
  const igen = k.querySelectorAll('button').find((x) => /-igen$|valasz-kuld/.test(x.getAttribute('data-fajta') || ''));
  out.igen_cimke = igen ? cimke(igen) : null;
  if (ta) { out.kuld_tiltva_elotte = igen.disabled; ta.bevisz('igen, folytasd'); out.kuld_tiltva_utana = igen.disabled; }
  igen?.kattint();
  await varj(); await varj();
  out.api = nyom.api[0] || null;
  out.frissit = nyom.frissit;
  return out;
}

const eredmenyek = [];
{
  const { h } = kornyezet();
  const n = gombok(rajzol(bemenet.adat, h)).length;
  for (let i = 0; i < n; i += 1) eredmenyek.push(await egyGomb(bemenet.adat, i));
}
const uresek = [];
{
  const { h } = kornyezet();
  const n = gombok(rajzol(bemenet.ures, h)).length;
  for (let i = 0; i < n; i += 1) uresek.push(await egyGomb(bemenet.ures, i));
}
// hibára: a kártya kimondja, és a gombok újra nyomhatók
let hiba = null;
{
  const { h } = kornyezet(true);
  const gy = rajzol(bemenet.adat, h);
  const b = gombok(gy).find((x) => x.getAttribute('data-fajta') === 'jovahagy' && !/kiposztolom/.test(cimke(x)));
  const k = kartyaja(b);
  b.kattint();
  await varj(); await varj();
  const sav = k.querySelectorAll('div').find((d) => d.className === 'kartya-hiba');
  hiba = { lathato: !sav.hidden, szoveg: sav.textContent, ujra_nyomhato: k.querySelectorAll('button').every((x) => !x.disabled) };
}
// betöltés: csontváz, három szakasz, nyomható gomb nincs
let csontvaz = null;
{
  const { h } = kornyezet();
  const gy = rajzol(null, h);
  csontvaz = { szakasz: gy.querySelectorAll('section').length, nyomhato: gombok(gy).filter((x) => !x.disabled).length,
    kartya: [...gy.bejar()].filter((n) => /at-csontvaz/.test(n.className)).length };
}
// a számok (a fejléc és a bal sáv jelvénye ebből)
const szamok = M.attekintesSzamok(bemenet.adat);
const idok = bemenet.idok.map((t) => M.idoSzoveg(t, bemenet.most));
process.stdout.write(JSON.stringify({ eredmenyek, uresek, hiba, csontvaz, szamok, idok }));
