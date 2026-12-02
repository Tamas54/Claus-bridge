// OpenUI a kabinban — build nélküli node-próba (a tests/test_openui.py futtatja; node 18+).
//
//   node tests/js/openui_proba.mjs <munkamappa> < bemenet.json
//
// A bemenet: {"programok": {"nev": "<openui forrás>", …}, "xss": "<forrás>"}. A munkamappába a bundle és az openui.js
// másolata kerül (`"type": "module"` package.json-nal: a .js ESM-ként töltődjön). Kimenet (JSON):
//   fak:   programonként a bundle kiértékelt fája (a Python-port ezzel vethető össze),
//   dom:   az XSS-próba DOM-ja egy kis, rögzítő DOM-utánzaton: milyen elemek jöttek létre, volt-e innerHTML-írás.
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ITT = path.dirname(fileURLToPath(import.meta.url));
const APP = path.resolve(ITT, '../../static/app');
const MUNKA = process.argv[2];
mkdirSync(path.join(MUNKA, 'openui'), { recursive: true });
writeFileSync(path.join(MUNKA, 'package.json'), '{"type":"module"}');
copyFileSync(path.join(APP, 'openui/openui-lang.min.js'), path.join(MUNKA, 'openui/openui-lang.min.js'));
copyFileSync(path.join(APP, 'openui.js'), path.join(MUNKA, 'openui.js'));

// ── a DOM-utánzat: rögzít minden létrehozott elemet és minden HTML-írást ──
const NAPLO = { elemek: [], htmlIras: [], attr: [] };
class Csomopont {
  constructor(tag, ns) { this.tagName = String(tag).toUpperCase(); this.ns = ns || null; this.children = []; this.attrs = {}; this.dataset = {}; this.style = {}; this.className = ''; this.parentNode = null; this._text = ''; this.listeners = {}; }
  append(...x) { for (const c of x) { const n = typeof c === 'string' ? new Szoveg(c) : c; if (n instanceof Toredek) { for (const k of n.children) { k.parentNode = this; this.children.push(k); } } else { n.parentNode = this; this.children.push(n); } } }
  appendChild(c) { this.append(c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); NAPLO.attr.push([this.tagName, k, String(v)]); }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] ||= []).push(f); }
  get firstChild() { return this.children[0] || null; }
  set textContent(v) { this.children = [new Szoveg(String(v))]; }
  get textContent() { return this.children.map((c) => c.textContent).join(''); }
  set innerHTML(v) { NAPLO.htmlIras.push(String(v)); }
  replaceWith(x) { const p = this.parentNode; if (p) p.children[p.children.indexOf(this)] = x; x.parentNode = p; }
  after() {}
  querySelectorAll() { return []; }
  closest() { return null; }
  reportValidity() { return true; }
}
class Szoveg extends Csomopont {
  constructor(t) { super('#text'); this.nodeType = 3; this.adat = String(t); }
  get textContent() { return this.adat; }
  set textContent(v) { this.adat = String(v); }
}
class Toredek extends Csomopont { constructor() { super('#fragment'); } }
globalThis.Node = Csomopont;
globalThis.document = {
  createElement: (t) => { const n = new Csomopont(t); NAPLO.elemek.push(n.tagName); return n; },
  createElementNS: (ns, t) => { const n = new Csomopont(t, ns); NAPLO.elemek.push(n.tagName); return n; },
  createTextNode: (t) => new Szoveg(t),
  createDocumentFragment: () => new Toredek(),
  documentElement: new Csomopont('html'),
  querySelector: () => null,
  querySelectorAll: () => [],
};

const bemenet = JSON.parse(readFileSync(0, 'utf8'));
const OU = await import(pathToFileURL(path.join(MUNKA, 'openui/openui-lang.min.js')).href);
const R = await import(pathToFileURL(path.join(MUNKA, 'openui.js')).href);
const tisztit = (v) => JSON.parse(JSON.stringify(v, (k, x) => (['partial', 'hasDynamicProps', 'componentId', 'statementId'].includes(k) ? undefined : x)));
const fak = {};
for (const [nev, forras] of Object.entries(bemenet.programok || {})) {
  const r = R.elemez(forras);
  fak[nev] = { gyoker: r.gyoker ? tisztit(r.gyoker) : null, hibak: r.hibak.map((h) => h.code) };
}
let dom = null;
if (bemenet.xss) {
  const hely = new Csomopont('div');
  const szulo = new Csomopont('div');
  szulo.append(hely);
  const doboz = R.rajzol(bemenet.xss, hely);
  const szovegek = [];
  const jar = (n) => { if (n instanceof Szoveg) szovegek.push(n.textContent); else for (const c of n.children || []) jar(c); };
  jar(doboz);
  dom = { elemek: [...new Set(NAPLO.elemek)], htmlIras: NAPLO.htmlIras, szovegek, attr: NAPLO.attr,
    gombok: NAPLO.elemek.filter((t) => t === 'BUTTON').length };
}
process.stdout.write(JSON.stringify({ fak, dom, sema_komponensek: Object.keys(OU.SEMA.properties || {}), blokkId: R.blokkId('root = Card([])') }));
