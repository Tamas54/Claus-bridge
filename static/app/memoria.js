// MEMÓRIA (2026-12-02, Hermes-átvétel 1. hullám) — a tartós memória a kabinban: LÁTHATÓ, SZERKESZTHETŐ, NULLÁZHATÓ,
// MENTHETŐ (a Kommandant videójából, a Hermes tippjei). Két tárfajta: „Rólad” (USER — ki vagy, mit vársz) és az ügynökök
// „Jegyzetei” (MEMORY). Mindkettő minden beszélgetés elején a promptba kerül, csak Claude kapja. A háttér:
// `memoria_kabin.py` (`/api/ui/memoria*`) → `memoria_mag.kabin_*`. Amit itt írsz vagy átírsz, azt ügynök nem írja át.

const ELVALASZTO = '\n§\n';
const GAZDA_NEV = { kommandant: 'Kommandant', feldwebel: 'Feldwebel', leutnant: 'Leutnant', faber: 'Faber', coordinator: 'Koordinátor' };

// a nézet saját stílusa (egyszer, a lapba) — az app.css-hez nem kell nyúlni
const STILUS = `.mem-tar{margin:14px 0;padding:12px 14px;background:var(--card);border:1px solid var(--hair);border-radius:var(--radius-sm)}
.mem-tar h3{margin:0 0 4px;font-size:1rem}.mem-tar textarea{width:100%;box-sizing:border-box;font:inherit;line-height:1.45}
.mem-sav{height:6px;margin:6px 0 10px;background:var(--hover);border-radius:3px;overflow:hidden}
.mem-sav span{display:block;height:100%;background:var(--accent-text)}.mem-naplo{margin-top:8px}
.mem-lap .hiba-szoveg{color:var(--problem-ink)}.mem-fuggo ul{margin:6px 0 8px;padding-left:18px}`;

function stilus() {
  if (document.getElementById('mem-stilus')) return;
  const s = document.createElement('style');
  s.id = 'mem-stilus'; s.textContent = STILUS;
  document.head.append(s);
}

export function memoriaRajzol(cel, h) {
  const { el, api, ertesit, relativ, hibaKezel, ujra } = h;
  stilus();
  const lap = el('div', { class: 'mt-lap mem-lap' }, el('div', { class: 'betolt-jel', 'aria-label': 'Betöltés' }));
  cel.replaceChildren(lap);
  api('/api/ui/memoria').then((d) => rajzol(d)).catch((e) => { lap.replaceChildren(el('div', { class: 'ures' }, String(e.message || e))); });

  function rajzol(d) {
    lap.replaceChildren(el('div', { class: 'mt-bevezeto' }, el('b', {}, 'Tartós memória. '), d.magyarazat,
      el('div', { class: 'halk' }, `Tár: ${d.tar}${d.bekapcsolva ? '' : ' · KI VAN KAPCSOLVA (MEMORIA_MAG=ki): a promptba nem kerül'}`
        + (d.jovahagyas !== 'ki' ? ` · írás-jóváhagyás: ${d.jovahagyas}` : ''))));
    if ((d.fuggo || []).length) lap.append(fuggoRajzol(d.fuggo));
    for (const t of d.tarak || []) lap.append(tarRajzol(t));
  }

  function fuggoRajzol(fuggo) {
    const doboz = el('section', { class: 'mem-tar mem-fuggo' }, el('h3', {}, `Jóváhagyásra vár (${fuggo.length})`));
    for (const f of fuggo) {
      const [hatokor, gazda] = f.hely || [];
      doboz.append(el('div', { class: 'ej-figyel' },
        el('b', {}, `${hatokor === 'user' ? 'Rólad' : `${GAZDA_NEV[gazda] || gazda} jegyzetei`} · ${f.eredet || ''}`),
        el('ul', {}, (f.leiras || []).map((s) => el('li', {}, s))),
        el('div', { class: 'gomb-sor' },
          el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: (ev) => dont(ev, f.id, false) }, 'Elvetem'),
          el('button', { class: 'gomb gomb-fo', type: 'button', onclick: (ev) => dont(ev, f.id, true) }, 'Jóváhagyom'))));
    }
    return doboz;
  }

  async function dont(ev, id, igen) {
    ev.target.disabled = true;
    try { const r = await api('/api/ui/memoria/fuggo', { method: 'POST', body: { id, igen } }); ertesit(r.uzenet || 'Kész.'); ujra(); }
    catch (e) { ev.target.disabled = false; hibaKezel(e); }
  }

  function tarRajzol(t) {
    const cim = t.hatokor === 'user' ? 'Rólad (USER)' : `${GAZDA_NEV[t.gazda] || t.gazda} jegyzetei (MEMORY)`;
    const doboz = el('section', { class: 'mem-tar' }, el('h3', {}, cim));
    if (t.hiba) { doboz.append(el('div', { class: 'ures' }, t.hiba)); return doboz; }
    const zarolt = (t.bejegyzesek || []).filter((b) => b.zarolt).length;
    doboz.append(el('div', { class: 'halk' },
      `${t.bejegyzesek.length} bejegyzés · ${t.karakter} / ${t.limit} karakter (${t.szazalek}%)` + (zarolt ? ` · ${zarolt} a te bejegyzésed (zárolt)` : '')),
    el('div', { class: 'mem-sav', role: 'meter', 'aria-valuemin': '0', 'aria-valuemax': String(t.limit), 'aria-valuenow': String(t.karakter) },
      el('span', { style: `width:${t.szazalek}%` })));
    const mezo = el('textarea', { rows: String(Math.min(18, Math.max(5, t.bejegyzesek.length * 2 + 2))), spellcheck: 'true',
      'aria-label': `${cim} — a bejegyzéseket egy külön sorban álló § választja el` });
    mezo.value = (t.bejegyzesek || []).map((b) => b.szoveg).join(ELVALASZTO);
    const szamlalo = el('small', { class: 'halk' });
    const frissit = () => {
      const n = mezo.value.split(/\n[ \t]*§[ \t]*\n/).map((s) => s.trim()).filter(Boolean).join(ELVALASZTO).length;
      szamlalo.textContent = `${n} / ${t.limit} karakter`;
      szamlalo.className = n > t.limit ? 'hiba-szoveg' : 'halk';
    };
    mezo.addEventListener('input', frissit); frissit();
    const f = el('form', { class: 'urlap ej-urlap', autocomplete: 'off' },
      el('label', { class: 'urlap-mezo' }, 'Bejegyzések — egy külön sorban álló § választja el őket', mezo), szamlalo,
      el('div', { class: 'gomb-sor' },
        el('a', { class: 'gomb gomb-kicsi', href: `/api/ui/memoria/letolt?hatokor=${encodeURIComponent(t.hatokor)}&gazda=${encodeURIComponent(t.gazda)}`, download: '' }, 'Letöltés (.md)'),
        el('button', { class: 'gomb gomb-kicsi gomb-vesz', type: 'button', onclick: async (ev) => {
          if (!confirm(`Nullázod: ${cim}? A régi tartalom a naplóban megmarad.`)) return;
          ev.target.disabled = true;
          try { const r = await api('/api/ui/memoria/nullaz', { method: 'POST', body: { hatokor: t.hatokor, gazda: t.gazda } }); ertesit(r.uzenet); ujra(); }
          catch (e) { ev.target.disabled = false; hibaKezel(e); }
        } }, 'Nullázás'),
        el('button', { class: 'gomb gomb-fo', type: 'submit' }, 'Mentés')));
    f.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try { const r = await api('/api/ui/memoria/ment', { method: 'POST', body: { hatokor: t.hatokor, gazda: t.gazda, szoveg: mezo.value } }); ertesit(r.uzenet); ujra(); }
      catch (e) { hibaKezel(e); }
    });
    doboz.append(f);
    if ((t.naplo || []).length) {
      doboz.append(el('details', { class: 'mem-naplo' }, el('summary', {}, 'Legutóbbi írások'),
        el('ul', {}, t.naplo.map((n) => el('li', {}, `${n.ido ? relativ(new Date(n.ido * 1000).toISOString()) : ''} · ${n.kie || n.ki || '?'} · ${n.muvelet || ''}`)))));
    }
    return doboz;
  }
}
