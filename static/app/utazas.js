// UTAZÁS (2026-12-01) — a kabin ár-összevetője. A Kommandant: „kéne egy jó kis ui is neki”.
// A háttér a Bridge `utazas` eszköze (utazas.py) a `POST /api/ui/utazas` úton: repülő (Google Flights minden
// légitársasággal + Ryanair, több indulási repülőtérről), szállás (Booking + Trivago), csomag (irodák, több ország),
// földrajzi arbitrázs (ugyanaz a szoba több ország piacán). Minden ár forintban, forrással és lekérési idővel.
// A kártyák egymástól függetlenül töltődnek (egy-egy böngésző-render 15–60 mp).
// 12-07 — ÚT-TERVEZŐ (a Kommandant: „az alternatívák megjelenítésekor kellene látni az ui-n mi hol, hogyan elérhető,
// mikor repül a repcsi, mely szállásokat javasol, ezekre megnyomhatóan linknek kéne vezetnie … valamilyen
// »megfoghatóvá« kéne válnia ennek a workflownak”): az `ut` egy időszakra — repülő időpontokkal, szállás
// árszintenként (takarékos, közép, kényelmes) ár/érték szerint, a „hol foglalható” sorok linkkel, a piaconkénti ár.
// Minden `ut` keresés megmarad (Postgres, `utazas_ut_kereses`) — Claus és az ügynökök keresései is itt látszanak.

const PIACOK = ['HU', 'CZ', 'PL', 'AT', 'DE', 'GB', 'TR', 'IN', 'AE', 'US'];
const REPTEREK = [['BUD', 'Budapest'], ['VIE', 'Bécs'], ['BTS', 'Pozsony'], ['DEB', 'Debrecen']];
const CELOK = [['HRG', 'Hurghada'], ['SSH', 'Sharm el-Sheikh'], ['RHO', 'Rodosz'], ['HER', 'Kréta – Heraklion'],
  ['CHQ', 'Kréta – Chania'], ['SKG', 'Thesszaloniki'], ['ATH', 'Athén'], ['CFU', 'Korfu'], ['AYT', 'Antalya'],
  ['TFS', 'Tenerife'], ['PMI', 'Mallorca'], ['BCN', 'Barcelona'], ['LIS', 'Lisszabon'], ['FCO', 'Róma'],
  ['MLA', 'Málta'], ['LCA', 'Ciprus – Larnaka'], ['DXB', 'Dubaj'], ['RAK', 'Marrákes'], ['BRI', 'Bari'],
  ['CTA', 'Catania'], ['PMO', 'Palermo'], ['NAP', 'Nápoly'], ['PAR', 'Párizs'], ['DPS', 'Bali']];
// az út-tervező szállás-keresőjének helyneve (Trivago) az IATA-kódhoz
const HELYNEV = { HRG: 'Hurghada', SSH: 'Sharm el-Sheikh', RHO: 'Rhodes', HER: 'Heraklion', CHQ: 'Chania',
  SKG: 'Thessaloniki', ATH: 'Athens', CFU: 'Corfu', AYT: 'Antalya', TFS: 'Tenerife', PMI: 'Palma de Mallorca',
  BCN: 'Barcelona', LIS: 'Lisbon', FCO: 'Rome', MLA: 'Malta', LCA: 'Larnaca', DXB: 'Dubai', RAK: 'Marrakech', BRI: 'Bari',
  CTA: 'Catania', PMO: 'Palermo', NAP: 'Naples', PAR: 'Paris', DPS: 'Bali' };
const HONAP = ['jan', 'febr', 'márc', 'ápr', 'máj', 'jún', 'júl', 'aug', 'szept', 'okt', 'nov', 'dec'];
const KULCS = 'kabin.utazas';

const ft = (n) => (n == null || Number.isNaN(+n) ? '–' : `${Math.round(+n).toLocaleString('hu-HU')} Ft`);
const zaszlo = (cc) => (/^[A-Z]{2}$/.test(cc || '') ? String.fromCodePoint(...[...cc].map((c) => 127397 + c.charCodeAt(0))) : '');
const tegnapIso = (nap) => { const d = new Date(); d.setDate(d.getDate() + nap); return d.toISOString().slice(0, 10); };
const HETNAP = ['V', 'H', 'K', 'Sze', 'Cs', 'P', 'Szo'];
const napFmt = (iso) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso || '')) return '?';
  const d = new Date(`${iso}T12:00:00`);
  return `${HONAP[d.getMonth()]}. ${d.getDate()}. (${HETNAP[d.getDay()]})`;
};
const ejek = (oda, vissza) => Math.round((Date.parse(vissza) - Date.parse(oda)) / 86400000) || 0;
const biztos = (u) => (/^https:\/\//i.test(u || '') ? u : null);   // csak https-link a gombokra
const tavKm = (fekves) => { const m = /(\d+(?:[.,]\d+)?)\s*km/.exec(fekves || ''); return m ? m[1].replace('.', ',') : null; };
const FORRAS_NEV = { kabin: 'itt kerested', MCP: 'Claus kereste', 'ügynök': 'ügynök kereste' };
const SZINT_SOR = [['takarékos', '💶', 'a legolcsóbb harmad'], ['közép', '⚖️', 'a középső harmad'],
  ['kényelmes', '🛋️', 'a legdrágább harmad']];
const HONNAN_BOL = { BUD: 'Budapestről', VIE: 'Bécsből', BTS: 'Pozsonyból', DEB: 'Debrecenből' };
// zöld jel: reggeli benne / ingyenes lemondás — de a tagadó („A reggelit nem tartalmazza az ár”, „Vissza nem térítendő”) nem
const joFeltetel = (f) => /ingyenes|free|reggeli|breakfast/i.test(f || '') && !/(^|[^a-záéíóöőúüű])nem([^a-záéíóöőúüű]|$)|not |nélkül|without|excluded/i.test(f || '');
// a más ország piacán jött feltétel az ottani nyelven van — a gyakoriak magyarul (az eredeti a súgóban)
const FELTETEL_HU = [
  [/kahvalt[ıi] d[âa]hil|fr[üu]hst[üu]ck (inkl|inbegriffen)|[śs]niadanie (wliczone|w cenie)|sn[íi]dan[ěe] (v cen[ěe]|zahrnut)|breakfast included|caf[ée] da manh[ãa] inclu[íi]do|desayuno incluido|petit[- ]d[ée]jeuner inclus|colazione inclusa|ontbijt inbegrepen/i, 'reggeli benne'],
  [/[üu]cretsiz iptal|kostenlose stornierung|kostenlos stornierbar|bezp[łl]atne (odwo[łl]anie|anulowanie)|zru[šs]en[íi] zdarma|bezplatn[ée] zru[šs]en[íi]|free cancellation|cancelamento gr[áa]tis|cancelaci[óo]n gratuita|annulation gratuite|cancellazione gratuita|gratis annuleren/i, 'ingyenes lemondás'],
  [/iade edilmez|nicht erstattungsf[äa]hig|non[- ]refundable|bezzwrotn|nevratn|no reembolsable|non rimborsabile|non remboursable|n[ãa]o reembols[áa]vel/i, 'vissza nem térítendő'],
];
const feltetelHu = (f) => { for (const [re, hu] of FELTETEL_HU) if (re.test(f || '')) return hu; return f; };
const UT_KESZ_MP = 240;    // a teljes `ut` jellemzően 2–4 perc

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

  // ══ ÚT-TERVEZŐ (12-07) ═════════════════════════════════════════════════
  // Egy időszakra: a legolcsóbb repülőablak (minden légitársaság), a szállás árszintenként ár/érték szerint, a legjobbak
  // ára sok ország piacán. Háttérfutás: a kérés `{futas}`-szal kérdez rá, amíg kész nincs (a nézet elhagyható).
  const terv = Object.assign({ hova: 'PMO', hely: 'Palermo', tol: tegnapIso(100), ig: tegnapIso(140), min_ej: 4, max_ej: 7 },
    allapot.terv || {});
  allapot.terv = terv;
  const tMezok = {};
  const tBemenet = (kulcs, attrs = {}) => {
    const i = el('input', { value: terv[kulcs] ?? '', ...attrs });
    tMezok[kulcs] = i;
    i.addEventListener('input', () => { terv[kulcs] = attrs.type === 'number' ? (i.value === '' ? '' : +i.value) : i.value.trim(); ment(); });
    return i;
  };
  const tHova = tBemenet('hova', { list: 'ut-celok', maxlength: 3, autocapitalize: 'characters', placeholder: 'PMO', class: 'ut-iata' });
  const tHely = tBemenet('hely', { placeholder: 'pl. Palermo' });
  tHova.addEventListener('input', () => {
    tHova.value = tHova.value.toUpperCase(); terv.hova = tHova.value;
    if (HELYNEV[terv.hova]) { terv.hely = HELYNEV[terv.hova]; tHely.value = terv.hely; }
    ment();
  });
  // 12-07 este (a Kommandant: „3-4 vagy több fős családnak is … kisgyerek, gyerekágy, esetleg mozgásában korlátozott
  // személy … baráti társaság, esetleg turistacsoport”): felnőtt (csoportnak is), gyerekek életkorral, kiságy,
  // akadálymentes, szobák. A létszám ezután a csomag minden sorában „2 felnőtt + 2 gyerek”.
  const tFo = el('input', { class: 'ut-fo', type: 'number', min: 1, max: 60, inputmode: 'numeric', value: String(allapot.felnott), 'aria-label': 'felnőttek száma' });
  const foAllit = (n) => { allapot.felnott = Math.max(1, Math.min(60, Math.round(+n) || 1)); tFo.value = String(allapot.felnott); ment(); urlapCimFrissit(); };
  tFo.addEventListener('change', () => foAllit(tFo.value));
  const tLepteto = el('div', { class: 'ut-lepteto' },
    el('button', { type: 'button', class: 'gomb gomb-kicsi', 'aria-label': 'egy fővel kevesebb', onclick: () => foAllit(allapot.felnott - 1) }, '−'),
    tFo,
    el('button', { type: 'button', class: 'gomb gomb-kicsi', 'aria-label': 'egy fővel több', onclick: () => foAllit(allapot.felnott + 1) }, '+'));
  const nyersKorok = () => (String(terv.gyerekek || '').match(/\d+/g) || []).map(Number);
  const korok = () => nyersKorok().filter((k) => k <= 17);
  const kisagyKell = () => (terv.kisagy == null ? korok().some((k) => k < 3) : !!terv.kisagy);
  const tGyerek = tBemenet('gyerekek', { placeholder: 'életkoruk, pl. 6, 1', autocomplete: 'off' });
  const tSzoba = tBemenet('szobak', { type: 'number', min: 1, max: 30, inputmode: 'numeric', placeholder: 'magától' });
  const tIgenyek = el('div', { class: 'ut-chipek', role: 'group', 'aria-label': 'igények' });
  const kapcsGomb = (cimke, be, cim, onclick) => el('button', { type: 'button', class: `ut-chip${be ? ' be' : ''}`, 'aria-pressed': String(be), title: cim, onclick }, cimke);
  const igenyRajzol = () => tIgenyek.replaceChildren(
    kapcsGomb('👶 kiságy', kisagyKell(), 'csak olyan szállás, ahol kérhető kiságy (3 év alatti gyereknél magától)',
      () => { terv.kisagy = !kisagyKell(); ment(); igenyRajzol(); urlapCimFrissit(); }),
    kapcsGomb('♿ akadálymentes', !!terv.akadalymentes, 'mozgásában korlátozott utazó: akadálymentesített szállás, és a repülős segítség tudnivalói',
      () => { terv.akadalymentes = !terv.akadalymentes; ment(); igenyRajzol(); urlapCimFrissit(); }));
  igenyRajzol();
  tGyerek.addEventListener('input', () => { if (!korok().length) terv.kisagy = null; igenyRajzol(); });
  const letszamSzoveg = () => {
    const k = korok();
    return `${allapot.felnott} ${k.length ? 'felnőtt' : 'fő'}${k.length ? ` + ${k.length} gyerek` : ''}${kisagyKell() ? ' · kiságy' : ''}${terv.akadalymentes ? ' · akadálymentes' : ''}`;
  };
  const tIndit = el('button', { type: 'submit', class: 'gomb gomb-fo ut-indit' }, 'Megtervezem');
  const tUrlap = el('form', { class: 'ut-urlap', onsubmit: (ev) => { ev.preventDefault(); tervKeres(); } },
    el('div', { class: 'ut-sor' },
      mezo('Honnan', chipek(REPTEREK, allapot.honnan, 'indulási repülőterek', (k) => valt(allapot.honnan, k)), 'egy repülőtérnél hazai ünnepen Bécset és Pozsonyt is nézem'),
      mezo('Hova', tHova, 'IATA-kód (pl. PMO, ATH, CHQ)')),
    el('div', { class: 'ut-sor' },
      mezo('Szállás helye', tHely, 'város vagy környék — ebben keresem a szállást'),
      mezo('Felnőtt', tLepteto, 'társaságnak, csoportnak is')),
    el('div', { class: 'ut-sor ut-sor-3' },
      mezo('Gyerekek', tGyerek, 'az életkoruk · 2 év alatt ölben utazik'),
      el('div', { class: 'ut-mezo' }, el('span', { class: 'ut-cimke' }, 'Igények'), tIgenyek, el('small', { class: 'halk' }, '3 év alatt a kiságy magától')),
      mezo('Szobák', tSzoba, 'üresen: 4 főig 1, fölötte páronként')),
    el('div', { class: 'ut-sor ut-sor-4' },
      mezo('Indulás legkorábban', tBemenet('tol', { type: 'date', required: true })),
      mezo('Indulás legkésőbb', tBemenet('ig', { type: 'date', required: true })),
      mezo('Legalább (éj)', tBemenet('min_ej', { type: 'number', min: 1, max: 21, inputmode: 'numeric' })),
      mezo('Legfeljebb (éj)', tBemenet('max_ej', { type: 'number', min: 1, max: 21, inputmode: 'numeric' }))),
    el('div', { class: 'ut-gombsor' }, el('small', { class: 'halk' }, 'egy keresés 2–4 perc · közben nyugodtan válts nézetet, az eredmény megmarad'), tIndit));

  const tFutas = el('section', { class: 'ut-kartya ut-futas', hidden: true, 'aria-live': 'polite' });
  const tEredmeny = el('div', { class: 'ut-terv' });
  const tKorabbiCim = el('summary', {}, '🗂 Korábbi keresések');
  const tKorabbiLista = el('div', { class: 'ut-korabbi-lista' });
  const tKorabbi = el('details', { class: 'ut-kartya ut-osszecsuk ut-korabbi' }, tKorabbiCim, tKorabbiLista);
  // 12-07 este (a Kommandant: „telefonról is egyszerűbben kezelhetőnek kell lennie”): eredmény mellett az űrlap egy
  // sor — mit kerestél, koppintásra nyílik
  const tUrlapCim = el('summary', {});
  const urlapCimFrissit = () => tUrlapCim.replaceChildren(el('span', {}, '🔎 ', el('b', {}, terv.hely || terv.hova || 'Új út'),
    el('small', { class: 'halk' }, ` ${terv.hova || ''} · ${napFmt(terv.tol)} – ${napFmt(terv.ig)} indulás · ${terv.min_ej}–${terv.max_ej} éj · ${letszamSzoveg()}`)),
  el('span', { class: 'ut-modosit' }, 'módosítás'));
  urlapCimFrissit();
  const tUrlapDoboz = el('details', { class: 'ut-kartya ut-osszecsuk ut-urlap-doboz', open: true }, tUrlapCim, tUrlap);
  tUrlap.addEventListener('input', urlapCimFrissit);
  let aktivId = null;
  let oraIdozito = null;

  const link = (href, szoveg, cls = '') => (biztos(href)
    ? el('a', { href, target: '_blank', rel: 'noopener noreferrer', class: cls || null }, szoveg) : el('span', { class: cls || null }, szoveg));
  const gombLink = (href, szoveg, fo = false) => (biztos(href)
    ? el('a', { href, target: '_blank', rel: 'noopener noreferrer', class: `gomb gomb-kicsi ut-link${fo ? ' gomb-fo' : ''}` }, szoveg) : null);

  function futasMutat(indult, szoveg) {
    clearInterval(oraIdozito);
    const ora = el('b', { class: 'ut-futas-ora' }, '0:00');
    const sav = el('span', { class: 'ut-futas-telt' });
    tFutas.hidden = false;
    tFutas.replaceChildren(fej('🧭', 'Tervezem az utat…', szoveg),
      el('div', { class: 'ut-futas-sor' }, el('span', { class: 'betolt-jel kicsi' }), ora,
        el('small', { class: 'halk' }, 'repülő-naptár és minden légitársaság → szállások árszintenként, Bookingon ellenőrizve → a legjobbak ára sok ország piacán')),
      el('div', { class: 'ut-sav ut-futas-sav' }, sav));
    const lep = () => {
      if (!tFutas.isConnected) { clearInterval(oraIdozito); return; }
      const mp = Math.max(0, Math.round((Date.now() - indult) / 1000));
      ora.textContent = `${Math.floor(mp / 60)}:${String(mp % 60).padStart(2, '0')}`;
      sav.style.width = `${Math.min(96, Math.round(100 * mp / UT_KESZ_MP))}%`;
    };
    lep();
    oraIdozito = setInterval(lep, 1000);
  }
  function futasVege() { clearInterval(oraIdozito); tFutas.hidden = true; tIndit.disabled = false; tIndit.textContent = 'Megtervezem'; }

  async function tervKeres() {
    if (!/^[A-Z]{3}$/.test(terv.hova || '') || !terv.hely) return h.ertesit('Kell a cél IATA-kódja és a szállás helye.', true);
    if (!terv.tol || !terv.ig || terv.ig < terv.tol) return h.ertesit('Az indulás legkorábbi napja ne legyen a legkésőbbi után.', true);
    if (!allapot.honnan.length) return h.ertesit('Válassz legalább egy indulási repülőteret.', true);
    if (nyersKorok().some((k) => k > 17)) return h.ertesit('A gyerek életkora 0–17 év — 18 évtől felnőtt.', true);
    if (korok().filter((k) => k < 2).length > allapot.felnott) return h.ertesit('Csecsemőnként (2 év alatt) egy felnőtt kell: ölben utazik.', true);
    tIndit.disabled = true; tIndit.textContent = 'Tervezem…';
    tUrlapDoboz.open = false; urlapCimFrissit();
    const kerdes = { muvelet: 'ut', honnan: allapot.honnan.join(','), hova: terv.hova, hely: terv.hely, tol: terv.tol, ig: terv.ig,
      min_ej: +terv.min_ej || 3, max_ej: +terv.max_ej || 7, felnott: allapot.felnott };
    if (korok().length) kerdes.gyerekek = korok().join(',');
    if (terv.kisagy != null) kerdes.kisagy = !!terv.kisagy;
    if (terv.akadalymentes) kerdes.akadalymentes = true;
    if (+terv.szobak > 0) kerdes.szobak = +terv.szobak;
    allapot.futas = { kerdes, indult: Date.now() }; ment();
    futasMutat(allapot.futas.indult, `${terv.hely} (${terv.hova}) · ${napFmt(terv.tol)} – ${napFmt(terv.ig)} indulással · ${kerdes.min_ej}–${kerdes.max_ej} éj · ${letszamSzoveg()}`);
    await futasKovet(kerdes);
  }

  async function futasKovet(kerdes) {
    try {
      let j = await api('/api/ui/utazas', { method: 'POST', body: allapot.futas?.id ? { futas: allapot.futas.id } : kerdes });
      while (j && j.allapot === 'fut') {
        if (allapot.futas) { allapot.futas.id = j.futas; ment(); }
        if (!tFutas.isConnected) return;               // a nézetet elhagyta: visszatéréskor folytatja
        j = await api('/api/ui/utazas', { method: 'POST', body: { futas: j.futas } });
      }
      allapot.futas = null; ment();
      futasVege();
      if (j?.error) { tEredmeny.replaceChildren(el('section', { class: 'ut-kartya' }, fej('🧭', 'Az út-terv nem készült el'), hibaSor(j.error))); return; }
      if (!(j?.csomagok || []).length) {
        tEredmeny.replaceChildren(el('section', { class: 'ut-kartya' }, fej('🧭', 'Nincs ajánlat'),
          hibaSor(j?.hiba || 'erre az időszakra nem jött repülő + szállás ajánlat')));
        return;
      }
      valasztott = null;
      tervRajzol(j);
      korabbiFrissit();
    } catch (e) {
      if (!tFutas.isConnected) return;
      allapot.futas = null; ment();
      futasVege();
      tEredmeny.replaceChildren(el('section', { class: 'ut-kartya' }, fej('🧭', 'Az út-terv nem készült el'),
        hibaSor(e.adat?.error || e.message)));
    }
  }

  async function betolt(id, csendben = false) {
    try {
      const r = await api(`/api/ui/utazas/utak?id=${encodeURIComponent(id)}`);
      valasztott = null;
      tervRajzol(r);
      tUrlapDoboz.open = false; tKorabbi.open = false;
      if (!csendben) tEredmeny.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    } catch (e) {
      if (!csendben) h.ertesit(e.adat?.error || e.message, true);
    }
  }

  async function korabbiFrissit() {
    let utak = [];
    try { utak = (await api('/api/ui/utazas/utak')).utak || []; } catch (e) {
      tKorabbiLista.replaceChildren(hibaSor(e.adat?.error || e.message));
      return;
    }
    tKorabbiCim.textContent = `🗂 Korábbi keresések (${utak.length})`;
    if (!utak.length) {
      tKorabbiLista.replaceChildren(el('small', { class: 'halk' }, 'még nincs — az első út-terv után itt marad, Claus és az ügynökök keresései is'));
      return;
    }
    tKorabbiLista.replaceChildren(...utak.map((u) => el('button', {
      type: 'button', class: `ut-korabbi-sor${u.id === aktivId ? ' be' : ''}`, 'data-id': String(u.id), onclick: () => betolt(u.id),
    },
    el('span', { class: 'ut-korabbi-hely' }, el('b', {}, u.hely || u.hova), el('small', { class: 'halk' }, ` ${u.hova}`)),
    el('span', { class: 'ut-korabbi-datum' }, u.repulo ? `${napFmt(u.repulo.oda)} → ${napFmt(u.repulo.vissza)}` : `${u.tol} – ${u.ig}`,
      el('small', { class: 'halk' }, ` · ${u.utazok_szoveg ? u.utazok_szoveg.split(' · ')[0].replace(/ \([^)]*\)/, '') : `${u.felnott || '?'} fő`}${u.repulo?.honnan ? ` · ${u.repulo.honnan}` : ''}`)),
    el('span', { class: 'ut-ar' }, ft(u.legjobb?.osszesen_huf || u.legolcsobb_huf)),
    el('small', { class: 'halk ut-korabbi-ki' }, `${FORRAS_NEV[u.forras] || u.forras} · ${relativ(u.keresve)}`))));
  }

  // ── AZ EREDMÉNY ───────────────────────────────────────────────────────
  // 12-07 este, a Kommandant: „a google flights linkkel a user nem tud mit csinálni: az alapvetően a légitársaság
  // foglalóoldalára kéne vigyen … egységes csomagot, és onnan vinne linkekkel egyenesen a foglalóoldalakra.
  // Feltüntethetné azt is mennyit spórol.” A csomag az ajánlott (legjobb ár/érték) szállással indul; bármelyik
  // szállás „Ezt választom” gombja a csomagba teszi.
  let valasztott = null;
  let utolsoR = null;
  let szuro = 'mind';

  const rovidHol = (hol) => String(hol || '').replace(/\s*\((?:Trivago[^)]*|ellenőrizve)\)/g, '').replace(/ — ([A-Z]{2}) piac$/, ' ($1 piac)');
  const mihezSzoveg = (m) => (/Booking\.com \(ellenőrizve\)/.test(m || '') ? 'a Booking.com-on' : /magyar piac/.test(m || '') ? 'a magyar piacon' : rovidHol(m));
  const repuloGomb = (rep, fo = true) => (rep.legitarsasag_link
    ? gombLink(rep.legitarsasag_link, `Repülőjegy: ${rep.foglalas_hol || rep.legitarsasag || 'légitársaság'} ↗`, fo)
    : gombLink(rep.foglalas, 'Google Flights ↗ (ott válaszd a légitársaságot)', fo));

  function szakasz(cimke, datum, indul, erkezik, utvonal) {
    return el('div', { class: 'ut-szakasz' },
      el('small', { class: 'ut-cimke' }, cimke),
      el('b', {}, napFmt(datum)),
      el('span', { class: 'ut-ido' }, indul ? `${indul}${erkezik ? ` → ${erkezik}` : ''}` : 'az időpont a foglalási oldalon'),
      el('small', { class: 'halk' }, utvonal));
  }

  // a létszám röviden: „2 fő”, gyerekkel „2 felnőtt + 2 gyerek”
  const lsz = (r) => (r.utazok?.gyerekek?.length ? `${r.utazok.felnott} felnőtt + ${r.utazok.gyerekek.length} gyerek` : `${r.felnott || allapot.felnott} fő`);
  const kisagyChip = (k) => (!k ? null
    : k.allapot === 'kérhető' ? el('span', { class: 'chip ut-kozvetlen', title: k.forras || 'a szállás kiságy-szabálya (Booking)' }, `👶 kiságy${k.dij ? `: ${k.dij}` : ' kérhető'}`)
      : k.allapot === 'nincs' ? el('span', { class: 'chip ut-figy' }, '👶 nincs kiságy')
        : el('span', { class: 'chip', title: 'a szállásoldalon nem állt kiságy-szabály' }, '👶 kiságy: kérdezd meg'));
  const igenyJegyek = (c) => ((c.javaslat || c.kisagy || c.akadalymentes || c.gyerek_info) ? el('div', { class: 'ut-hotel-jegyek ut-igeny' },
    c.javaslat ? el('span', { class: 'chip ut-javaslat', title: [c.reszletek, c.agyak].filter(Boolean).join(' · ') || null }, `🛏 ${c.javaslat}`) : null,
    kisagyChip(c.kisagy),
    c.akadalymentes ? el('span', { class: 'chip ut-kozvetlen', title: c.akadalymentes }, '♿ akadálymentesített') : null,
    c.gyerek_info ? el('small', { class: 'halk' }, c.gyerek_info) : null) : null);
  // a tudnivalók hivatkozásai kattinthatók (segítség-oldal, csoportos foglalás)
  const linkesit = (t) => String(t).split(/(https:\/\/[^\s)]+)/).map((x) => (/^https:\/\//.test(x) ? link(x, 'oldal ↗') : x));

  function csomagKartya(r) {
    const n = lsz(r);
    const cs = (r.csomagok || []).filter((c) => c.foglalas);
    const c = cs.find((x) => x.szallas === valasztott) || cs.find((x) => x.szallas === r.ajanlott_csomag?.szallas) || cs[0];
    if (!c) return null;
    valasztott = c.szallas;
    const rep = c.repulo || {};
    const f = c.foglalas;
    const km = tavKm(c.fekves);
    const ej = ejek(rep.oda, rep.vissza);
    const ajanlott = c.szallas === r.ajanlott_csomag?.szallas;
    const olcsobb = (c.szallas_arak || []).find((x) => x.figyelem && x.ar_huf < f.ar_huf);
    return el('section', { class: 'ut-csomag', id: 'ut-csomag' },
      el('div', { class: 'ut-csomag-fej' },
        el('div', { class: 'ut-csomag-fej-bal' },
          el('small', { class: 'ut-cimke' }, ajanlott ? '⭐ Ajánlott csomag · ár/érték szerint a legjobb' : 'A választott csomag'),
          el('b', { class: 'ut-csomag-cim' }, r.hely || r.hova),
          el('small', { class: 'halk' }, `${napFmt(rep.oda)} → ${napFmt(rep.vissza)} · ${ej} éj · ${r.utazok_szoveg || n}`)),
        el('div', { class: 'ut-csomag-osszeg' }, el('b', {}, ft(c.csomag_ar_huf)), el('small', { class: 'halk' }, `összesen · ${n}`))),
      el('div', { class: 'ut-csomag-tetel' },
        el('span', { class: 'ut-csomag-ikon', 'aria-hidden': 'true' }, '✈️'),
        el('div', { class: 'ut-csomag-szoveg' },
          el('b', {}, `${rep.legitarsasag || 'Repülő'}${rep.atszallas === 0 ? ' · közvetlen' : ''}`),
          el('span', {}, `oda ${napFmt(rep.oda)} ${rep.indul || ''}${rep.erkezik ? `–${rep.erkezik}` : ''}`),
          el('span', {}, `vissza ${napFmt(rep.vissza)} ${rep.vissza_indul || ''}`),
          el('small', { class: 'halk' }, `${rep.honnan} ⇄ ${r.hova} · kis személyes táskával${rep.foglalas_datum_nelkul ? ' · a dátumot a foglalóoldalon add meg' : ''}`)),
        el('span', { class: 'ut-ar' }, ft(rep.ar_osszes_huf)),
        repuloGomb(rep)),
      el('div', { class: 'ut-csomag-tetel' },
        el('span', { class: 'ut-csomag-ikon', 'aria-hidden': 'true' }, '🏨'),
        el('div', { class: 'ut-csomag-szoveg' },
          el('b', {}, c.szallas),
          el('span', {}, [c.ertekeles ? `${String(c.ertekeles).replace('.', ',')} (${(+c.ertekelesek_szama || 0).toLocaleString('hu-HU')} értékelés)` : '',
            km ? ` · ${km} km a központtól` : '', ` · ${ej} éj`].join('')),
          el('small', { class: 'halk' }, rovidHol(f.hol), (f.feltetelek || []).slice(0, 2).map((x) => ` · ${feltetelHu(x)}`).join('')),
          igenyJegyek(c)),
        el('span', { class: 'ut-ar' }, ft(f.ar_huf)),
        gombLink(f.link, `Szállás: ${rovidHol(f.hol)} ↗`, true)),
      c.megtakaritas ? el('div', { class: 'ut-itelet jo ut-sporol' },
        `💰 Ennyit spórolsz: ${ft(c.megtakaritas.huf)} — ${mihezSzoveg(c.megtakaritas.mihez)} ${ft(c.megtakaritas.alap_huf)} lenne`) : null,
      olcsobb ? el('small', { class: 'halk' }, `Még olcsóbb lehet: ${rovidHol(olcsobb.hol)} ${ft(olcsobb.ar_huf)}, de ott az ár adó nélküli lehet — `, link(olcsobb.link, 'megnézem ↗')) : null,
      (r.tudnivalok || []).length ? el('ul', { class: 'ut-tudnivalok' }, r.tudnivalok.map((t) => el('li', {}, linkesit(t)))) : null,
      el('small', { class: 'halk' }, `Két külön foglalás: előbb a repülőjegy, aztán a szállás. Semmit nem foglaltam. · lekérdezve ${relativ(r.lekerdezve || r.as_of)}${r.kereses?.forras ? ` · ${FORRAS_NEV[r.kereses.forras] || r.kereses.forras}` : ''}`));
  }

  function repuloKartya(r, rep, n) {
    const k = el('section', { class: 'ut-kartya' },
      fej('✈️', 'Repülő', `minden csomagban ez az időpont · ${n} · kis személyes táskával, a kabinbőrönd felár`),
      el('div', { class: 'ut-jegy' },
        el('div', { class: 'ut-jegy-ut' },
          szakasz('Oda', rep.oda, rep.indul, rep.erkezik, `${rep.honnan} → ${r.hova}`),
          el('span', { class: 'ut-jegy-nyil', 'aria-hidden': 'true' }, '⇄'),
          szakasz('Vissza', rep.vissza, rep.vissza_indul, '', `${rep.vissza_honnan || r.hova} → ${rep.honnan}`)),
        el('div', { class: 'ut-jegy-info' },
          el('b', {}, rep.legitarsasag || '?'),
          rep.atszallas === 0 ? el('span', { class: 'chip ut-kozvetlen' }, 'közvetlen')
            : rep.atszallas ? el('span', { class: 'chip' }, `${rep.atszallas} átszállás`) : null,
          rep.menetido ? el('span', { class: 'chip' }, rep.menetido) : null,
          el('small', { class: 'halk' }, `${ejek(rep.oda, rep.vissza)} éj`)),
        el('div', { class: 'ut-jegy-ar' },
          el('span', { class: 'ut-ar-nagy' }, ft(rep.ar_fo_huf), el('small', {}, ' /fő')),
          el('small', { class: 'halk' }, `összesen (${n}) ${ft(rep.ar_osszes_huf)}${r.utazok?.csecsemo ? ' · a csecsemő ölben, díjjal' : ''}`)),
        el('div', { class: 'ut-gombok' }, repuloGomb(rep),
          // 12-10 (körút, nyitott pofa): a visszaút külön jegy, külön foglalóoldal
          rep.vissza_foglalas ? gombLink(rep.vissza_foglalas, `Visszaút: ${rep.vissza_foglalas_hol || 'foglalás'} ↗`) : null)));
    const alt = r.unnep?.alternativ_indulas;
    if (alt) {
      k.append(el('div', { class: 'ut-itelet csomag ut-alt' },
        `${HONNAN_BOL[alt.honnan] || `${alt.honnan} repülőtérről`} olcsóbb: ${ft(alt.megtakaritas_fo_huf)}/fő, összesen (${n}) ${ft(alt.megtakaritas_osszes_huf)} megtakarítás — `,
        `${napFmt(alt.oda)} → ${napFmt(alt.vissza)}, ${alt.legitarsasag || ''}. Az odajutás nincs benne. `,
        link(alt.foglalas, 'megnyitás ↗')));
    }
    const ablakok = r.repulo_ablakok || [];
    if (ablakok.length > 1) {
      const lista = el('div', { class: 'ut-ablakok' });
      for (const a of ablakok) {
        const ez = a.honnan === rep.honnan && a.oda === rep.oda && a.vissza === rep.vissza;
        const unnep = [...(a.unnep?.hazai || []), ...(a.unnep?.celorszag || [])];
        lista.append(el('div', { class: `ut-ablak${ez ? ' ez' : ''}` },
          el('span', { class: 'ut-ido' }, `${napFmt(a.oda)} → ${napFmt(a.vissza)}`),
          el('small', { class: 'halk' }, `${a.honnan} · ${ejek(a.oda, a.vissza)} éj${a.indul ? ` · ${a.indul}` : ''}`),
          el('span', { class: 'ut-legi' }, a.legitarsasag || '?', unnep.length ? el('span', { class: 'chip ut-figy', title: unnep.join(', ') }, 'ünnep') : null),
          el('span', { class: 'ut-ar' }, ft(a.ar_fo_huf), el('small', { class: 'halk' }, '/fő')),
          link(a.legitarsasag_link || a.foglalas, '↗', 'ut-ablak-link')));
      }
      k.append(el('details', { class: 'ut-reszlet' },
        el('summary', {}, `Más időpontok (${ablakok.length}) — ár fejenként, oda-vissza`), lista,
        el('small', { class: 'halk' }, 'más időpontnál a szállás ára is más: ahhoz új keresés kell')));
    }
    return k;
  }

  function holSor(x, elso) {
    return el('div', { class: `ut-hol-sor${elso ? ' legjobb' : ''}` },
      el('span', { class: 'ut-hol-nev' }, x.piac ? `${zaszlo(x.piac)} ` : '', x.hol || '?',
        (x.feltetelek || []).slice(0, 3).map((f) => { const hu = feltetelHu(f); return el('span', { class: `chip${joFeltetel(hu) ? ' ut-kozvetlen' : ''}`, title: hu !== f ? f : null }, hu); }),
        x.figyelem ? el('span', { class: 'chip ut-figy', title: x.figyelem }, 'adó nélküli ár lehet') : null),
      el('span', { class: 'ut-ar' }, ft(x.ar_huf)),
      gombLink(x.link, 'Megnyitás ↗', elso) || el('span', {}));
  }

  function hotelKartya(c, r, n) {
    const best = c.foglalas || c.szallas_legjobb_ar || {};
    const legjobb = c.szallas === (r.ajanlott_csomag?.szallas || r.legjobb_ar_ertek?.szallas);
    const benne = c.szallas === valasztott;
    const km = tavKm(c.fekves);
    const kep = biztos(c.kep)
      ? el('img', { class: 'ut-hotel-kep', loading: 'lazy', alt: '', src: `/api/ui/kep?u=${encodeURIComponent(c.kep)}` })
      : el('div', { class: 'ut-hotel-kep ures', 'aria-hidden': 'true' }, '🏨');
    const arak = [...(c.szallas_arak || [])].sort((a, b) => (a === best ? -1 : b === best ? 1 : a.ar_huf - b.ar_huf));
    const pa = c.piac_arak || [];
    let piacok = null;
    if (pa.length > 1) {
      const max = Math.max(...pa.map((p) => p.ar_huf), 1);
      const min = Math.min(...pa.map((p) => p.ar_huf));
      piacok = el('details', { class: 'ut-reszlet' },
        el('summary', {}, `Piaconként (${pa.length} ország)`),
        el('div', { class: 'ut-piac-lista' }, pa.map((p) => el('div', { class: `ut-piac-sor${p.ar_huf === min ? ' legjobb' : ''}` },
          el('span', { class: 'ut-piac' }, `${zaszlo(p.piac)} ${p.piac}`),
          el('span', { class: 'ut-sav' }, el('span', { class: 'ut-sav-telt', style: `width:${Math.max(8, Math.round(100 * p.ar_huf / max))}%` })),
          el('span', { class: 'ut-ar' }, ft(p.ar_huf))))),
        el('small', { class: 'halk' }, 'Trivago, ugyanaz a szállás (azonosító szerint) · a más piacon foglaláshoz az ottani oldal kell; a devizaváltás és a kártyadíj külön'));
    }
    return el('article', { class: `ut-hotel${legjobb ? ' legjobb' : ''}${benne ? ' benne' : ''}` },
      kep,
      el('div', { class: 'ut-hotel-test' },
        el('div', { class: 'ut-hotel-nev' }, link(best.link, c.szallas || '?'),
          legjobb ? el('span', { class: 'chip ut-csillag' }, '⭐ legjobb ár/érték') : null),
        el('div', { class: 'ut-hotel-jegyek' },
          c.ertekeles ? el('span', { class: 'ut-pont' }, String(c.ertekeles).replace('.', ',')) : null,
          c.ertekelesek_szama ? el('small', { class: 'halk' }, `${(+c.ertekelesek_szama).toLocaleString('hu-HU')} értékelés`) : null,
          c.csillag ? el('span', { class: 'chip' }, `${c.csillag}★`) : null,
          km ? el('span', { class: 'chip' }, `📍 ${km} km`) : (c.fekves ? el('small', { class: 'halk' }, c.fekves) : null),
          c.booking_foglalhato ? el('span', { class: 'chip ut-kozvetlen' }, 'Bookingon ellenőrizve') : null),
        igenyJegyek(c),
        el('div', { class: 'ut-hotel-ar' },
          el('span', { class: 'ut-ar-nagy' }, ft(c.csomag_ar_huf || c.osszesen_huf)),
          el('small', { class: 'halk' }, ` repülővel együtt (${n}) · szállás ${ft(best.ar_huf)} (${ft(c.ej_ar_huf)}/éj)`),
          c.megtakaritas ? el('span', { class: 'chip ut-nyer' }, `💰 ${ft(c.megtakaritas.huf)} megtakarítás`) : null),
        el('div', { class: 'ut-hotel-gombok' },
          el('button', { type: 'button', class: `gomb gomb-kicsi ut-valaszt${benne ? ' be' : ''}`, 'aria-pressed': String(benne),
            onclick: () => { valasztott = c.szallas; tervRajzol(utolsoR); document.getElementById('ut-csomag')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); },
          }, benne ? '✓ ez van a csomagban' : 'Ezt választom'),
          arak[0] ? gombLink(arak[0].link, `${rovidHol(arak[0].hol)} ↗`) : null),
        arak.length ? el('details', { class: 'ut-reszlet' },
          el('summary', {}, `Hol foglalható (${arak.length})`),
          el('div', { class: 'ut-hol' }, arak.map((x, i) => holSor(x, i === 0)))) : null,
        piacok));
  }

  // 12-10 (Faber #38) — KÖRÚT: több állomás rögzített napokkal. A repülő egy kártya, állomásonként az ajánlott szállás
  // és szintenként egy alternatíva, felül a végösszeg, alul amit nem áraz (földi út) és ami hiányzik — kimondva.
  const allomasHotel = (c, ajanlott) => el('article', { class: `ut-hotel${ajanlott ? ' legjobb' : ''}` },
    biztos(c.kep)
      ? el('img', { class: 'ut-hotel-kep', loading: 'lazy', alt: '', src: `/api/ui/kep?u=${encodeURIComponent(c.kep)}` })
      : el('div', { class: 'ut-hotel-kep ures', 'aria-hidden': 'true' }, '🏨'),
    el('div', { class: 'ut-hotel-test' },
      el('div', { class: 'ut-hotel-nev' }, link(c.link, c.szallas || '?'),
        ajanlott ? el('span', { class: 'chip ut-csillag' }, '⭐ ajánlott') : (c.szint ? el('span', { class: 'chip' }, c.szint) : null)),
      el('div', { class: 'ut-hotel-jegyek' },
        c.ertekeles ? el('span', { class: 'ut-pont' }, String(c.ertekeles).replace('.', ',')) : null,
        c.ertekelesek_szama ? el('small', { class: 'halk' }, `${(+c.ertekelesek_szama).toLocaleString('hu-HU')} értékelés`) : null,
        tavKm(c.fekves) ? el('span', { class: 'chip' }, `📍 ${tavKm(c.fekves)} km`) : null,
        c.booking_foglalhato ? el('span', { class: 'chip ut-kozvetlen' }, 'Bookingon ellenőrizve')
          : el('span', { class: 'chip ut-figy', title: 'a Trivago ára, a foglalási oldal végösszege dönt' }, 'nem ellenőrzött ár')),
      igenyJegyek(c),
      el('div', { class: 'ut-hotel-ar' }, el('span', { class: 'ut-ar-nagy' }, ft(c.ar_huf)),
        el('small', { class: 'halk' }, ` · ${ft(c.ej_ar_huf)}/éj · ${rovidHol(c.hol)}`, (c.feltetelek || []).slice(0, 2).map((x) => ` · ${feltetelHu(x)}`).join(''))),
      el('div', { class: 'ut-hotel-gombok' }, gombLink(c.link, `Szállás: ${rovidHol(c.hol)} ↗`, ajanlott))));

  // 12-11 — FÖLDI ÚT ÉS KOMP: az állomások közti szakasz (vonat, busz, komp) kártyája, a foglalási linkkel; ahol nincs
  // adat, kimondva. PROGRAMOK: állomásonként 3 élmény (értékelés, ár/fő, link a napokra és a létszámra).
  const MOD_IKON = { komp: '⛴', vonat: '🚆', busz: '🚌' };
  const eur = (x) => (x == null ? '' : `${String(x).replace('.', ',')} €/fő`);
  function foldiKartya(f) {
    const k = el('section', { class: 'ut-kartya ut-foldi' },
      fej(MOD_IKON[f.mod] || '🧭', `${f.honnan} → ${f.hova}`, `${napFmt(f.nap)}${f.mod ? ` · ${f.mod}` : ''}`));
    if (f.hiba) { k.append(hibaSor(f.hiba)); return k; }
    const ido = f.indul ? `${f.indul} → ${f.erkezik || '?'}` : '';
    const tart = f.menetido_perc ? `${Math.floor(f.menetido_perc / 60)} óra ${f.menetido_perc % 60} perc` : '';
    k.append(el('div', { class: 'ut-hotel-jegyek' },
      ido ? el('span', { class: 'chip' }, `🕐 ${ido}`) : null,
      tart ? el('small', { class: 'halk' }, tart) : null,
      (f.tarsasagok || []).length ? el('small', { class: 'halk' }, ` · ${f.tarsasagok.slice(0, 3).join(', ')}`) : null),
    el('div', { class: 'ut-hotel-ar' }, el('span', { class: 'ut-ar-nagy' }, ft(f.ar_osszes_huf)),
      el('small', { class: 'halk' }, f.ar_fo_eur != null ? ` · ${eur(f.ar_fo_eur)}` : '', f.ar_forras ? ` · ${f.ar_forras}` : '')),
    el('div', { class: 'ut-hotel-gombok' }, gombLink(f.foglalas, f.mod === 'komp' ? 'Komp: Ferryhopper ↗' : 'Jegy: Kombo ↗', true)));
    if (f.figyelem) k.append(el('div', { class: 'ut-hiba' }, f.figyelem));
    const m = f.masik?.komp;
    if (m) k.append(el('small', { class: 'halk' }, `Komppal is: ${ft(m.ar_osszes_huf)}${m.indul ? `, ${m.indul}-kor` : ''} `, gombLink(m.foglalas, 'komp ↗')));
    return k;
  }

  function programokSor(a) {
    const ps = a.programok || [];
    if (!ps.length && !a.programok_hiba) return null;
    return el('div', { class: 'ut-programok' },
      el('div', { class: 'ut-cimke' }, '🎟 Programok', a.programok_link ? [' · ', link(a.programok_link, 'több a napokra ↗')] : null),
      ps.length ? ps.map((p) => el('div', { class: 'ut-hol-sor' },
        el('span', { class: 'ut-hol-nev' }, link(p.link, p.nev),
          p.ertekeles ? el('span', { class: 'chip' }, `★ ${String(p.ertekeles).replace('.', ',')}${p.ertekelesek_szama ? ` (${(+p.ertekelesek_szama).toLocaleString('hu-HU')})` : ''}`) : null,
          p.idotartam ? el('small', { class: 'halk' }, ` ${p.idotartam}`) : null,
          p.mashonnan ? el('span', { class: 'chip ut-figy', title: 'kevés helyi ajánlat: ez máshonnan indul' }, 'máshonnan indul') : null),
        el('span', { class: 'ut-ar' }, p.ar_fo_eur != null ? eur(p.ar_fo_eur) : '–'),
        gombLink(p.link, `${p.forras || 'Megnyitás'} ↗`) || el('span', {})))
        : hibaSor(a.programok_hiba));
  }

  // 12-11 — VÁLTOZATOK: a helyek 2–3 sorrendje / beosztása; felül a váltó (végösszeggel), alatta a választott körút.
  function valtozatokRajzol(r, i = 0) {
    const vs = r.valtozatok || [];
    const v = vs[i] || vs[0];
    if (!v) { tEredmeny.replaceChildren(hibaSor('nem jött változat')); return; }
    const valto = el('section', { class: 'ut-osszeg ut-terv-fej' },
      el('div', { class: 'ut-terv-cim' }, el('b', {}, `${vs.length} változat: ${r.hely || ''}`),
        el('span', { class: 'halk' }, ` ${lsz(r)} · ${napFmt(r.tol)} → ${napFmt(r.ig)}`)),
      el('div', { class: 'ut-chipek', role: 'group', 'aria-label': 'Változatok' }, vs.map((x, j) => el('button', {
        type: 'button', class: `ut-chip${j === i ? ' be' : ''}`, 'aria-pressed': String(j === i), onclick: () => valtozatokRajzol(r, j),
      }, `${x.jel}) ${(x.sorrend || []).join(' → ') || x.szakaszok || ''} · ${ft(x.osszesen_foldi_uttal_huf || x.osszesen_huf)}${x.jel === r.ajanlott_valtozat ? ' ⭐' : ''}`))),
      el('small', { class: 'halk' }, `${v.jel}) ${v.sorrend_szoveg || v.szakaszok || ''} — ${v.miert || ''}`),
      (r.tippek || []).map((t) => el('div', { class: 'halk' }, `💡 ${t}`)));
    const k = v.korut || v;              // a mentett eredményben teljes körút, az ügynöki válaszban tömör
    korutRajzol({ repulo: r.repulo, felnott: r.felnott, utazok: r.utazok, tol: r.tol, ig: r.ig, ...k,
      kereses_id: r.kereses_id, kereses: r.kereses, _elotte: [valto], _szulo: r });
  }

  function korutRajzol(r) {
    utolsoR = r._szulo || r;
    aktivId = r.kereses_id || r.kereses?.id || null;
    if (aktivId) { allapot.utolso = aktivId; ment(); }
    tKorabbiLista.querySelectorAll('.ut-korabbi-sor').forEach((b) => b.classList.toggle('be', String(aktivId) === b.dataset.id));
    const n = lsz(r);
    const rep = r.repulo || {};
    const allomasok = r.allomasok || [];
    const szint = Object.entries(r.szintenkent_osszesen || {}).filter(([, x]) => x.teljes)
      .map(([nev, x]) => `${nev} ${ft(x.osszesen_huf)}`).join(' · ');
    const resz = [...(r._elotte || []), el('section', { class: 'ut-osszeg ut-terv-fej' },
      el('div', { class: 'ut-terv-cim' }, el('b', {}, `Körút: ${allomasok.map((a) => a.hely).join(' → ')}`),
        el('span', { class: 'halk' }, ` ${n} · ${napFmt(r.tol)} → ${napFmt(r.ig)}`)),
      el('div', { class: `ut-itelet ${r.teljes ? 'jo' : 'csomag'}` },
        `Összesen ${ft(r.osszesen_foldi_uttal_huf || r.osszesen_huf)} (${n}): repülő ${ft(r.repulo_huf)} + szállás ${ft(r.szallas_osszesen_huf)}`
          + (r.foldi_ut_huf ? ` + földi út, komp ${ft(r.foldi_ut_huf)}` : ''),
        r.teljes ? '' : ' — nem teljes, a hiányt lent mondom ki'),
      szint ? el('small', { class: 'halk' }, `Szintenként: ${szint}`) : null)];
    if (rep.ar_fo_huf) resz.push(repuloKartya(r, rep, n));
    const foldi = [...(r.foldi_ut || [])];           // az állomásra vivő szakasz az állomás előtt, a hazaút a végén
    const odaviv = (hely) => { const j = foldi.findIndex((f) => f.hova === hely); return j >= 0 ? foldi.splice(j, 1)[0] : null; };
    allomasok.forEach((a, i) => {
      const be = odaviv(a.hely);
      if (be) resz.push(foldiKartya(be));
      const k = el('section', { class: 'ut-kartya' }, fej('🏨', `${i + 1}. ${a.hely}`, `${napFmt(a.checkin)} → ${napFmt(a.checkout)} · ${a.ej} éj`));
      if (!a.ajanlott) k.append(hibaSor(a.hiba || 'erre az állomásra nem jött szállás'));
      else {
        k.append(allomasHotel(a.ajanlott, true));
        for (const x of Object.values(a.szintek || {})) if (x && x.szallas !== a.ajanlott.szallas) k.append(allomasHotel(x, false));
      }
      const prog = programokSor(a);
      if (prog) k.append(prog);
      resz.push(k);
    });
    foldi.forEach((f) => resz.push(foldiKartya(f)));
    const megj = [...(r.hianyok || []).map((h) => el('div', { class: 'ut-hiba' }, h)),
      ...(r.megjegyzesek || []).map((t) => el('div', {}, t)),
      (r.nincs_benne || []).length ? el('div', {}, `Nincs az összegben: ${r.nincs_benne.join(' · ')}`) : null,
      ...(r.tudnivalok || []).map((t) => el('div', {}, linkesit(t))),
      el('small', { class: 'halk' }, `Külön foglalások: előbb a repülőjegy, aztán állomásonként a szállás. Semmit nem foglaltam. · lekérdezve ${relativ(r.lekerdezve || r.as_of)}`)];
    resz.push(el('section', { class: 'ut-kartya ut-megj halk' }, megj));
    tEredmeny.replaceChildren(...resz);
  }

  function tervRajzol(r) {
    if (r?.muvelet === 'valtozatok') { valtozatokRajzol(r); return; }
    if (r?.muvelet === 'korut') { korutRajzol(r); return; }
    utolsoR = r;
    // a megnyitott keresés lesz az űrlap: a „módosítás” ebből indul (12-07: a Chania-eredmény fölött Palermo állt)
    if (r.hova && r.hely) {
      for (const k of ['hova', 'hely', 'tol', 'ig', 'min_ej', 'max_ej']) if (r[k]) terv[k] = r[k];
      const u = r.utazok || {};
      const gy = u.gyerekek || [];
      terv.gyerekek = gy.join(', ');
      terv.akadalymentes = !!u.akadalymentes;
      terv.kisagy = gy.length && u.kisagy !== gy.some((k) => k < 3) ? !!u.kisagy : null;
      terv.szobak = u.szobak_megadva ? u.szobak : '';
      for (const [k, i] of Object.entries(tMezok)) if (terv[k] != null) i.value = terv[k];
      if (r.felnott) { allapot.felnott = r.felnott; tFo.value = String(r.felnott); }
      igenyRajzol();
      ment(); urlapCimFrissit();
    }
    aktivId = r.kereses_id || r.kereses?.id || null;
    if (aktivId) { allapot.utolso = aktivId; ment(); }
    tKorabbiLista.querySelectorAll('.ut-korabbi-sor').forEach((b) => b.classList.toggle('be', String(aktivId) === b.dataset.id));
    const n = lsz(r);
    const cs = r.csomagok || [];
    const rep = cs[0]?.repulo || {};
    const resz = [];
    const csomag = csomagKartya(r);
    if (csomag) resz.push(csomag);
    else {
      const lj = r.legjobb_ar_ertek;
      resz.push(el('section', { class: 'ut-osszeg ut-terv-fej' },
        el('div', { class: 'ut-terv-cim' }, el('b', {}, r.hely || r.hova),
          el('span', { class: 'halk' }, ` ${r.hova} · ${n} · ${napFmt(rep.oda)} → ${napFmt(rep.vissza)} · ${ejek(rep.oda, rep.vissza)} éj`)),
        lj ? el('div', { class: 'ut-itelet jo' }, `⭐ Ár/érték szerint a legjobb: ${lj.szallas}${lj.szint ? ` (${lj.szint})` : ''} — repülővel együtt ${ft(lj.osszesen_huf)} (${n})`) : null));
    }
    resz.push(repuloKartya(r, rep, n));
    const vanSzint = cs.some((c) => c.szint);
    const szintek = vanSzint ? SZINT_SOR : [[null, '🏨', 'végösszeg szerint']];
    const szekciok = [];
    for (const [szint, ikon, al] of szintek) {
      const lista = cs.filter((c) => !szint || c.szint === szint).sort((a, b) => (vanSzint ? (b.ar_ertek || 0) - (a.ar_ertek || 0) : a.osszesen_huf - b.osszesen_huf));
      if (!lista.length) continue;
      const sz = el('section', { class: 'ut-kartya ut-szint', 'data-szint': szint || 'mind', hidden: szuro !== 'mind' && szuro !== szint },
        fej(ikon, szint ? `Szállás — ${szint}` : 'Szállás', `${al} · ár/érték szerint (értékelés, távolság, éjszakai ár)`),
        lista.map((c) => hotelKartya(c, r, n)));
      szekciok.push(sz);
    }
    if (vanSzint && szekciok.length > 1) {
      const chipek = el('div', { class: 'ut-chipek ut-szint-chipek', role: 'group', 'aria-label': 'árszint' },
        [['mind', 'Mind'], ...SZINT_SOR.map(([sz]) => [sz, sz])].map(([k, nev]) => el('button', {
          type: 'button', class: `ut-chip${szuro === k ? ' be' : ''}`, 'aria-pressed': String(szuro === k),
          onclick: (ev) => {
            szuro = k;
            chipek.querySelectorAll('.ut-chip').forEach((b) => { const be = b === ev.currentTarget; b.classList.toggle('be', be); b.setAttribute('aria-pressed', String(be)); });
            szekciok.forEach((x) => { x.hidden = k !== 'mind' && x.dataset.szint !== k; });
          },
        }, nev)));
      resz.push(el('div', { class: 'ut-szint-sav' }, el('small', { class: 'halk' }, 'Más szállás:'), chipek));
    }
    resz.push(...szekciok);
    const megj = [];
    if ((r.hostel_jellegu_kihagyva || []).length) {
      megj.push(el('div', {}, 'Hostel-jellegű, kihagyva: ', r.hostel_jellegu_kihagyva.map((x, i) => [i ? ', ' : '',
        link(x.trivago_link || x.booking, `${x.nev} (${String(x.ertekeles).replace('.', ',')}, ${ft(x.trivago_ar_huf || x.booking_ar_huf)})`)])));
    }
    if ((r.kiesett_kisagy_nelkul || []).length) megj.push(el('div', {}, `Kiságy nincs, kihagyva: ${r.kiesett_kisagy_nelkul.join(', ')}`));
    if (r.becsles) megj.push(el('div', {}, `Szállás: ${r.becsles} — BECSLÉS, a csoportajánlat igazolja.`));
    if (r.csoportos_kereso) megj.push(el('div', {}, `A Booking csoportos keresője nem adott találatot (${r.csoportos_kereso}) — a Trivago jelöltjei a teljes létszámmal.`));
    if ((r.szallas_kiesett_nem_foglalhato || []).length) {
      megj.push(el('div', {}, `A Bookingon nem foglalható, kihagyva: ${r.szallas_kiesett_nem_foglalhato.join(', ')}`));
    }
    megj.push(el('div', {}, `A Booking-ár ellenőrzött végösszeg${r.utazok ? ' a teljes létszámra (a Booking javasolt egységével)' : ''}; a többi metakereső-ár (Trivago), a foglalási oldal végösszege dönt. Repülőjegy: kis személyes táska; a kabinbőrönd és a feladott poggyász felár.`));
    resz.push(el('section', { class: 'ut-kartya ut-megj halk' }, megj));
    tEredmeny.replaceChildren(...resz);
  }

  const tervResz = el('div', { class: 'ut-resz' }, tKorabbi, tUrlapDoboz, tFutas, tEredmeny);
  const konkretResz = el('div', { class: 'ut-resz' }, urlap, osszeg, kRepulo, kSzallas, kCsomag);
  const MODOK = [['terv', 'Út-tervező', 'időszakra, szállással, árszintenként'], ['egy', 'Konkrét út', 'megadott napokra, adott szállodára']];
  allapot.mod = MODOK.some(([k]) => k === allapot.mod) ? allapot.mod : 'terv';
  const fulek = el('div', { class: 'ut-fulek', role: 'tablist' }, MODOK.map(([k, nev, al]) => el('button', {
    type: 'button', role: 'tab', class: `ut-ful${allapot.mod === k ? ' be' : ''}`, 'aria-selected': String(allapot.mod === k),
    onclick: (ev) => {
      allapot.mod = k; ment();
      fulek.querySelectorAll('.ut-ful').forEach((b) => { const be = b === ev.currentTarget; b.classList.toggle('be', be); b.setAttribute('aria-selected', String(be)); });
      tervResz.hidden = k !== 'terv'; konkretResz.hidden = k !== 'egy';
    },
  }, el('b', {}, nev), el('small', {}, al))));
  tervResz.hidden = allapot.mod !== 'terv'; konkretResz.hidden = allapot.mod !== 'egy';

  // 12-07 este: az utazási ügynök ablakában beágyazva — bevezető és fülek nélkül, csak az út-terv (`h.beagyazott`)
  if (h.beagyazott) { tervResz.hidden = false; konkretResz.hidden = true; }
  const lap = h.beagyazott ? el('div', { class: 'ut-lap ut-lap-beagyazott' }, hovaLista, tervResz) : el('div', { class: 'mt-lap ut-lap' },
    el('div', { class: 'mt-bevezeto ut-hero' },
      el('b', {}, 'Repülő, szállás, csomag — egy helyen, forintban. '),
      'Az Út-tervező egy időszakra keresi a legolcsóbb repülőt (minden légitársaság, több indulási repülőtér), a szállást árszintenként ár/érték szerint, és megmutatja, melyik ország piacán a legolcsóbb ugyanaz a szoba. Minden ajánlat mellett a foglalási oldal linkje.',
      el('div', { class: 'halk' }, 'Claus és minden ügynök ugyanezt az eszközt használja (`utazas`) — az ő kereséseik is itt maradnak.')),
    hovaLista, fulek, tervResz, konkretResz);
  cel.replaceChildren(lap);

  korabbiFrissit();
  if (!h.beagyazott && allapot.futas?.kerdes && Date.now() - (allapot.futas.indult || 0) < 15 * 60 * 1000) {
    // a nézetet futás közben hagyta el: a futás a Bridge-en megy tovább — folytatjuk a követést
    allapot.mod = 'terv'; tervResz.hidden = false; konkretResz.hidden = true;
    tIndit.disabled = true; tIndit.textContent = 'Tervezem…'; tUrlapDoboz.open = false;
    futasMutat(allapot.futas.indult, `${allapot.futas.kerdes.hely} (${allapot.futas.kerdes.hova}) · folytatom a követést`);
    futasKovet(allapot.futas.kerdes);
  } else {
    if (allapot.futas && !h.beagyazott) { allapot.futas = null; ment(); }
    const id = String(h.ut || allapot.utolso || '').replace(/\D/g, '');
    if (id) {
      if (h.ut) { allapot.mod = 'terv'; tervResz.hidden = false; konkretResz.hidden = true; }
      betolt(id, true);
    }
  }
}
