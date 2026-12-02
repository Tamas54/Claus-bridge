// SKILL-MŰVELETEK (2026-12-02, a Hermes-átvétel egyesítése) — az Eljárások lap kiegészítése: telepítés linkről, az
// archivált skillek visszahozása, a skill-napló egy-egy bejegyzésének visszavonása, és a részletnél a zár és a kitűzés.
// A háttér: `skill_kabin.py` (`/api/ui/skill/*`) → `eljaras_bekotes.kabin_*`. Minden gomb megmondja, mi lett, és a
// lap frissül (vissza oda, ahonnan indult). A Kommandant keze: amit zárol, ahhoz ügynök (a tanulókör sem) nem nyúl.

const MUVELET = {
  create: 'létrehozva', edit: 'átírva', patch: 'javítva', write_file: 'melléklet írva', remove_file: 'melléklet törölve',
  archive: 'archiválva', restore: 'visszahozva', delete: 'törölve', install: 'telepítve', rollback: 'visszavonva',
  'pre-rollback': 'mentés a visszavonás előtt', migrate: 'átvéve a régi tárból', 'curator-restore': 'mentésből visszaállítva',
};
const KI = { user: 'te', agent: 'Claus', curator: 'a kurátor vagy a tanulókör' };
const FORRAS = { kommandant: 'te', tanulokor: 'a tanulókör', kurator: 'a kurátor', telepites: 'telepítés linkről', faber: 'a Faber',
  eljaras: 'Claus', feldwebel: 'Claus', leutnant: 'a Leutnant' };

const STILUS = `.sk-doboz{margin:14px 0;padding:12px 14px;background:var(--card);border:1px solid var(--hair);border-radius:var(--radius-sm)}
.sk-doboz h3{margin:0 0 6px;font-size:1rem}.sk-sor{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:6px 0;border-top:1px solid var(--hair)}
.sk-sor:first-of-type{border-top:0}.sk-sor .halk{font-size:.85em}.sk-telepit{display:flex;gap:8px;flex-wrap:wrap}
.sk-telepit input{flex:1 1 260px;min-width:0}`;

function stilus() {
  if (document.getElementById('sk-stilus')) return;
  const s = document.createElement('style');
  s.id = 'sk-stilus'; s.textContent = STILUS;
  document.head.append(s);
}

function naploSor(e, h, frissit) {
  const { el, api, ertesit, relativ, hibaKezel } = h;
  const ki = FORRAS[e.forras] || KI[e.actor] || e.forras || '?';
  const visszavonhato = !['pre-rollback'].includes(e.action);
  return el('div', { class: 'sk-sor' },
    el('div', {}, el('b', {}, e.skill), ` — ${MUVELET[e.action] || e.action} · ${ki}`,
      el('div', { class: 'halk' }, `${relativ(e.ts)}${(e.fajlok || []).length ? ` · ${e.fajlok.join(', ')}` : ''}`)),
    visszavonhato ? el('button', { class: 'gomb gomb-kicsi', type: 'button', title: 'Egy lépés vissza: a bejegyzés előtti állapot. A visszavonás maga is a naplóba kerül, és visszavonható.',
      onclick: async (ev) => {
        if (!confirm(`Visszavonod: ${e.skill} — ${MUVELET[e.action] || e.action}? A mostani állapot mentés lesz a naplóban.`)) return;
        ev.target.disabled = true;
        try { await api('/api/ui/skill/visszavon', { method: 'POST', body: { id: e.id } }); ertesit('Visszavonva. A napló új sora maga is visszavonható.'); frissit(); }
        catch (x) { ev.target.disabled = false; hibaKezel(x); }
      } }, 'Visszavonom') : null);
}

// Az Eljárások lista alja: telepítés linkről, archivált skillek, a skill-napló (a legutóbbi 30)
export function skillMuveletek(lap, h) {
  const { el, api, ertesit, hibaKezel } = h;
  stilus();
  const doboz = el('section', { class: 'sk-doboz' }, el('h3', {}, 'Skillek: napló, archívum, telepítés'),
    el('div', { class: 'halk' }, 'Minden változás (Claus, a tanulókör, a kurátor, a Faber vagy a te kezed) a naplóba kerül, és egy lépésben visszavonható. A kurátor soha nem töröl: archivál, innen visszahozod.'));
  const naploHely = el('div', {}, el('div', { class: 'betolt-jel', 'aria-label': 'Betöltés' }));
  const archHely = el('div', {});
  const url = el('input', { name: 'skill_url', placeholder: 'GitHub- vagy skills.sh-link a skillhez', spellcheck: 'false', autocomplete: 'off' });
  const telepit = el('form', { class: 'sk-telepit', autocomplete: 'off' }, url,
    el('button', { class: 'gomb gomb-kicsi', type: 'submit', title: 'A link rögzített commitjáról tölt le, a biztonsági szkenner után; naplózva, visszavonható' }, 'Telepítés'));
  telepit.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!url.value.trim()) return;
    const g = telepit.querySelector('button'); g.disabled = true;
    try { const r = await api('/api/ui/skill/telepit', { method: 'POST', body: { url: url.value.trim() } }); ertesit(`Telepítve: ${r.name || 'a skill'} (commit ${String(r.commit || '').slice(0, 7)}).`); url.value = ''; h.ujra(); }
    catch (x) { hibaKezel(x); } finally { g.disabled = false; }
  });
  doboz.append(el('h3', { class: 'szef-cim' }, 'Telepítés linkről'), telepit,
    el('h3', { class: 'szef-cim' }, 'Archivált skillek'), archHely,
    el('h3', { class: 'szef-cim' }, 'Skill-napló (legutóbbi 30)'), naploHely);
  lap.append(doboz);

  const frissit = () => betolt();
  async function betolt() {
    try {
      const [n, a] = await Promise.all([api('/api/ui/skill/naplo'), api('/api/ui/skill/archivaltak')]);
      const sorok = (n.naplo || []).filter((e) => e.action !== 'pre-rollback');
      naploHely.replaceChildren(...(sorok.length ? sorok.map((e) => naploSor(e, h, frissit)) : [el('div', { class: 'ures' }, 'A napló üres.')]));
      const arch = a.archivaltak || [];
      archHely.replaceChildren(...(arch.length ? arch.map((s) => el('div', { class: 'sk-sor' },
        el('div', {}, el('b', {}, s.nev), el('div', { class: 'halk' }, s.leiras || '')),
        el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: async (ev) => {
          ev.target.disabled = true;
          try { await api('/api/ui/skill/visszahoz', { method: 'POST', body: { nev: s.nev } }); ertesit(`Visszahozva: ${s.nev}. Újra a katalógusban.`); h.ujra(); }
          catch (x) { ev.target.disabled = false; hibaKezel(x); }
        } }, 'Visszahozom'))) : [el('div', { class: 'ures' }, 'Nincs archivált skill.')]));
    } catch (x) { naploHely.replaceChildren(el('div', { class: 'ures' }, String(x.message || x))); }
  }
  betolt();
}

// Egy skill részlete: zár és kitűzés (a te kezed), és a saját naplója
export function skillReszlet(lap, d, h) {
  const { el, api, ertesit, hibaKezel } = h;
  if (!d || !d.nev || d.fajta === 'jelolt') return;
  stilus();
  const doboz = el('section', { class: 'sk-doboz' }, el('h3', {}, 'Zár, kitűzés, napló'), el('div', { class: 'betolt-jel', 'aria-label': 'Betöltés' }));
  lap.append(doboz);
  const frissit = () => betolt();
  async function kapcsol(ut, kulcs, ertek, uzenet) {
    try { await api(`/api/ui/skill/${ut}`, { method: 'POST', body: { nev: d.nev, [kulcs]: ertek } }); ertesit(uzenet); frissit(); }
    catch (x) { hibaKezel(x); }
  }
  async function betolt() {
    try {
      const [a, n] = await Promise.all([api(`/api/ui/skill/allapot?nev=${encodeURIComponent(d.nev)}`),
        api(`/api/ui/skill/naplo?nev=${encodeURIComponent(d.nev)}`)]);
      const sorok = (n.naplo || []).filter((e) => e.action !== 'pre-rollback');
      doboz.replaceChildren(el('h3', {}, 'Zár, kitűzés, napló'),
        el('div', { class: 'halk' }, `${a.zarolva ? 'Zárolva: ügynök (a tanulókör sem) nem nyúl hozzá. ' : 'Nincs zárolva: Claus és a tanulókör javíthatja (naplózva). '}`
          + `${a.kituzve ? 'Kitűzve: a kurátor nem archiválja.' : 'Nincs kitűzve: ha 30 napig senki nem használja, a kurátor archiválja (visszahozható).'}`),
        el('div', { class: 'gomb-sor' },
          el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => kapcsol('zarol', 'zarolva', !a.zarolva, a.zarolva ? 'Feloldva: Claus újra javíthatja.' : 'Zárolva: ügynök nem nyúl hozzá.') }, a.zarolva ? 'Zár feloldása' : 'Zárolom'),
          el('button', { class: 'gomb gomb-kicsi', type: 'button', onclick: () => kapcsol('kituz', 'kituzve', !a.kituzve, a.kituzve ? 'Levéve: a kurátor újra kezeli.' : 'Kitűzve: a kurátor nem archiválja.') }, a.kituzve ? 'Kitűzés levétele' : 'Kitűzöm')),
        ...(sorok.length ? sorok.map((e) => naploSor(e, h, frissit)) : [el('div', { class: 'halk' }, 'Ennek a skillnek még nincs naplóbejegyzése (útmutató: a repóban él).')]));
    } catch (x) { doboz.replaceChildren(el('div', { class: 'ures' }, String(x.message || x))); }
  }
  betolt();
}
