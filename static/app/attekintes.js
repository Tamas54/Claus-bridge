// ÁTTEKINTÉS (2026-12-12) — egy helyen: mi vár rád, mi fut most, mi van ütemezve; működő gombokkal.
// A Kommandant a ChatGPT „dots” Activity / Scheduled nézetével vetette össze a kabint: ezt kérte, csak jobban.
// A háttér: kabin_attekintes.py (`/api/ui/attekintes`); a „Rád vár” a fuggo_tetelek.py-é — a kártyán a szám („R12”)
// ugyanaz, amire később szóban is hivatkozhatsz. Minden gomb MEGLÉVŐ útra megy (a tétel `muveletek` leírója mondja meg,
// melyikre); ami romboló (leállítás, törlés, kikapcsolás) vagy nyilvános (X-poszt), azt helyben megerősítteti, „Mégse”-vel.
// Ahol leállító út nincs, ott gomb sincs: a kártya kimondja („Innen nem állítható le.”).
//
// Elrendezés: telefonon egy oszlop, ragadós szakaszfejjel; szélesebb középen (container query) a „Rád vár” tálca felül,
// alatta a „Most fut” és az „Ütemezve” egymás mellett; nagyon szélesen három oszlop.

const SZAKASZOK = [
  { kulcs: 'rad_var', cim: 'Rád vár', ures: 'Semmi nem vár a döntésedre.',
    tovabb: { cimke: 'Mit tettem: a napló', nezet: { tipus: 'mittettem' } } },
  { kulcs: 'fut', cim: 'Most fut', ures: 'Most semmi nem fut.',
    tovabb: { cimke: 'Adj feladatot Clausnak', nezet: { tipus: 'ugynok', id: 'feldwebel' } } },
  { kulcs: 'utemezve', cim: 'Ütemezve', ures: 'Nincs ütemezett munka.',
    tovabb: { cimke: 'Új feladat-ügynök ütemezéssel', nezet: { tipus: 'uj_ugynok' } } },
];

// a tétel fajtája → jel (az érme közepén); a faber és a feladat-ügynök az ügynök-érme színével
const IKON = {
  hivas: '☎', level: '✉', kapu: '🛡', signal: '📨', tweet: '𝕏', hog: '🐗', naptar: '📅', emlekezteto: '⏰',
  javaslat: '✎', faber: 'F', feladat: '📋', ugy: '🧭', vita: '▲', recept: '↻', ugynok: '◆', nachtschicht: '☾',
  kozos: '⁂',
};
// (szín csak tokenből: a --erme-* az app.css skin-blokkjában, ugyanaz, mint az app.js ügynök-érméi)
const IKON_SZIN = { faber: 'var(--erme-faber)', ugynok: 'var(--erme-feladat)' };
// a megerősítés „igen” gombja: igével, nem főnévvel („Igen, leállítom”, nem „Igen, leállítás”)
const IGEN = { leallit: 'Igen, leállítom', torol: 'Igen, törlöm', kikapcsol: 'Igen, kikapcsolom', elvet: 'Igen, elutasítom',
  jovahagy: 'Igen, mehet' };
const igenCimke = (m) => (/m$/.test(m.cimke) && !/—/.test(m.cimke) ? `Igen, ${m.cimke.charAt(0).toLowerCase()}${m.cimke.slice(1)}`
  : /kiposztolom$/.test(m.cimke) ? 'Igen, kiposztolom' : IGEN[m.fajta] || 'Igen');

// a helyben nyitott megerősítés / válasz-mező: az automatikus frissítés ne tüntesse el (azon → {fajta, idx, szoveg})
const NYITOTT = new Map();

function percSzoveg(p) {
  if (p < 60) return `${p} perc`;
  const o = Math.round(p / 60);
  return o < 24 ? `${o} óra` : `${Math.round(o / 24)} nap`;
}

// a kabin budapesti időt mutat — a böngésző (és a tesztgép) időzónájától függetlenül
const ZONA = 'Europe/Budapest';
const NAP_FMT = new Intl.DateTimeFormat('en-CA', { timeZone: ZONA, year: 'numeric', month: '2-digit', day: '2-digit' });
const budapestNap = (ms) => { const [y, m, d] = NAP_FMT.format(new Date(ms)).split('-').map(Number); return Date.UTC(y, m - 1, d); };

// „8 perc múlva”, „2 órája”, „ma 15:00”, „holnap 7:00”, „dec. 14. 9:30” (budapesti idő)
export function idoSzoveg(iso, mostMs) {
  if (!iso) return '';
  const t = Date.parse(String(iso).replace(/(\.\d{3})\d+/, '$1'));
  if (Number.isNaN(t)) return '';
  const kul = Math.round((t - mostMs) / 60000);
  if (Math.abs(kul) < 1) return 'most';
  if (kul > 0 && kul < 90) return `${percSzoveg(kul)} múlva`;
  if (kul < 0 && kul > -24 * 60) return `${percSzoveg(-kul)}a`.replace(/perca$/, 'perce').replace(/óraa$/, 'órája');
  const d = new Date(t);
  const ora = d.toLocaleTimeString('hu-HU', { timeZone: ZONA, hour: 'numeric', minute: '2-digit' });
  const napKul = Math.round((budapestNap(t) - budapestNap(mostMs)) / 86400000);
  if (napKul === 0) return `ma ${ora}`;
  if (napKul === 1) return `holnap ${ora}`;
  if (napKul === -1) return `tegnap ${ora}`;
  return `${d.toLocaleDateString('hu-HU', { timeZone: ZONA, month: 'short', day: 'numeric' })} ${ora}`;
}

export function attekintesSzamok(adat) {
  const s = adat?.szamok || {};
  return { rad_var: s.rad_var || 0, fut: s.fut || 0, utemezve: s.utemezve || 0 };
}

export function attekintesRajzol(cel, adat, h) {
  const { el } = h;
  const lap = el('div', { class: 'at-lap' });
  if (!adat) {
    lap.append(sav(null, h), el('div', { class: 'at-racs' }, ...SZAKASZOK.map((sz) => csontvaz(sz, h))));
    cel.replaceChildren(lap);
    return;
  }
  const mostMs = h.most();
  lap.append(sav(adat, h));
  if ((adat.nem_elerheto || []).length) {
    lap.append(el('div', { class: 'at-forras-hiba', role: 'status' },
      el('span', {}, `Ez most nem látszik: ${adat.nem_elerheto.join(', ')}. A többi lista friss.`),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => h.frissit() }, 'Újra')));
  }
  lap.append(el('div', { class: 'at-racs' }, ...SZAKASZOK.map((sz) => szakasz(sz, adat, mostMs, h))));
  cel.replaceChildren(lap);
}

// a lap teteje: a három szám ugróponttal (a szakaszhoz görget), és a frissítés
function sav(adat, h) {
  const { el } = h;
  const sz = attekintesSzamok(adat);
  const ugro = (kulcs, cim) => el('button', {
    class: `at-ugro ${kulcs}${sz[kulcs] ? ' van' : ''}`, type: 'button', disabled: !adat,
    'aria-label': `${cim}: ${sz[kulcs]}`,
    onclick: () => document.getElementById(`at-${kulcs}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
  }, el('span', { class: 'at-ugro-jel', 'aria-hidden': 'true' }), el('span', {}, cim), el('b', {}, adat ? String(sz[kulcs]) : '–'));
  return el('div', { class: 'at-sav' },
    el('div', { class: 'at-ugrok' }, ...SZAKASZOK.map((s) => ugro(s.kulcs, s.cim))),
    el('div', { class: 'at-frissit' },
      el('span', { class: 'halk' }, adat ? '20 másodpercenként frissül' : 'Betöltés…'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', disabled: !adat, onclick: () => h.frissit() }, 'Frissítem')));
}

function csontvaz(sz, h) {
  const { el } = h;
  const kartya = () => el('div', { class: 'at-kartya at-csontvaz', 'aria-hidden': 'true' },
    el('div', { class: 'at-fej' }, el('span', { class: 'at-ikon' }),
      el('div', { class: 'at-cim-blokk' }, el('span', { class: 'cs-sor hosszu' }), el('span', { class: 'cs-sor rovid' }))));
  return el('section', { class: `at-szakasz ${sz.kulcs}`, 'aria-busy': 'true' },
    el('h2', { class: 'at-szakasz-fej' }, el('span', {}, sz.cim)), kartya(), kartya());
}

function szakasz(sz, adat, mostMs, h) {
  const { el } = h;
  const lista = adat[sz.kulcs] || [];
  const tobbi = sz.kulcs === 'rad_var' ? (h.lapok || []).filter((l) => l.db > 0) : [];
  const tartalom = lista.length ? lista.map((t) => kartya(t, sz.kulcs, mostMs, h))
    : [el('div', { class: 'at-ures' }, el('p', {}, sz.ures),
      el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => h.megnyit(sz.tovabb.nezet) }, sz.tovabb.cimke))];
  return el('section', { class: `at-szakasz ${sz.kulcs}${lista.length ? ' van' : ''}`, id: `at-${sz.kulcs}`, 'aria-label': sz.cim },
    el('h2', { class: 'at-szakasz-fej' }, el('span', {}, sz.cim),
      el('span', { class: `at-db ${sz.kulcs}`, 'aria-label': `${lista.length} tétel` }, String(lista.length))),
    ...tartalom,
    tobbi.length ? el('div', { class: 'at-tobbi' }, el('span', { class: 'halk' }, 'Más lapokon is vár rád:'),
      ...tobbi.map((l) => el('button', { class: 'gomb gomb-kicsi at-lap-link', type: 'button', onclick: () => h.megnyit(l.nezet) },
        l.nev, el('b', {}, String(l.db))))) : null);
}

function allapotJel(t, h) {
  const { el } = h;
  if (t.allapot_fajta === 'utemezett') return el('span', { class: 'at-allapot utemezett' }, el('span', { class: 'ora', 'aria-hidden': 'true' }, '◷'), t.allapot);
  return el('span', { class: `at-allapot ${t.allapot_fajta || 'semleges'}` }, t.allapot);
}

function kartya(t, lista, mostMs, h) {
  const { el } = h;
  const ikon = el('span', { class: IKON_SZIN[t.fajta] ? 'avatar at-ikon erme' : 'at-ikon', 'aria-hidden': 'true',
    style: IKON_SZIN[t.fajta] ? `background:${IKON_SZIN[t.fajta]}` : null },
  t.fajta === 'ugynok' ? (t.cim || '?').slice(0, 1).toUpperCase() : (IKON[t.fajta] || '•'));
  const ido = idoSzoveg(t.mikor, mostMs);
  const meta = el('div', { class: 'at-meta' },
    t.gazda ? el('span', { class: 'chip at-gazda', title: 'aki viszi' }, t.gazda) : null,
    ido ? el('span', { class: 'at-ido', title: `${t.mikor_cimke ? `${t.mikor_cimke}: ` : ''}${t.mikor}` },
      t.mikor_cimke && !/múlva|ája|perce|most/.test(ido) ? `${t.mikor_cimke} ${ido}` : ido) : null,
    lista === 'rad_var' ? allapotJel(t, h) : null);
  const jobb = lista === 'rad_var'
    ? (t.jel ? el('span', { class: 'at-szam', title: `A tétel száma: ${t.jel} — erre hivatkozhatsz` }, t.jel) : null)
    : allapotJel(t, h);
  const hiba = el('div', { class: 'kartya-hiba', hidden: true, role: 'alert' });
  const gombok = el('div', { class: 'at-gombok' });
  const k = el('article', { class: `at-kartya ${lista}`, 'data-azon': t.azon },
    el('div', { class: 'at-fej' }, ikon,
      el('div', { class: 'at-cim-blokk' }, el('b', { class: 'at-cim', title: t.cim }, t.cim), meta), jobb),
    t.reszlet ? el('p', { class: 'at-reszlet' }, t.reszlet) : null,
    t.hiba ? el('p', { class: 'at-reszlet hiba' }, `Előző próba: ${t.hiba}`) : null,
    t.kivonat ? el('details', { class: 'at-kivonat' }, el('summary', {}, 'A pontos művelet'),
      t.ok ? el('p', { class: 'halk' }, `Miért kérdez: ${t.ok}`) : null, el('code', {}, t.kivonat)) : null,
    gombok,
    t.leallitas_nincs ? el('p', { class: 'at-nincs' }, 'Innen nem állítható le.') : null,
    hiba);
  gombSor(t, gombok, hiba, h);
  return k;
}

// a gombok: elsődleges (arany), a többi csendes; a romboló / megerősítést kérő helyben kérdez
function gombSor(t, gombok, hiba, h) {
  const { el } = h;
  const nyitott = NYITOTT.get(t.azon);
  const alap = () => { NYITOTT.delete(t.azon); gombSor(t, gombok, hiba, h); };
  if (nyitott && t.muveletek[nyitott.idx]?.fajta === nyitott.fajta) {
    const m = t.muveletek[nyitott.idx];
    if (m.fajta === 'valasz') { valaszUrlap(t, m, nyitott, gombok, hiba, h, alap); return; }
    megerositSor(t, m, gombok, hiba, h, alap);
    return;
  }
  NYITOTT.delete(t.azon);
  gombok.className = 'at-gombok';
  gombok.replaceChildren(...t.muveletek.map((m, idx) => el('button', {
    class: `gomb gomb-kicsi at-gomb${m.fo ? ' gomb-fo' : ''}${m.vesz ? ' gomb-vesz' : ''}${m.fajta === 'megnyit' ? ' at-nyit' : ''}`,
    type: 'button', 'data-fajta': m.fajta,
    onclick: () => {
      if (m.fajta === 'megnyit') { h.megnyit(m.nezet); return; }
      if (m.fajta === 'valasz' || m.megerosit) { NYITOTT.set(t.azon, { fajta: m.fajta, idx, szoveg: '' }); gombSor(t, gombok, hiba, h); return; }
      vegrehajt(m, null, gombok, hiba, h);
    },
  }, m.cimke)));
}

function megerositSor(t, m, gombok, hiba, h, vissza) {
  const { el } = h;
  gombok.className = `at-gombok at-megerosit${m.vesz ? ' vesz' : ''}`;
  gombok.replaceChildren(
    el('p', { class: 'at-kerdes' }, m.megerosit),
    el('div', { class: 'at-gomb-par' },
      el('button', { class: `gomb gomb-kicsi at-gomb${m.vesz ? ' at-igen-vesz' : ' gomb-fo'}`, type: 'button', 'data-fajta': `${m.fajta}-igen`,
        onclick: () => vegrehajt(m, null, gombok, hiba, h, () => NYITOTT.delete(t.azon)) }, igenCimke(m)),
      el('button', { class: 'gomb gomb-kicsi at-gomb', type: 'button', 'data-fajta': 'megse', onclick: vissza }, 'Mégse')));
  gombok.querySelector('button')?.focus({ preventScroll: true });
}

function valaszUrlap(t, m, nyitott, gombok, hiba, h, vissza) {
  const { el } = h;
  const ta = el('textarea', { class: 'at-valasz', rows: '2', placeholder: 'Válasz… („igen”, „nem”, vagy amit tegyen)',
    'aria-label': `Válasz: ${t.cim}` });
  ta.value = nyitott.szoveg || '';
  const kuld = el('button', { class: 'gomb gomb-fo gomb-kicsi at-gomb', type: 'button', 'data-fajta': 'valasz-kuld', disabled: !ta.value.trim(),
    onclick: () => vegrehajt(m, ta.value, gombok, hiba, h, () => NYITOTT.delete(t.azon)) }, 'Elküldöm');
  ta.addEventListener('input', () => { nyitott.szoveg = ta.value; kuld.disabled = !ta.value.trim(); });
  gombok.className = 'at-gombok at-valasz-sor';
  gombok.replaceChildren(ta, el('div', { class: 'at-gomb-par' }, kuld,
    el('button', { class: 'gomb gomb-kicsi at-gomb', type: 'button', 'data-fajta': 'megse', onclick: vissza }, 'Mégse')));
}

async function vegrehajt(m, szoveg, gombok, hiba, h, kesz = null) {
  gombok.querySelectorAll('button, textarea').forEach((b) => { b.disabled = true; });
  hiba.hidden = true;
  try {
    const body = szoveg == null ? m.body : { ...m.body, szoveg };
    const j = await h.api(m.ut, { method: 'POST', body });
    kesz?.();
    h.ertesit(j?.uzenet || j?.szoveg || m.siker || 'Kész.');
    await h.frissit();
  } catch (e) {
    if (e?.status === 401) return;
    hiba.hidden = false;
    hiba.textContent = e?.adat?.hiba || e?.adat?.uzenet || e?.adat?.error || e?.message || String(e);
    gombok.querySelectorAll('button, textarea').forEach((b) => { b.disabled = false; });
  }
}
