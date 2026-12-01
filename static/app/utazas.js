// UTAZÁS (2026-12-01) — a kabin ár-összevetője. A Kommandant: „kéne egy jó kis ui is neki”.
// A háttér a Bridge `utazas` eszköze (utazas.py) a `POST /api/ui/utazas` úton: repülő (Google Flights minden
// légitársasággal + Ryanair, több indulási repülőtérről), szállás (Booking + Trivago), csomag (irodák, több ország),
// földrajzi arbitrázs (ugyanaz a szoba több ország piacán). Minden ár forintban, forrással és lekérési idővel.
// A kártyák egymástól függetlenül töltődnek (egy-egy böngésző-render 15–60 mp).

const PIACOK = ['HU', 'CZ', 'PL', 'AT', 'DE', 'GB', 'TR', 'IN', 'AE', 'US'];
const REPTEREK = [['BUD', 'Budapest'], ['VIE', 'Bécs'], ['BTS', 'Pozsony'], ['DEB', 'Debrecen']];
const CELOK = [['HRG', 'Hurghada'], ['SSH', 'Sharm el-Sheikh'], ['RHO', 'Rodosz'], ['HER', 'Kréta – Heraklion'],
  ['CHQ', 'Kréta – Chania'], ['SKG', 'Thesszaloniki'], ['ATH', 'Athén'], ['CFU', 'Korfu'], ['AYT', 'Antalya'],
  ['TFS', 'Tenerife'], ['PMI', 'Mallorca'], ['BCN', 'Barcelona'], ['LIS', 'Lisszabon'], ['FCO', 'Róma'],
  ['MLA', 'Málta'], ['LCA', 'Ciprus – Larnaka'], ['DXB', 'Dubaj'], ['RAK', 'Marrákes']];
const HONAP = ['jan', 'febr', 'márc', 'ápr', 'máj', 'jún', 'júl', 'aug', 'szept', 'okt', 'nov', 'dec'];
const KULCS = 'kabin.utazas';

const ft = (n) => (n == null || Number.isNaN(+n) ? '–' : `${Math.round(+n).toLocaleString('hu-HU')} Ft`);
const zaszlo = (cc) => (/^[A-Z]{2}$/.test(cc || '') ? String.fromCodePoint(...[...cc].map((c) => 127397 + c.charCodeAt(0))) : '');
const tegnapIso = (nap) => { const d = new Date(); d.setDate(d.getDate() + nap); return d.toISOString().slice(0, 10); };

export function utazasRajzol(cel, h) {
  const { el, api, olvas, ir, relativ } = h;
  const allapot = Object.assign({
    honnan: ['BUD', 'VIE', 'BTS'], hova: 'HRG', oda: tegnapIso(60), vissza: tegnapIso(67), felnott: 2,
    szallas: '', ellatas: 'all inclusive', csomagUrl: '', csomagAr: '', arbitrazs: true, piacok: PIACOK.slice(),
  }, olvas(KULCS, {}));
  const ment = () => ir(KULCS, allapot);
  const eredmeny = { repulo: null, szallas: null, trivago: null, csomag: null };

  // ── ŰRLAP ──────────────────────────────────────────────────────────────
  const chipek = (lista, kivalasztott, felirat, onvalt) => el('div', { class: 'ut-chipek', role: 'group', 'aria-label': felirat },
    lista.map(([kod, nev]) => el('button', {
      type: 'button', class: `ut-chip${kivalasztott.includes(kod) ? ' be' : ''}`, 'aria-pressed': String(kivalasztott.includes(kod)),
      title: nev, onclick: (ev) => { onvalt(kod); ev.currentTarget.classList.toggle('be'); ev.currentTarget.setAttribute('aria-pressed', String(kivalasztott.includes(kod))); },
    }, kod === nev ? `${zaszlo(kod)} ${kod}` : el('span', {}, el('b', {}, kod), el('small', {}, nev)))));
  const valt = (tomb, kod) => { const i = tomb.indexOf(kod); if (i >= 0) tomb.splice(i, 1); else tomb.push(kod); ment(); };
  const mezo = (cimke, input, sugo) => el('label', { class: 'ut-mezo' }, el('span', { class: 'ut-cimke' }, cimke), input,
    sugo ? el('small', { class: 'halk' }, sugo) : null);
  const bemenet = (kulcs, attrs = {}) => {
    const i = el('input', { value: allapot[kulcs] ?? '', ...attrs });
    i.addEventListener('input', () => { allapot[kulcs] = attrs.type === 'number' ? (i.value === '' ? '' : +i.value) : i.value.trim(); ment(); });
    return i;
  };
  const hovaLista = el('datalist', { id: 'ut-celok' }, CELOK.map(([k, n]) => el('option', { value: k }, n)));
  const hova = bemenet('hova', { list: 'ut-celok', maxlength: 3, autocapitalize: 'characters', placeholder: 'HRG', class: 'ut-iata' });
  hova.addEventListener('input', () => { hova.value = hova.value.toUpperCase(); allapot.hova = hova.value; ment(); });
  const fo = el('span', { class: 'ut-fo' }, String(allapot.felnott));
  const lepteto = el('div', { class: 'ut-lepteto' },
    el('button', { type: 'button', class: 'gomb gomb-kicsi', 'aria-label': 'egy fővel kevesebb', onclick: () => { allapot.felnott = Math.max(1, allapot.felnott - 1); fo.textContent = allapot.felnott; ment(); } }, '−'),
    fo,
    el('button', { type: 'button', class: 'gomb gomb-kicsi', 'aria-label': 'egy fővel több', onclick: () => { allapot.felnott = Math.min(8, allapot.felnott + 1); fo.textContent = allapot.felnott; ment(); } }, '+'));
  const ellatas = el('select', { class: 'ut-select' }, [['', 'bármi'], ['all inclusive', 'all inclusive'], ['reggeli', 'reggeli'], ['félpanzió', 'félpanzió']]
    .map(([v, n]) => el('option', { value: v, selected: allapot.ellatas === v || null }, n)));
  ellatas.addEventListener('change', () => { allapot.ellatas = ellatas.value; ment(); });
  const arbKapcs = el('input', { type: 'checkbox', checked: allapot.arbitrazs || null });
  arbKapcs.addEventListener('change', () => { allapot.arbitrazs = arbKapcs.checked; piacSor.hidden = !arbKapcs.checked; ment(); });
  const piacSor = chipek(PIACOK.map((p) => [p, p]), allapot.piacok, 'piacok', (k) => valt(allapot.piacok, k));
  piacSor.hidden = !allapot.arbitrazs;
  const indit = el('button', { type: 'submit', class: 'gomb gomb-fo ut-indit' }, 'Keresés');

  const urlap = el('form', { class: 'ut-urlap', onsubmit: (ev) => { ev.preventDefault(); keres(); } },
    hovaLista,
    el('div', { class: 'ut-sor' },
      mezo('Honnan', chipek(REPTEREK, allapot.honnan, 'indulási repülőterek', (k) => valt(allapot.honnan, k)), 'több is lehet — Bécs, Pozsony gyakran olcsóbb'),
      mezo('Hova', hova, 'IATA-kód (pl. HRG, RHO, AYT)')),
    el('div', { class: 'ut-sor ut-sor-3' },
      mezo('Oda', bemenet('oda', { type: 'date', required: true })),
      mezo('Vissza', bemenet('vissza', { type: 'date' }), 'üresen: csak oda'),
      mezo('Felnőtt', lepteto)),
    el('div', { class: 'ut-sor' },
      mezo('Szálloda', bemenet('szallas', { placeholder: 'pl. The Grand Resort Hurghada' }), 'Booking + Trivago — üresen kimarad'),
      mezo('Ellátás', ellatas)),
    el('div', { class: 'ut-sor' },
      mezo('Csomag (iroda szállodaoldala)', bemenet('csomagUrl', { type: 'url', placeholder: 'https://www.invia.hu/hotel/…' }), 'invia.hu / .cz / .sk, travelplanet.pl, vagy más iroda'),
      mezo('Csomagár, ha van ajánlatod', bemenet('csomagAr', { type: 'number', min: 0, step: 'any', inputmode: 'numeric', placeholder: 'Ft / fő' }), 'ehhez mérem a külön foglalást')),
    el('div', { class: 'ut-arb' },
      el('label', { class: 'ut-kapcs' }, arbKapcs, el('span', {}, el('b', {}, 'Földrajzi arbitrázs'), ' — ugyanaz a szoba több ország piacán')),
      piacSor),
    el('div', { class: 'ut-gombsor' }, el('small', { class: 'halk' }, 'a lapok párhuzamosan töltődnek, 30–90 mp'), indit));

  // ── EREDMÉNY-KÁRTYÁK ───────────────────────────────────────────────────
  const osszeg = el('section', { class: 'ut-osszeg', hidden: true });
  const kRepulo = el('section', { class: 'ut-kartya', hidden: true });
  const kSzallas = el('section', { class: 'ut-kartya', hidden: true });
  const kCsomag = el('section', { class: 'ut-kartya', hidden: true });
  const fej = (ikon, cim, al) => el('div', { class: 'ut-kfej' }, el('span', { class: 'ut-ikon', 'aria-hidden': 'true' }, ikon),
    el('div', {}, el('b', {}, cim), al ? el('small', { class: 'halk' }, al) : null));
  const tolt = (k, ikon, cim, mit) => { k.hidden = false; k.replaceChildren(fej(ikon, cim), el('div', { class: 'ut-tolt' }, el('span', { class: 'betolt-jel kicsi' }), mit)); };
  const hibaSor = (szoveg) => el('div', { class: 'ut-hiba' }, szoveg);
  const forrasSor = (r) => el('div', { class: 'halk ut-forras' }, `${r.forras_neve || 'forrás'} · ${r.lekerdezve ? relativ(r.lekerdezve) : ''}`,
    r.forras ? [' · ', el('a', { href: r.forras, target: '_blank', rel: 'noopener noreferrer' }, 'megnyitás')] : null);

  function repuloRajzol(r) {
    const n = allapot.felnott;
    kRepulo.replaceChildren(fej('✈️', 'Repülő', `${n} fő · ${r.vissza ? 'oda-vissza' : 'csak oda'} · ${r.oda}${r.vissza ? ` → ${r.vissza}` : ''} · ár fejenként, poggyász nélkül`));
    for (const rt of r.repterenkent || []) {
      const blokk = el('div', { class: 'ut-repter' }, el('div', { class: 'ut-repter-fej' },
        el('b', {}, `${rt.honnan} → ${r.hova}`),
        rt.jaratok?.length ? el('span', { class: 'ut-ar-nagy' }, ft(rt.jaratok[0].ar_fo_huf), el('small', {}, ' /fő')) : null,
        rt.forras ? el('a', { class: 'halk', href: rt.forras, target: '_blank', rel: 'noopener noreferrer' }, 'Google Flights') : null));
      if (rt.hiba && !rt.jaratok?.length) blokk.append(hibaSor(rt.hiba));
      for (const j of (rt.jaratok || []).slice(0, 5)) {
        blokk.append(el('div', { class: 'ut-jarat' },
          el('span', { class: 'ut-ido' }, `${j.indul}–${j.erkezik}`),
          el('span', { class: 'ut-legi' }, j.legitarsasag || '?'),
          el('span', { class: `chip${j.atszallas === 0 ? ' ut-kozvetlen' : ''}` }, j.atszallas === 0 ? 'közvetlen' : `${j.atszallas} átsz. ${(j.via || []).join(', ')}`),
          j.kezipoggyasz_nincs_benne ? el('span', { class: 'chip ut-figy', title: 'a fedélzeti bőrönd külön díj' }, '🧳 külön') : null,
          el('span', { class: 'ut-ar' }, ft(j.ar_fo_huf), el('small', { class: 'halk' }, n > 1 ? ` · ${ft(j.ar_osszes_huf)}` : ''))));
      }
      kRepulo.append(blokk);
    }
    if (!(r.repterenkent || []).some((x) => x.jaratok?.length)) kRepulo.append(hibaSor('Egyik repülőtérről sem jött ár — a böngésző lehet túlterhelt; próbáld újra pár perc múlva.'));
    kRepulo.append(el('div', { class: 'halk ut-forras' }, `Google Flights (minden légitársaság) · ${relativ(r.lekerdezve)} · a Ryanair külön, a saját árkeresőjéből`));
  }

  function szallasRajzol() {
    const b = eredmeny.szallas, t = eredmeny.trivago;
    kSzallas.replaceChildren(fej('🏨', 'Szállás', `${allapot.szallas} · ${allapot.oda} → ${allapot.vissza || '?'} · ${allapot.felnott} fő${allapot.ellatas ? ` · ${allapot.ellatas}` : ''}`));
    if (t) {
      const sorok = (t.piacok || []).filter((p) => p.legolcsobb);
      const max = Math.max(...sorok.map((p) => p.legolcsobb.ar_huf), 1);
      const min = Math.min(...sorok.map((p) => p.legolcsobb.ar_huf));
      const doboz = el('div', { class: 'ut-arb-lista' },
        el('div', { class: 'ut-alcim' }, allapot.arbitrazs ? 'Trivago — piaconként (földrajzi arbitrázs)' : 'Trivago — magyar piac',
          t.megtakaritas_a_magyar_piachoz_huf > 0 ? el('span', { class: 'chip ut-nyer' }, `${zaszlo(t.legolcsobb_piac)} ${ft(t.megtakaritas_a_magyar_piachoz_huf)}-tal olcsóbb, mint a magyar`) : null));
      for (const p of sorok) {
        const ar = p.legolcsobb.ar_huf;
        doboz.append(el('div', { class: `ut-arb-sor${ar === min ? ' legjobb' : ''}` },
          el('span', { class: 'ut-piac' }, `${zaszlo(p.piac)} ${p.piac}`),
          el('span', { class: 'ut-sav' }, el('span', { class: 'ut-sav-telt', style: `width:${Math.max(8, Math.round(100 * ar / max))}%` })),
          el('span', { class: 'ut-ar' }, p.legolcsobb.link ? el('a', { href: p.legolcsobb.link, target: '_blank', rel: 'noopener noreferrer' }, ft(ar)) : ft(ar)),
          el('small', { class: 'halk ut-elado' }, p.legolcsobb.elado || ''),
          p.elteres_a_magyar_piactol_huf ? el('small', { class: `ut-elter${p.elteres_a_magyar_piactol_huf < 0 ? ' le' : ''}` },
            `${p.elteres_a_magyar_piactol_huf > 0 ? '+' : '−'}${Math.abs(p.elteres_a_magyar_piactol_huf).toLocaleString('hu-HU')}`) : el('small', {}, '')));
      }
      const nincs = (t.piacok || []).filter((p) => !p.legolcsobb).map((p) => p.piac);
      if (nincs.length) doboz.append(el('div', { class: 'halk' }, `ár nélkül: ${nincs.join(', ')}`));
      doboz.append(el('div', { class: 'halk ut-forras' }, `Trivago · ${relativ(t.lekerdezve)} · a Trivago ajánlatai hívásonként változhatnak`));
      kSzallas.append(doboz);
    } else if (allapot.szallas) kSzallas.append(el('div', { class: 'ut-tolt' }, el('span', { class: 'betolt-jel kicsi' }), 'Trivago-piacok…'));
    if (b) {
      const doboz = el('div', { class: 'ut-booking' }, el('div', { class: 'ut-alcim' }, 'Booking.com — szobánként'));
      if (b.hiba && !(b.arak || []).length) doboz.append(hibaSor(b.hiba));
      for (const x of (b.arak || []).slice(0, 6)) {
        doboz.append(el('div', { class: 'ut-szoba' },
          el('span', {}, x.szoba || 'szoba', el('small', { class: 'halk' }, ` · max ${x.max_fo} fő`)),
          x.ellatas ? el('span', { class: 'chip' }, x.ellatas) : null,
          el('span', { class: `chip${/ingyenes/.test(x.lemondas) ? ' ut-kozvetlen' : ''}` }, x.lemondas || '?'),
          el('span', { class: 'ut-ar' }, ft(x.osszesen_huf))));
      }
      doboz.append(forrasSor(b));
      kSzallas.append(doboz);
    } else if (allapot.szallas) kSzallas.append(el('div', { class: 'ut-tolt' }, el('span', { class: 'betolt-jel kicsi' }), 'Booking…'));
  }

  function csomagRajzol(c) {
    const n = allapot.felnott;
    kCsomag.replaceChildren(fej('🧳', 'Csomag', 'utazási iroda — repülő + transzfer + szálloda egyben'));
    if (c.hiba) kCsomag.append(hibaSor(c.hiba));
    if (c.tol_ar_fo) {
      const huf = c.tol_ar_fo_huf || (c.penznem === 'HUF' ? c.tol_ar_fo : null);
      kCsomag.append(el('div', { class: 'ut-csomag-fo' }, el('span', { class: 'ut-ar-nagy' }, ft(huf), el('small', {}, ' /fő-től')),
        c.penznem && c.penznem !== 'HUF' ? el('small', { class: 'halk' }, ` (${c.tol_ar_fo.toLocaleString('hu-HU')} ${c.penznem}, MNB-árfolyamon)`) : null,
        el('small', { class: 'halk' }, ` · ${n} főre ${ft(huf * n)} · a „-tól” ár a legolcsóbb időpontra és szobára`)));
    }
    const trend = c.havi_trend_fo_huf || {};
    if (Object.keys(trend).length) {
      const ho = HONAP[Number((allapot.oda || '').slice(5, 7)) - 1];
      const max = Math.max(...Object.values(trend));
      kCsomag.append(el('div', { class: 'ut-alcim' }, 'Havi ártrend (legolcsóbb ajánlat / fő)'),
        el('div', { class: 'ut-trend' }, HONAP.filter((h) => trend[h]).map((h) => el('div', { class: `ut-trend-o${h === ho ? ' ez' : ''}`, title: `${h}: ${ft(trend[h])}` },
          el('span', { class: 'ut-trend-oszlop', style: `height:${Math.max(10, Math.round(100 * trend[h] / max))}%` }),
          el('small', {}, h), el('small', { class: 'halk' }, `${Math.round(trend[h] / 1000)}e`)))));
    }
    for (const a of c.ajanlatok || []) {
      kCsomag.append(el('div', { class: 'ut-szoba' }, el('span', {}, `${a.tol} → ${a.ig}`, el('small', { class: 'halk' }, ` · ${a.nap} nap · ${a.indulas || ''}`)),
        a.ellatas ? el('span', { class: 'chip' }, a.ellatas) : null, el('span', { class: 'ut-ar' }, `${ft(a.ar_fo)} /fő`)));
    }
    for (const a of c.arak_a_lapon || []) {
      kCsomag.append(el('div', { class: 'ut-szoba' }, el('span', { class: 'halk' }, 'ár a lapon'), el('span', { class: 'ut-ar' },
        a.penznem === 'HUF' ? ft(a.ar) : `${a.ar.toLocaleString('hu-HU')} ${a.penznem}${a.huf ? ` ≈ ${ft(a.huf)}` : ''}`)));
    }
    kCsomag.append(forrasSor({ ...c, forras_neve: 'iroda szállodaoldala' }));
  }

  function osszegRajzol() {
    const n = allapot.felnott;
    const jaratok = (eredmeny.repulo?.repterenkent || []).flatMap((x) => (x.jaratok || []).map((j) => ({ ...j, honnan: j.honnan || x.honnan })));
    const legjobbJarat = jaratok.sort((a, b) => a.ar_fo_huf - b.ar_fo_huf)[0];
    const szallasArak = [];
    for (const x of eredmeny.szallas?.arak || []) szallasArak.push({ ar: x.osszesen_huf, honnan: `Booking · ${x.szoba}` });
    for (const p of eredmeny.trivago?.piacok || []) if (p.legolcsobb) szallasArak.push({ ar: p.legolcsobb.ar_huf, honnan: `Trivago ${p.piac} · ${p.legolcsobb.elado}` });
    const legjobbSzallas = szallasArak.sort((a, b) => a.ar - b.ar)[0];
    const csomagFo = +allapot.csomagAr || eredmeny.csomag?.tol_ar_fo_huf || (eredmeny.csomag?.penznem === 'HUF' ? eredmeny.csomag?.tol_ar_fo : 0) || 0;
    if (!legjobbJarat && !legjobbSzallas && !csomagFo) { osszeg.hidden = true; return; }
    const kulon = legjobbJarat && (legjobbSzallas || !allapot.szallas) ? legjobbJarat.ar_fo_huf * n + (legjobbSzallas?.ar || 0) : null;
    const csomag = csomagFo ? csomagFo * n : null;
    osszeg.hidden = false;
    const itelet = kulon && csomag
      ? (kulon < csomag ? el('div', { class: 'ut-itelet jo' }, `Külön foglalva olcsóbb: ${ft(csomag - kulon)}-tal`)
        : el('div', { class: 'ut-itelet csomag' }, `A csomag olcsóbb: ${ft(kulon - csomag)}-tal`))
      : el('div', { class: 'ut-itelet' }, 'Még töltöm a hiányzó részt…');
    osszeg.replaceChildren(
      el('div', { class: 'ut-osszeg-sor' },
        el('div', { class: 'ut-osszeg-o' }, el('small', {}, `Külön foglalva · ${n} fő`), el('b', {}, kulon ? ft(kulon) : '…'),
          el('small', { class: 'halk' }, [legjobbJarat ? `✈️ ${legjobbJarat.honnan} ${legjobbJarat.legitarsasag} ${ft(legjobbJarat.ar_fo_huf)}/fő` : '',
            legjobbSzallas ? ` · 🏨 ${legjobbSzallas.honnan} ${ft(legjobbSzallas.ar)}` : ''].join(''))),
        el('div', { class: 'ut-osszeg-o' }, el('small', {}, `Csomag · ${n} fő`), el('b', {}, csomag ? ft(csomag) : '—'),
          el('small', { class: 'halk' }, +allapot.csomagAr ? 'a megadott ajánlatod' : csomagFo ? 'az iroda „-tól” ára' : 'adj meg csomagot vagy árat'))),
      itelet,
      el('div', { class: 'halk' }, 'Külön foglalásnál a feladott poggyász és a reptéri transzfer még hozzáadódik; a vízum mindkettőnél ugyanaz.'));
  }

  // ── KERESÉS ────────────────────────────────────────────────────────────
  async function hiv(body) {
    const j = await api('/api/ui/utazas', { method: 'POST', body });
    if (j?.error) throw new Error(j.error);
    return j;
  }
  async function keres() {
    if (!allapot.hova || !allapot.oda) return h.ertesit('Kell a célállomás és az indulás napja.', true);
    if (!allapot.honnan.length) return h.ertesit('Válassz legalább egy indulási repülőteret.', true);
    indit.disabled = true; indit.textContent = 'Keresem…';
    Object.keys(eredmeny).forEach((k) => { eredmeny[k] = null; });
    osszeg.hidden = true;
    const munkak = [];
    tolt(kRepulo, '✈️', 'Repülő', `Google Flights + Ryanair: ${allapot.honnan.join(', ')} → ${allapot.hova}…`);
    munkak.push(hiv({ muvelet: 'repulo', honnan: allapot.honnan.join(','), hova: allapot.hova, oda: allapot.oda, vissza: allapot.vissza, felnott: allapot.felnott })
      .then((r) => { eredmeny.repulo = r; repuloRajzol(r); }).catch((e) => { kRepulo.append(hibaSor(e.message)); }).finally(osszegRajzol));
    if (allapot.szallas) {
      kSzallas.hidden = false; szallasRajzol();
      munkak.push(hiv({ muvelet: 'szallas', nev: allapot.szallas, checkin: allapot.oda, checkout: allapot.vissza || allapot.oda, felnott: allapot.felnott, ellatas: allapot.ellatas })
        .then((r) => { eredmeny.szallas = r; }).catch((e) => { eredmeny.szallas = { hiba: e.message, arak: [] }; }).finally(() => { szallasRajzol(); osszegRajzol(); }));
      munkak.push(hiv({ muvelet: 'arbitrazs', tipus: 'szallas', nev: allapot.szallas, checkin: allapot.oda, checkout: allapot.vissza || allapot.oda,
        felnott: allapot.felnott, piacok: (allapot.arbitrazs ? allapot.piacok : ['HU']).join(',') })
        .then((r) => { eredmeny.trivago = r; }).catch((e) => { eredmeny.trivago = { piacok: [], hiba: e.message }; }).finally(() => { szallasRajzol(); osszegRajzol(); }));
    } else kSzallas.hidden = true;
    if (allapot.csomagUrl) {
      tolt(kCsomag, '🧳', 'Csomag', 'az iroda lapja…');
      const nap = allapot.vissza ? Math.round((Date.parse(allapot.vissza) - Date.parse(allapot.oda)) / 86400000) : 0;
      munkak.push(hiv({ muvelet: 'csomag', url: allapot.csomagUrl, oda: allapot.oda, ejszaka: nap, felnott: allapot.felnott, indulas: allapot.honnan[0] })
        .then((r) => { eredmeny.csomag = r; csomagRajzol(r); }).catch((e) => { kCsomag.replaceChildren(fej('🧳', 'Csomag'), hibaSor(e.message)); }).finally(osszegRajzol));
    } else kCsomag.hidden = true;
    osszegRajzol();
    await Promise.allSettled(munkak);
    indit.disabled = false; indit.textContent = 'Keresés';
  }

  const lap = el('div', { class: 'mt-lap ut-lap' },
    el('div', { class: 'mt-bevezeto ut-hero' },
      el('b', {}, 'Repülő, szállás, csomag — egy helyen, forintban. '),
      'Repülőjegy minden légitársaságtól (Google Flights + Ryanair), több indulási repülőtérről; szállás a Bookingról és a Trivagóról; csomag az irodák lapjáról, más országból is. A földrajzi arbitrázs ugyanazt a szobát más ország piacán is megnézi.',
      el('div', { class: 'halk' }, 'Claus és minden ügynök ugyanezt az eszközt használja (`utazas`, `trivago`).')),
    urlap, osszeg, kRepulo, kSzallas, kCsomag);
  cel.replaceChildren(lap);
}
