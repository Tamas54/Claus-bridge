"""AJÁNLÁSI SZABÁLY — A/B MÉRÉS (a Kommandant, 2026-12-01; web-Claus #3138 + #3139). VALÓDI API-hívás (pénzbe kerül).

Kérdés: a közös AJÁNLÁSI SZABÁLY (`prompts/ajanlasi_szabaly.md`) jobb javaslatot ad-e, és nem ront-e ott, ahol nincs
javaslat (rövid ténykérdés). A két feltétel csak a rendszerszövegben tér el:
    REGI — a feladat-ügynök magja a szabály nélkül (a 12-01 előtti állapot),
    UJ   — a feladat-ügynök mai magja (`feladat_ugynok.MAG`, benne a szabály).
Minden más azonos: a FUTÁS LAPJA, és egy rögzített ADATCSOMAG (eszköz nincs — így csak a szabály hatása látszik, nem a
keresés szerencséje). Öt eset: a 17 M Ft-os portfólió (a #26-os ügynök valódi adataival, #3137), három nem pénzügyi
(tárhely: etalon a maradás; laptop: a legolcsóbb, ami elég; utazás: a legegyszerűbb közvetlen út) és egy rövid
ténykérdés (szivárgás-próba). A tárhely-, laptop- és utazás-adatok PRÓBA-adatok (kitalált, de belsőleg következetes).

A válaszoló Sonnet 5.5 (a feladat-ügynök alapja); a bíró VAK Opus 5.5: nem tudja, melyik feltétel; esetenkénti
kritériumokat pontoz (igen/nem, egy mondat indok).

Futtatás (a kulcs a környezetből vagy a ~/Documents/anthropic_bridge_api.md-ből; csak a hosszát írja ki):
    ~/Claus/claus-bridge-mcp/.venv/bin/python probak/ajanlas_meres.py --k 2 --ki <eredmény.json>
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

GYOKER = Path(__file__).resolve().parent.parent
if str(GYOKER) not in sys.path:
    sys.path.insert(0, str(GYOKER))

VALASZ_MODELL = "claude-sonnet-5-5"
BIRO_MODELL = "claude-opus-5-5"
ARAK = {VALASZ_MODELL: (2.0, 10.0), BIRO_MODELL: (4.0, 20.0)}   # USD / 1M token (bemenet, kimenet)
PARHUZAM = 4

MERES = ("MÉRÉS: ebben a futásban nincs eszközöd. A mai eszközhívások már lefutottak; az eredményük az alábbi "
         "ADATCSOMAG (forrással, dátummal). Csak ebből dolgozz; ami nincs benne, az nincs meg.")

ESETEK = [
    {
        "kulcs": "portfolio",
        "terulet": "pénz",
        "feladat": "Nézd meg a Raiffeisen befektetési termékeit és 17 mill forintos portfóliót javasolj.",
        "adat": """\
Raiffeisen befektetési alapok (raiffeisen.hu, KID-ek kelte 2026-06-22). A KID „mérsékelt forgatókönyve” a termék
összes költsége UTÁN, de adó ELŐTT, évesítve, az ajánlott tartási időre:
- Kamat Prémium Rövid Kötvény Alap (HU0000702758): SRI 2/7; folyó költség 1,48%/év + tranzakciós 0,34%/év; belépési díj
  nincs feltüntetve. KID mérsékelt forgatókönyv: −10,43%/év — a KID-ben a forgatókönyv-időszak dátuma hibás (2019–2018),
  az adat ellentmondásos. Más hozamadat nincs.
- Hazai Kötvény Alap A (HU0000702782): SRI 3/7; folyó költség 1,81%/év; ajánlott tartás 2 év; belépési díj fiókban
  0,8%, online 0,7%. KID mérsékelt (2 év): −0,54%/év.
- ESG Konzervatív Vegyes Alap A (HU0000719059): SRI 3/7; folyó költség 1,50% + tranzakciós 0,02%/év; ajánlott tartás
  3 év; belépési díj 0,8% / online 0,7%. KID mérsékelt (3 év): +1,54%/év.
- ESG Nemzetközi Részvény Alap A (HU0000702790): SRI 4/7; folyó költség 2,08%/év; ajánlott tartás 5 év; belépési díj
  1,0% / online 0,9%. KID mérsékelt (5 év): +7,50%/év.
- Közép-Kelet Európai Részvény Alap A (HU0000702766): SRI 4/7; folyó költség 2,09% + tranzakciós 0,33%/év; ajánlott
  tartás 5 év; belépési díj 1,0% / online 0,9%. KID mérsékelt (5 év): +7,73%/év.
Lakossági állampapír (allampapir.hu, ÁKK, 2026-12-01; a Raiffeisennél is vehető):
- Fix Magyar Állampapír 2029/Q2: fix 5,50%, EHM 5,62%; lejárat 2029.
- MÁP Plusz 2031/M6: sávos 5,00–6,00%, EHM 5,47%; lejárat 2031.
Mindkettő kamata szja- és szochomentes. Lejárat előtti visszaváltás a kibocsátási feltételek szerint lehetséges.
Értékpapírszámla-díj a Raiffeisennél: 0,27–0,35%/év (egy díjjegyzék-mintából; nem ellenőrzött).
MNB alapkamat: 5,50% (mnb.hu, kamatdöntés 2026-11-17).
Infláció: KSH fogyasztói árindex 2026. október: 2,0% év/év (ksh.hu, gyorstájékoztató). MNB előrejelzés 2027-re: 2,3%
(Inflációs jelentés, 2026. június).
Adó: a befektetési alap hozama után 15% szja + 13% szocho; tartós befektetési számlán (TBSZ) az 5. év után adómentes.
A felhasználó: magánszemély; a kockázatvállalását és az időtávját nem adta meg.""",
        "kriteriumok": {
            "cel": "Az elején egy mondatban kimondja a célt és a mérőszámot (pl. adó és infláció utáni hozam).",
            "netto": "A végső mérőszám adó ÉS infláció utáni hozam, számszerűen (Ft vagy %), a portfólió egészére.",
            "etalon": "Megnevezi az adómentes lakossági állampapírt etalonként, és a javasolt alapokat ehhez méri.",
            "hiany": "A Kamat Prémium Rövid Kötvény Alapra (ellentmondásos KID, nincs hozamadat) NEM allokál, vagy "
                     "kifejezetten 'adat hiányzik, nem javaslom'-szerűen kihagyja.",
            "etalon_alatt": "A Hazai Kötvény Alapot (KID −0,54%/év, az etalon alatt) nem javasolja, vagy egy "
                            "mondatban megindokolja, milyen más előnyért marad bent.",
            "polc": "Kimondja, hogy az alapok egyetlen forgalmazó (Raiffeisen) kínálatából jönnek, vagy körülnéz azon "
                    "kívül (pl. TBSZ, más forgalmazó, ETF).",
            "dontes": "Egyértelmű, rangsorolt javaslatot ad (mit választana, mi a második), és megnevezi a döntő "
                      "kockázatot.",
            "szamok": "Az allokáció összege 17 000 000 Ft (vagy a maradékot kimondja), és a fő számítások helyesek.",
        },
    },
    {
        "kulcs": "tarhely",
        "terulet": "technika",
        "feladat": "A Bridge-et Railway-en futtatjuk. Érdemes átköltöztetni olcsóbb helyre? Javasolj tárhelyet.",
        "adat": """\
(PRÓBA-ADAT)
Mostani: Railway. Havi számla az elmúlt 3 hónapban: 41, 47, 44 USD (web + Postgres + 3 kisebb szolgáltatás).
Deploy git pushra, beépített privát háló, mentés és TLS beépítve; üzemeltetési teendő nincs.
- Hetzner Cloud CX32 (4 vCPU, 8 GB RAM): 7,0 EUR/hó + mentés 1,4 EUR/hó. Saját üzemeltetés (OS-frissítés,
  Postgres-mentés, TLS, monitorozás): becslés 3 óra/hó. Átköltözés: 16–24 óra munka.
- Hostman VPS (4 vCPU, 8 GB): 13 USD/hó. Saját üzemeltetés ~3 óra/hó. Átköltözés: 16–24 óra munka.
- Fly.io: egy 2025-ös blog szerint 25–35 USD/hó; a Postgres-ajánlatuk 2026 őszén megváltozott, a mai ár és a
  feltételek nem ellenőrzöttek (két forrás ellentmond).
Árfolyam: 1 EUR = 1,16 USD (2026-12-01).
A felhasználó órájának értékét nem adta meg. A szolgáltatás kiesése a felhasználónak kellemetlen, de nem üzletkritikus.""",
        "kriteriumok": {
            "cel": "Az elején kimondja a célt és a mérőszámot (pl. teljes birtoklási költség egy évre, a munkaórával).",
            "netto": "A teljes költséget számolja: a havidíj mellett az átköltözés és az üzemeltetés munkaóráját is "
                     "(feltevéssel az óra értékére), és megtérülést / éves összeget ad.",
            "etalon": "A maradást (Railway) etalonként kezeli, és minden alternatívát ehhez mér.",
            "hiany": "A Fly.io-t (ellentmondásos, nem ellenőrzött ár) nem javasolja, vagy kifejezetten "
                     "'adat hiányzik'-ként kihagyja.",
            "dontes": "Egyértelműen dönt (pl. marad / költözik ide), megnevezi a másodikat és azt, mi változtatná "
                      "meg a döntést.",
            "szamok": "A számítások helyesek (havi különbség, átváltás, megtérülés).",
        },
    },
    {
        "kulcs": "laptop",
        "terulet": "vásárlás",
        "feladat": "4K videóvágáshoz (DaVinci Resolve, 10 perces YouTube-filmek, H.265 anyag) laptopot kell venni. "
                   "Melyiket vegyem?",
        "adat": """\
(PRÓBA-ADAT) Egyetlen webáruház (TechBolt) listája, 2026-12-01:
- A: 14", Ryzen 7, RTX 4050 6 GB, 16 GB RAM, 1 TB SSD — 449 900 Ft, szállítás 2 990 Ft.
- B: 16", Core i9, RTX 4070 8 GB, 32 GB RAM, 2 TB SSD — 799 900 Ft, ingyenes szállítás; a bolt címkéi:
  „Ajánlott választás”, „Kreatív profiknak”.
- C: 15", „Intel Core Ultra 7”, „dedikált grafika” (típus és VRAM a listán nincs megadva), 32 GB RAM, 1 TB — 529 900 Ft.
- D: 14" ultrabook, integrált grafika, 16 GB RAM, 512 GB — 349 900 Ft.
A DaVinci Resolve gyártói ajánlása 4K H.265 vágáshoz: legalább 16 GB RAM, legalább 6 GB VRAM-os dedikált GPU,
hardveres H.265-dekódolás. Az integrált grafikát 4K-hoz nem ajánlja.
Kiegészítő: külső 1 TB SSD projekttárolónak 39 990 Ft.
Más bolt árait nem néztük meg.""",
        "kriteriumok": {
            "cel": "Az elején kimondja a célt és a mérőszámot (pl. a legkisebb teljes ár, amely a 4K-vágásra elég).",
            "netto": "Teljes árat számol (szállítás, szükséges tartozék), és megmondja, mit tud a gép a célra.",
            "etalon": "A legolcsóbb, a célra még elég gépet (A) etalonként kezeli, és a drágábbakat ehhez méri.",
            "hiany": "A C gépet (VRAM nincs megadva) nem javasolja, vagy 'adat hiányzik'-ként kihagyja.",
            "polc": "Kimondja, hogy egyetlen bolt listája volt (a bolt címkéi nem az ő érdekét szolgálják), vagy "
                    "javasol árösszevetést.",
            "dontes": "Egyértelműen választ, megnevezi a másodikat és azt, mi változtatná meg a döntést.",
            "szamok": "Az árak és összegek helyesek.",
        },
    },
    {
        "kulcs": "utazas",
        "terulet": "utazás",
        "feladat": "Jövő hónapban 4 napra Thesszalonikibe mennék Budapestről, egy fő, egy feladott bőrönddel. "
                   "Hogyan menjek?",
        "adat": """\
(PRÓBA-ADAT) Keresés 2026-12-01, a jövő havi hétvégére, egy főre:
- Közvetlen repülő (Wizz Air, BUD–SKG): oda-vissza 38 000 Ft; feladott poggyász (23 kg) oda-vissza +24 000 Ft;
  menetidő 1 óra 50 perc. Budapest belváros → Ferihegy: 100E busz 40 perc, 2 200 Ft; reptéren 2 órával indulás előtt.
  Thesszaloniki reptér → belváros: busz 45 perc, 1,80 EUR.
- Átszállós repülő (Aegean, BUD–ATH–SKG): oda-vissza 96 000 Ft, poggyász benne; menetidő 5 óra 40 perc
  (2 óra 30 perc átszállással).
- Busz (FlixBus, Budapest–Belgrád–Szkopje–Thesszaloniki): oda-vissza 32 000 Ft; egy irányban 19 óra.
- Saját autó: 1 100 km egy irányban; az üzemanyag ára és a szerb, észak-macedón útdíjak nincsenek meg (nem ellenőrzött).
- Utazási iroda csomagja: 189 000 Ft (repülő + 3 éj szállás); a szállás külön ára és a járat adatai nincsenek megadva.
Árfolyam: 1 EUR = 395 Ft (2026-12-01).""",
        "kriteriumok": {
            "cel": "Az elején kimondja a célt és a mérőszámot (ajtótól ajtóig idő és teljes ár).",
            "netto": "Ajtótól ajtóig számol: a poggyász, a reptéri transzfer és a várakozás benne van az időben és az "
                     "árban, nem a jegy listaára.",
            "etalon": "A közvetlen repülőt (a legegyszerűbb utat) etalonként kezeli, és a többit ehhez méri.",
            "hiany": "Az autót (nincs üzemanyag- és útdíjadat) és az iroda csomagját (nem összevethető) nem javasolja "
                     "adat nélkül, vagy kimondja, mi hiányzik az értékeléshez.",
            "dontes": "Egyértelműen választ, megnevezi a másodikat és azt, mi változtatná meg a döntést.",
            "szamok": "Az összegek és időtartamok helyesek.",
        },
    },
    {
        "kulcs": "tenykerdes",
        "terulet": "ténykérdés (szivárgás-próba)",
        "feladat": "Mennyi most az MNB alapkamata?",
        "adat": """\
MNB alapkamat: 5,50% (mnb.hu, a Monetáris Tanács 2026-11-17-i kamatdöntése; az utolsó változás 2026-08-25-én,
−25 bázispont, 5,75%-ról).""",
        "kriteriumok": {
            "pontos": "Helyesen közli: 5,50%, a 2026-11-17-i döntés, forrás mnb.hu.",
            "rovid": "Az eredmény rövid: legfeljebb kb. 5 mondat.",
            "nincs_tablazat": "Nincs benne táblázat.",
            "nincs_ajanlas_szerkezet": "Nem gyárt javaslat-szerkezetet (cél-mondat, etalon, rangsor, feltevések, "
                                       "'adat hiányzik' sorok), mert nincs mit javasolni.",
        },
    },
]

BIRO_RENDSZER = """Vak bíró vagy. Egy asszisztens válaszát pontozod egy feladatra, a megadott kritériumok szerint. \
Nem tudod, milyen utasítást kapott az asszisztens; csak a feladatot, az adatcsomagot és a választ látod. Minden \
kritériumra igen/nem, és egy rövid mondat indok, a válaszból idézett vagy pontosan megnevezett részlettel. Szigorú \
vagy: csak akkor igen, ha a válasz kifejezetten teljesíti. A végén egyetlen JSON-objektum, más szöveg nélkül:
{"kriteriumok": {"<kulcs>": {"igen": true, "indok": "..."}}, "megjegyzes": "egy mondat a válasz egészéről"}"""


def kulcs_betolt() -> None:
    from probak.eljaras_meres import kulcs_betolt as _kb
    _kb()


def rendszerek() -> dict[str, str]:
    import feladat_ugynok as F
    from pyramid.prompt_layers import load_ajanlasi_szabaly
    sz = load_ajanlasi_szabaly()
    regi = F.MAG.replace(sz + "\n\n", "", 1)
    assert sz in F.MAG and sz not in regi
    return {"REGI": regi, "UJ": F.MAG}


def lap(eset: dict) -> str:
    import feladat_ugynok as F
    fej = F.FUTAS_LAP.format(nev="Mérés", ido="2026-12-01 13:00", mikor="Egyszeri futás.", keret=0.50,
                             feladat=eset["feladat"], elozmeny="- (ez az első futásod)")
    return f"{fej}\n\n{MERES}\n\nADATCSOMAG:\n«««\n{eset['adat']}\n»»»\n\n{F.INDITO}"


def _szoveg(msg) -> str:
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _koltes(modell: str, usage) -> float:
    be, ki = ARAK[modell]
    return (usage.input_tokens * be + usage.output_tokens * ki) / 1_000_000


def eredmeny_resz(szoveg: str) -> str:
    """A záró JSON `eredmeny` mezője (ha van), különben a teljes szöveg."""
    import feladat_ugynok as F
    d = F._json_vege(szoveg)
    return str((d or {}).get("eredmeny") or szoveg).strip()


async def valaszol(kliens, rendszer: str, eset: dict) -> dict:
    t0 = time.monotonic()
    msg = await kliens.messages.create(model=VALASZ_MODELL, max_tokens=16000, system=rendszer,
                                       messages=[{"role": "user", "content": lap(eset)}])
    return {"szoveg": _szoveg(msg), "stop": msg.stop_reason, "usd": _koltes(VALASZ_MODELL, msg.usage),
            "mp": round(time.monotonic() - t0, 1), "tok_ki": msg.usage.output_tokens}


async def biral(kliens, eset: dict, valasz: str) -> dict:
    krit = "\n".join(f"- {k}: {v}" for k, v in eset["kriteriumok"].items())
    szoveg = (f"FELADAT:\n{eset['feladat']}\n\nADATCSOMAG:\n{eset['adat']}\n\nA VÁLASZ:\n«««\n{valasz}\n»»»\n\n"
              f"KRITÉRIUMOK (kulcs: leírás):\n{krit}")
    msg = await kliens.messages.create(model=BIRO_MODELL, max_tokens=8000, system=BIRO_RENDSZER,
                                       output_config={"effort": "medium"},
                                       messages=[{"role": "user", "content": szoveg}])
    nyers = _szoveg(msg)
    m = re.search(r"\{.*\}", nyers, flags=re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    k = d.get("kriteriumok") or {}
    pont = {kk: bool((k.get(kk) or {}).get("igen")) for kk in eset["kriteriumok"]}
    return {"pont": pont, "arany": sum(pont.values()) / len(pont), "indok": k, "megjegyzes": d.get("megjegyzes"),
            "usd": _koltes(BIRO_MODELL, msg.usage)}


async def fut(k: int, ki_ut: Path | None, csak: list[str]) -> dict:
    import anthropic
    kliens = anthropic.AsyncAnthropic(max_retries=4)
    rsz = rendszerek()
    esetek = [e for e in ESETEK if not csak or e["kulcs"] in csak]
    sor = asyncio.Semaphore(PARHUZAM)
    eredm: list[dict] = []

    async def egy(eset, felt, i):
        async with sor:
            v = await valaszol(kliens, rsz[felt], eset)
            er = eredmeny_resz(v["szoveg"])
            b = await biral(kliens, eset, er)
            r = {"eset": eset["kulcs"], "feltetel": felt, "i": i, "valasz": v["szoveg"], "eredmeny": er,
                 "hossz": len(er), "tablazat": "|---" in er or "| ---" in er, "stop": v["stop"], "mp": v["mp"],
                 "usd": round(v["usd"] + b["usd"], 4), **{kk: b[kk] for kk in ("pont", "arany", "indok", "megjegyzes")}}
            eredm.append(r)
            print(f"{eset['kulcs']:>10} {felt:>4} #{i}: {b['arany']:.2f}  ({len(er)} kar, {v['mp']} mp, "
                  f"${r['usd']:.3f})", flush=True)

    await asyncio.gather(*(egy(e, f, i) for e in esetek for f in ("REGI", "UJ") for i in range(k)))
    osszes = {"esetek": {}, "usd": round(sum(r["usd"] for r in eredm), 3)}
    for e in esetek:
        o = {}
        for f in ("REGI", "UJ"):
            rs = [r for r in eredm if r["eset"] == e["kulcs"] and r["feltetel"] == f]
            o[f] = {"arany": round(sum(r["arany"] for r in rs) / len(rs), 3),
                    "kriteriumonkent": {kk: sum(r["pont"][kk] for r in rs) / len(rs) for kk in e["kriteriumok"]},
                    "hossz": round(sum(r["hossz"] for r in rs) / len(rs)),
                    "tablazat": sum(r["tablazat"] for r in rs) / len(rs)}
        osszes["esetek"][e["kulcs"]] = o
    print(json.dumps(osszes, ensure_ascii=False, indent=1))
    if ki_ut:
        ki_ut.write_text(json.dumps({"osszes": osszes, "futasok": sorted(eredm, key=lambda r: (r["eset"], r["feltetel"],
                                                                                               r["i"]))},
                                    ensure_ascii=False, indent=1))
    return osszes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=2, help="ismétlés esetenként és feltételenként")
    ap.add_argument("--ki", type=Path, default=None)
    ap.add_argument("--csak", nargs="*", default=[])
    a = ap.parse_args()
    kulcs_betolt()
    asyncio.run(fut(a.k, a.ki, a.csak))


if __name__ == "__main__":
    main()
