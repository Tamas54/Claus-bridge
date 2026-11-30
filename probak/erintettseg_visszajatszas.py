"""ÉRINTETTSÉG — a 20 valódi esetes visszajátszás próbapadja (Opus-prompt 15, 1. pár: jogszabályváltozás × iratok).

A 20 eset VALÓDI múltbeli jogszabályváltozás (`probak/erintettseg/esetek_20.json`, a hungary-law korpuszból, NJT-
forrással). Az iratok ma SZINTETIKUSAK (`iratok_szintetikus.json`), és az elvárás is szintetikus — az eredmény ezt
minden sorban kimondja. A minősítés a Kommandanté: az `--itelet` fájl ({"<irat ref>|E01": true/false}) felülírja az
elvárást, és ebből számol a próbapad találatot és téves riasztást. Hálózat nincs: a Lexonomics a rögzített esetekből
válaszol (`erintettseg.EsetHivo`).

    V=~/Claus/claus-bridge-mcp/.venv/bin/python
    $V probak/erintettseg_visszajatszas.py                     # szintetikus iratok, szabály-bíró (modell nélkül)
    $V probak/erintettseg_visszajatszas.py --elo               # a megítélés élő Claude-dal (ANTHROPIC_API_KEY kell)
    $V probak/erintettseg_visszajatszas.py --iratok F.json     # a megbízó iratai, ugyanebben az alakban
    $V probak/erintettseg_visszajatszas.py --minta F.json      # a minősítendő párok (null értékkel) a Kommandantnak
    $V probak/erintettseg_visszajatszas.py --itelet F.json     # a Kommandant minősítésével számol

A SZABÁLY-BÍRÓ (alap): minden találatra „érint”, a változás szövegének első szavaival idézve. Így a mérés az ILLESZTÉST
(horog, kulcs, időablak, lejárat) méri, nem a modell ítéletét; az `--elo` a modellt is.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

GYOKER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GYOKER))

import erintettseg  # noqa: E402

MAPPA = GYOKER / "probak" / "erintettseg"


def betolt(ut: Path) -> dict:
    return json.loads(ut.read_text(encoding="utf-8"))


async def szabaly_biro(payload: dict, *, purpose: str = "", **kw):
    """Hamis megítélő: „érint”, idézet a változás szövegéből (beillesztett, ha van; különben a törölt). Modell nincs."""
    s = str(payload["messages"][1]["content"])
    resz = {}
    for nev, minta in (("beszurt", r"Beillesztett szöveg: (.+)"), ("torolt", r"Törölt szöveg: (.+)")):
        m = re.search(minta, s)
        resz[nev] = max((m.group(1).strip() if m else "").split(" | "), key=len)
    alap = resz["beszurt"] if resz["beszurt"] not in ("", "—") else resz["torolt"]
    idezet = " ".join(alap.split()[:8]) if alap not in ("", "—") else ""
    valasz = json.dumps({"itelet": "erint", "indok": "A szabály-bíró minden találatot érintettnek vesz.",
                         "idezet": idezet}, ensure_ascii=False)
    return ({"choices": [{"message": {"role": "assistant", "content": valasz}}], "model": "szabaly-biro",
             "koltes_usd": 0.0, "usage": {}}, None, ["szabaly-biro"])


def minta_par(esetek: list[dict], iratok: list[dict], eredmeny: dict) -> dict:
    """A minősítendő párok: minden találat, és minden (irat, eset), ahol az irat az eset §-át hivatkozza."""
    import merleg
    parok = set(eredmeny["talalatok"])
    for i in iratok:
        kulcsok = {erintettseg.kulcs_adat(j)["kulcs"] for j in merleg.jogszabalyok(i["szoveg"])
                   if erintettseg.kulcs_adat(j)}
        for e in esetek:
            if f"{e['act_path']}|{e['provision']}" in kulcsok:
                parok.add(f"{i['ref']}|{e['id']}")
    return {"leiras": "A Kommandant minősítése: érintette-e az eset (valódi jogszabályváltozás) az iratot? true / false. "
                      "Ami null marad, az nem számít.", "itelet": {p: None for p in sorted(parok)}}


def jelentes(r: dict, esetek: list[dict]) -> str:
    nev = {e["id"]: f"{e['aktus']} {e['provision']} ({e['in_force_date']})" for e in esetek}
    s = [f"ÉRINTETTSÉG — visszajátszás · {r['minosites']}",
         f"Esetek: {r['esetek']} valódi jogszabályváltozás · iratok: {r['iratok']} · horgok: {r['horgok']} · "
         f"Lexonomics-hívás (hamis, rögzített): {r['hivasok_lexonomics']} · megítélés: {r['modellhivas']} "
         + (f"élő Claude-hívás (${r['usd']:.4f})" if r.get("biro") == "élő Claude" else "a szabály-bírónál (modell nélkül)"),
         f"Érintett (elvárt): {r['erintett_elvart']} · megtalálta (jelzés): {r['megtalalt']} · jelzés vagy a kabinban "
         f"gyűlő bizonytalan: {r['megtalalt_vagy_kabinban']} · téves riasztás: {r['teves_riasztas']}",
         f"Ügyek az előkészítőben: {r['ugyek']} · körök: "
         + ", ".join(f"{i + 1}. kör: {k['hivasok']} Lexonomics-hívás, {k['megitelt']} megítélés"
                     for i, k in enumerate(r.get("korok") or []))]
    if r["kimaradt"]:
        s.append("Kimaradt: " + ", ".join(f"{k} [{nev.get(k.split('|')[1], '?')}]" for k in r["kimaradt"]))
    if r["teves"]:
        s.append("Téves riasztás: " + ", ".join(f"{k} [{nev.get(k.split('|')[1], '?')}]" for k in r["teves"]))
    s.append("Találatok:")
    for k, v in sorted(r["talalatok"].items()):
        s.append(f"  {k:<16} {nev.get(k.split('|')[1], '?'):<34} → {v['itelet']:<11} {v['modszer']:<8} „{v['idezet']}”")
    return "\n".join(s)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--esetek", default=str(MAPPA / "esetek_20.json"))
    ap.add_argument("--iratok", default=str(MAPPA / "iratok_szintetikus.json"))
    ap.add_argument("--itelet", default="")
    ap.add_argument("--minta", default="")
    ap.add_argument("--ki", default="")
    ap.add_argument("--elo", action="store_true", help="a megítélés élő Claude-dal (ANTHROPIC_API_KEY kell)")
    ap.add_argument("--most", default="2026-11-30T10:00:00+01:00")
    a = ap.parse_args()
    import llm_kapu
    esetek = betolt(Path(a.esetek))["esetek"]
    iratok = betolt(Path(a.iratok))["iratok"]
    itelet = None
    if a.itelet:
        itelet = {k: bool(v) for k, v in (betolt(Path(a.itelet)).get("itelet") or {}).items() if v is not None}
    if a.elo:
        if not llm_kapu.elerheto():
            print("Az --elo-hoz Anthropic-kulcs kell (ANTHROPIC_API_KEY). SiliconFlow-ra nem küldöm: személyes adat.")
            return 2
        chat = llm_kapu.chat
    else:
        chat = szabaly_biro
        llm_kapu.elerheto = lambda: True                 # a hamis bíró helyben fut: az Anthropic API-t nem éri el
    os.environ.setdefault("ELOKESZITES", "arnyek")
    most = datetime.fromisoformat(a.most).astimezone(timezone.utc)
    r = asyncio.run(erintettseg.visszajatszas(esetek, iratok, chat=chat, most=most, itelet=itelet))
    r["biro"] = "élő Claude" if a.elo else "szabály-bíró (modell nélkül)"
    print(jelentes(r, esetek))
    print(f"Bíró: {r['biro']}")
    if a.minta:
        Path(a.minta).write_text(json.dumps(minta_par(esetek, iratok, r), ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"A minősítendő párok: {a.minta}")
    if a.ki:
        Path(a.ki).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
