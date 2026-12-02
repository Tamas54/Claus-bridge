// KEZDEMÉNYEZÉS (2026-12-02, Hermes 3. hullám) — a munkapad „Javaslatok” és „Incidensek” kártyája.
// A háttér: kezdemenyezes.py (`/api/ui/javaslat/dont`, `/api/ui/incidens/nyugtaz`); az adat az `/api/ui/allapot`
// `kezdemenyezes` mezőjében jön. Minden javaslaton az ajánlási szabály mérése: cél, adat, nettó, etalon (feltevés).
// Kérem → a feladat létrejön (a bal sávban megjelenik az új ügynök); Nem kell → nem ajánljuk újra.
// Nyugtázom → ugyanez a hiba nem csörög újra, amíg a szövege nem változik.

export function kezdemenyezesBlokk(k, h) {
  const { el, api, ertesit, frissit, relativ } = h;
  if (!k) return null;
  const jav = k.javaslatok || {};
  const fuggo = jav.fuggo || [];
  const inc = (k.incidensek || {}).nyitott || [];
  if (!fuggo.length && !inc.length) return null;

  const muvelet = async (gombSor, hibaHely, ut, body, siker) => {
    gombSor.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      const j = await api(ut, { method: 'POST', body });
      ertesit(siker(j));
      await frissit({});
    } catch (e) {
      if (e?.status === 401) return;
      hibaHely.hidden = false;
      hibaHely.textContent = e.adat?.uzenet || e.message;
      gombSor.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    }
  };

  const javaslatKartya = (j) => {
    const sor = el('div', { class: 'kartya-gombok' });
    const hiba = el('div', { class: 'kartya-hiba', hidden: true });
    sor.append(
      el('button', { class: 'gomb gomb-fo gomb-kicsi', type: 'button',
        onclick: () => muvelet(sor, hiba, '/api/ui/javaslat/dont', { id: j.id, muvelet: 'elfogad' },
          (v) => v.uzenet || 'Elfogadva — a feladat a bal sávban.') }, 'Kérem'),
      el('button', { class: 'gomb gomb-kicsi', type: 'button',
        onclick: () => muvelet(sor, hiba, '/api/ui/javaslat/dont', { id: j.id, muvelet: 'elvet' },
          () => 'Nem kell — nem ajánlom újra.') }, 'Nem kell'));
    return el('div', { class: 'draft' },
      el('b', {}, `💡 ${j.jel} ${j.cim}`),
      el('small', {}, `${j.forras_nev}${j.letrehozva ? ` · ${relativ(j.letrehozva)}` : ''}`),
      el('div', { class: 'halk', style: 'margin-top:4px' },
        (j.meres || []).map((m) => el('div', {}, el('b', {}, `${m.cim}: `), m.szoveg))),
      sor, hiba);
  };

  const incidensKartya = (i) => {
    const sor = el('div', { class: 'kartya-gombok' });
    const hiba = el('div', { class: 'kartya-hiba', hidden: true });
    sor.append(el('button', { class: 'gomb gomb-kicsi', type: 'button',
      title: 'Ugyanez a hiba nem csörög újra, amíg a szövege nem változik',
      onclick: () => muvelet(sor, hiba, '/api/ui/incidens/nyugtaz', { id: i.id },
        () => 'Nyugtázva — ugyanez a hiba nem csörög újra.') }, 'Nyugtázom'));
    return el('div', { class: 'draft' },
      el('b', {}, `⚠ ${i.feladat}`),
      el('small', {}, `${i.darab}× · ${i.hibafajta}${i.utolso ? ` · utoljára ${relativ(i.utolso)}` : ''}`),
      el('div', { class: 'halk', style: 'margin-top:4px' }, i.hiba),
      sor, hiba);
  };

  return el('section', { class: 'blokk' },
    el('div', { class: 'szakasz-cim' }, el('span', {}, 'Javaslatok és incidensek'),
      fuggo.length ? el('span', { class: 'szamlalo sarga', title: 'döntésedre vár' }, fuggo.length) : null),
    fuggo.map(javaslatKartya),
    inc.map(incidensKartya));
}
