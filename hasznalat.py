# Forrás: hermes-agent agent/insights.py @ 90f5ed2 (MIT) — az összesítő szerkezete (áttekintés, modell-, felület-, eszköz- és skill-bontás, aktivitás) a Hermesé; a forrás a Bridge kör-nyoma (nyom.py, Postgres), nem az ő SQLite-munkamenettáruk.
"""HASZNÁLAT (2026-12-02, a Hermes Agent 4. hulláma: `agent/insights.py`) — mennyi token, mennyi pénz, melyik eszköz és
eljárás (skill) mennyit fut, mi lassú, mi drága, mi sosem használt. A Kassza, a Pult és a Faber „használat” bemenete.

MIÉRT
-----
A Faber önfejlesztő (#3383) egyik bemenete a HASZNÁLAT: „mi lassú, drága, sosem használt”. A kurátor NEM innen
dönt (a skillek életciklusát a skill-tár saját számlálójából viszi — egyesítés 12-02: nincs második jel). A Kassza a szolgáltatók egyenlegét látja (mennyi fogy), azt nem, HOL fogy; a Pult a
termékeink felhasználóit látja, a Bridge saját forgalmát nem.

HOGYAN
------
NEM új mérés és NEM új tár: minden szám a meglévő kör-nyomból jön (`nyom.py`, Postgres `nyom` tábla; DSN nélkül a
memória-tár — a jelentés kimondja, melyik). A nyomban körönként: cél, osztály, modell, eszközök sorrendben (ismétléssel)
és a hibásak, modellhívások, USD, idő, be/ki token, jelek (eljárás-olvasás/-mentés, gyanús tartalom, padló, kivonat). Az
eszközönkénti időt a nyom eddig nem mérte: a „lassú eszköz” a kör ideje, amelyben az eszköz futott — kimondva. 12-14
(Faber #47): ahol a nyom méri (`jelek.eszkoz_ido`, ma a külső MCP-k), ott a saját átlag is látszik
(`sajat_atlag_ido_s`, `gyorsitotar_talalat`); a „lassú” döntés mércéje változatlanul a kör ideje.
12-21 (Faber #51): a kör idejéből a batch-sor várakozása (`jelek.batch_varakozas_s`, a Nachtschicht fél áras Message
Batches útja, 180 s-os lekérdezéssel) nem munka: a „lassú” döntés a MUNKAIDŐT nézi (falióra − batch-várakozás,
`atlag_aktiv_ido_s`); a falióra-idő (`atlag_ido_s`) és a várakozás külön látszik. `HASZNALAT_BATCH_LEVONAS=ki` = a régi
mérés. E nélkül a `nachtschicht|level` 925 mp-es (szándékos) batch-köre minden héten „lassú” FEJLESZT-ötlet lett.
Modellhívás nincs: determinisztikus számolás (a házi elv: előbb adat → determinisztikus → AI).

MIT AD
------
  * `jelentes(napok=1|7, …)` → dict (a Hermes `generate` alakja, magyar kulcsokkal); `napi()`, `heti()`;
  * `szoveg(jelentes)` → rövid magyar összefoglaló (kabin, Telegram, a Kommandant napi sora);
  * `faber_hasznalat(napok=7, …)` → a Faber bemenete: `lassu`, `draga`, `sosem_hasznalt` (ESZKÖZ, nem skill), `hibas`,
    a mércével (milyen küszöbbel) — a `siabot_bekotes` hetente ebből ír FEJLESZT-ötletet (a lassú, drága, hibás
    tételből; a „sosem használt” nem megy a Fabernek);
  * `kassza_bontas(napok=30)` → a költés szereplőnként és modellenként (a Kassza „hol fogy” sora);
  * `pult_metrikak()` → a Bridge saját forgalma a Pult szerződésének alakjában (`forgalom`, `hibak`).
"""
from __future__ import annotations

import os
import time
from collections import Counter, defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

NAP = 86400.0
IDOZONA = ZoneInfo("Europe/Budapest")
#: a Hermes `_SKILL_TOOLS`-a és a Bridge eljárás-eszköze: ezek hívása skill-használat
SKILL_ESZKOZOK = frozenset({"skill_view", "skill_manage", "skills_list", "eljaras"})
#: a Faber-bemenet mércéje (a jelentésben is kimondva)
MERCE = {"min_hivas": 3, "lassu_kor_s": 60.0, "draga_kor_usd": 0.05, "hiba_arany": 0.3, "top": 5}


def batch_levonas() -> bool:
    """`HASZNALAT_BATCH_LEVONAS` — alapból BE (Faber #51): a „lassú” döntés a kör munkaidejét nézi (a batch-sor
    várakozása nélkül); `ki` = a régi mérés (falióra)."""
    return (os.environ.get("HASZNALAT_BATCH_LEVONAS") or "be").strip().lower() not in ("0", "ki", "off", "false", "nem")


def _batch_var(n) -> float:
    """A kör batch-sor várakozása másodpercben (`nyom.batch_varakozas`), 0 és a kör ideje közé szorítva."""
    try:
        v = float((n.jelek or {}).get("batch_varakozas_s") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0
    return min(max(0.0, v), max(0.0, float(n.ido_s or 0)))


def _nap(ts: float) -> str:
    return datetime.fromtimestamp(ts, IDOZONA).strftime("%Y-%m-%d")


def _p90(ertekek: list[float]) -> float:
    if not ertekek:
        return 0.0
    s = sorted(ertekek)
    return round(s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))], 2)


def _atlag(ertekek: list[float], jegy: int = 2) -> float:
    return round(sum(ertekek) / len(ertekek), jegy) if ertekek else 0.0


def ismert_eszkozok() -> list[str]:
    """A Feldwebel (és a Leutnant) ismert eszközei: a mag és minden kategória (statikus, hálózat nélkül)."""
    try:
        from feldwebel import eszkoz_ut
        nevek = list(eszkoz_ut.MAG)
        for v in eszkoz_ut.KATEGORIAK.values():
            nevek += list(v.get("eszkozok") or ())
        return list(dict.fromkeys(nevek))
    except Exception:  # noqa: BLE001
        return []


def _csalad(n) -> str:
    try:
        import nyom
        return nyom.cel_csalad(n.cel) or "?"
    except Exception:  # noqa: BLE001
        return (n.cel or "?").split("/")[0]


def osszesit(nyomok: list, *, ismert: list[str] | None = None) -> dict:
    """A nyomok összesítése (a Hermes InsightsEngine `_compute_*` lépései egyben). Üres listára `ures: True`."""
    if not nyomok:
        return {"ures": True, "attekintes": {}, "napi": {}, "szereplok": [], "modellek": [], "eszkozok": [],
                "eljarasok": {"osszesen": {"olvasas": 0, "mentes": 0, "kulonbozo": 0}, "lista": []},
                "osztalyok": [], "sosem_hasznalt": list(ismert or []), "jelek": {}}
    ido = [float(n.ido_s or 0) for n in nyomok]
    varas = [_batch_var(n) for n in nyomok]
    eszkozhivas = sum(len(n.eszkozok or []) for n in nyomok)
    eszkozhiba = sum(len(n.eszkoz_hibak or []) for n in nyomok)
    jelek = Counter()
    for n in nyomok:
        j = n.jelek or {}
        for k in ("ures", "hiany", "csonka", "tartalek", "korplafon", "gyanus_tartalom", "padlo", "hurokor"):
            if j.get(k):
                jelek[k] += 1
        if n.visszajelzes is not None:
            jelek["visszajelzes_jo" if n.visszajelzes > 0 else "visszajelzes_rossz" if n.visszajelzes < 0 else
                  "visszajelzes_semleges"] += 1
        if n.csak_claude:
            jelek["csak_claude"] += 1
    kezdetek = [n.kezdet for n in nyomok if n.kezdet]
    attekintes = {
        "korok": len(nyomok), "modellhivas": sum(int(n.hivasok or 0) for n in nyomok),
        "be_token": sum(int(n.be_token or 0) for n in nyomok), "ki_token": sum(int(n.ki_token or 0) for n in nyomok),
        "usd": round(sum(float(n.usd or 0) for n in nyomok), 4), "eszkozhivas": eszkozhivas,
        "eszkozhiba": eszkozhiba, "ido_s": round(sum(ido), 1), "atlag_ido_s": _atlag(ido), "p90_ido_s": _p90(ido),
        "atlag_usd": round(sum(float(n.usd or 0) for n in nyomok) / len(nyomok), 5),
        "tol": min(kezdetek) if kezdetek else None, "ig": max(kezdetek) if kezdetek else None,
        "batch_varakozas_s": round(sum(varas), 1), "batch_korok": sum(1 for v in varas if v > 0)}
    attekintes["osszes_token"] = attekintes["be_token"] + attekintes["ki_token"]

    napi: dict[str, dict] = defaultdict(lambda: {"korok": 0, "token": 0, "usd": 0.0, "eszkozhivas": 0})
    szereplo: dict[str, dict] = defaultdict(lambda: {"korok": 0, "token": 0, "usd": 0.0, "ido": []})
    modell: dict[str, dict] = defaultdict(lambda: {"korok": 0, "be_token": 0, "ki_token": 0, "usd": 0.0})
    osztaly: dict[str, dict] = defaultdict(lambda: {"korok": 0, "usd": 0.0, "ido": [], "aktiv": [], "varas": 0.0})
    eszk: dict[str, dict] = defaultdict(lambda: {"hivas": 0, "hiba": 0, "korok": 0, "kor_ido": [], "kor_aktiv": [],
                                                 "kor_usd": [],
                                                 "utolso": 0.0, "sajat_db": 0, "sajat_ido": 0.0, "gyorsitotar": 0,
                                                 "okok": Counter()})
    skill: dict[str, dict] = defaultdict(lambda: {"olvasas": 0, "mentes": 0, "utolso": 0.0})
    for n, var in zip(nyomok, varas):
        tok = int(n.be_token or 0) + int(n.ki_token or 0)
        aktiv = float(n.ido_s or 0) - var
        d = napi[_nap(n.kezdet)]
        d["korok"] += 1
        d["token"] += tok
        d["usd"] += float(n.usd or 0)
        d["eszkozhivas"] += len(n.eszkozok or [])
        s = szereplo[_csalad(n)]
        s["korok"] += 1
        s["token"] += tok
        s["usd"] += float(n.usd or 0)
        s["ido"].append(float(n.ido_s or 0))
        m = modell[n.modell or "?"]
        m["korok"] += 1
        m["be_token"] += int(n.be_token or 0)
        m["ki_token"] += int(n.ki_token or 0)
        m["usd"] += float(n.usd or 0)
        o = osztaly[n.osztaly or "?"]
        o["korok"] += 1
        o["usd"] += float(n.usd or 0)
        o["ido"].append(float(n.ido_s or 0))
        o["aktiv"].append(aktiv)
        o["varas"] += var
        hibak = Counter(n.eszkoz_hibak or [])
        for nev, db in Counter(n.eszkozok or []).items():
            e = eszk[nev]
            e["hivas"] += db
            e["hiba"] += min(db, hibak.get(nev, 0))
            e["korok"] += 1
            e["kor_ido"].append(float(n.ido_s or 0))
            e["kor_aktiv"].append(aktiv)
            e["kor_usd"].append(float(n.usd or 0))
            e["utolso"] = max(e["utolso"], float(n.kezdet or 0))
            if nev in SKILL_ESZKOZOK:
                skill[f"({nev})"]["olvasas"] += db
                skill[f"({nev})"]["utolso"] = max(skill[f"({nev})"]["utolso"], float(n.kezdet or 0))
        # 12-14 (Faber #47): az eszköz SAJÁT ideje, ahol a nyom méri (`nyom.eszkoz_ido`; ma a külső MCP-k)
        ei = (n.jelek or {}).get("eszkoz_ido")
        for nev, v in (ei.items() if isinstance(ei, dict) else ()):
            if nev in eszk and isinstance(v, (list, tuple)) and len(v) >= 3:
                eszk[nev]["sajat_db"] += int(v[0] or 0)
                eszk[nev]["sajat_ido"] += float(v[1] or 0)
                eszk[nev]["gyorsitotar"] += int(v[2] or 0)
        # 12-28 (Faber #59): a hiba szövege, ahol a nyom őrzi (`nyom.eszkoz_hiba_ok`; ma a Lexonomics)
        ho = (n.jelek or {}).get("eszkoz_hiba_ok")
        for nev, v in (ho.items() if isinstance(ho, dict) else ()):
            if nev in eszk and isinstance(v, (list, tuple)):
                eszk[nev]["okok"].update(str(x) for x in v)
        ej = (n.jelek or {}).get("eljaras")
        if isinstance(ej, dict):
            for nev in ej.get("olvas") or []:
                skill[str(nev)]["olvasas"] += 1
                skill[str(nev)]["utolso"] = max(skill[str(nev)]["utolso"], float(n.kezdet or 0))
            for nev in ej.get("ment") or []:
                skill[str(nev)]["mentes"] += 1
                skill[str(nev)]["utolso"] = max(skill[str(nev)]["utolso"], float(n.kezdet or 0))
    eszkozok = sorted(({"eszkoz": nev, "hivas": e["hivas"], "hiba": e["hiba"],
                        "hiba_arany": round(e["hiba"] / e["hivas"], 3) if e["hivas"] else 0.0, "korok": e["korok"],
                        "szazalek": round(100 * e["hivas"] / eszkozhivas, 1) if eszkozhivas else 0.0,
                        "kor_atlag_ido_s": _atlag(e["kor_ido"]), "kor_atlag_aktiv_ido_s": _atlag(e["kor_aktiv"]),
                        "kor_atlag_usd": _atlag(e["kor_usd"], 5),
                        "sajat_atlag_ido_s": round(e["sajat_ido"] / e["sajat_db"], 2) if e["sajat_db"] else None,
                        "gyorsitotar_talalat": e["gyorsitotar"],
                        "hiba_okok": [[ok, db] for ok, db in e["okok"].most_common(3)],
                        "utolso": e["utolso"]} for nev, e in eszk.items()),
                      key=lambda x: (x["hivas"], x["korok"]), reverse=True)
    lista = sorted(({"nev": k, **v, "osszes": v["olvasas"] + v["mentes"]} for k, v in skill.items()),
                   key=lambda x: (x["osszes"], x["utolso"]), reverse=True)
    return {
        "ures": False, "attekintes": attekintes,
        "napi": {k: {**v, "usd": round(v["usd"], 4)} for k, v in sorted(napi.items())},
        "szereplok": sorted(({"szereplo": k, "korok": v["korok"], "token": v["token"], "usd": round(v["usd"], 4),
                              "atlag_ido_s": _atlag(v["ido"])} for k, v in szereplo.items()),
                            key=lambda x: x["usd"], reverse=True),
        "modellek": sorted(({"modell": k, **{a: (round(b, 4) if a == "usd" else b) for a, b in v.items()}}
                            for k, v in modell.items()), key=lambda x: x["be_token"] + x["ki_token"], reverse=True),
        "osztalyok": sorted(({"osztaly": k, "korok": v["korok"], "usd": round(v["usd"], 4),
                              "atlag_usd": round(v["usd"] / v["korok"], 5), "atlag_ido_s": _atlag(v["ido"]),
                              "p90_ido_s": _p90(v["ido"]), "atlag_aktiv_ido_s": _atlag(v["aktiv"]),
                              "p90_aktiv_ido_s": _p90(v["aktiv"]),
                              "atlag_batch_varakozas_s": round(v["varas"] / v["korok"], 2)}
                             for k, v in osztaly.items()),
                            key=lambda x: x["usd"], reverse=True),
        "eszkozok": eszkozok,
        "eljarasok": {"osszesen": {"olvasas": sum(x["olvasas"] for x in lista), "mentes": sum(x["mentes"] for x in lista),
                                   "kulonbozo": len(lista)}, "lista": lista},
        "sosem_hasznalt": [n for n in (ismert or []) if n not in eszk],
        "jelek": dict(jelek),
    }


def _tar(tar):
    if tar is not None:
        return tar
    import nyom
    return nyom.nyomtar()


def jelentes(napok: float = 1, *, tar=None, most: float | None = None, ismert: list[str] | None = None) -> dict:
    """Az utolsó `napok` nap jelentése a kör-nyomokból. `tar` (teszt): a nyomtár; alapból a Bridge-é (Postgres, ha van)."""
    most = time.time() if most is None else most
    t = _tar(tar)
    nyomok = [n for n in t.listaz(tol=most - napok * NAP) if n.kezdet <= most]
    j = osszesit(nyomok, ismert=ismert if ismert is not None else ismert_eszkozok())
    j.update({"napok": napok, "most": most, "tar": "Postgres" if type(t).__name__.startswith("Pg") else "memória"})
    return j


def napi(**kw) -> dict:
    return jelentes(1, **kw)


def heti(**kw) -> dict:
    return jelentes(7, **kw)


def _szam(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


def szoveg(j: dict) -> str:
    """Rövid magyar összefoglaló (a Kommandantnak: számmal, forrással, kijelentő módban)."""
    cim = f"Használat, utolsó {j.get('napok', '?')} nap (forrás: a körök nyoma, {j.get('tar', '?')})"
    if j.get("ures"):
        return f"{cim}: nem volt kör."
    a = j["attekintes"]
    sorok = [f"{cim}:",
             f"- {a['korok']} kör, {a['modellhivas']} modellhívás, {_szam(a['osszes_token'])} token "
             f"(be {_szam(a['be_token'])}, ki {_szam(a['ki_token'])}), {a['usd']:.4f} USD; átlag {a['atlag_ido_s']} "
             f"mp/kör, a leglassabb tized {a['p90_ido_s']} mp fölött.",
             f"- Eszközhívás: {a['eszkozhivas']}, ebből hibás {a['eszkozhiba']}."]
    if a.get("batch_varakozas_s"):
        sorok.append(f"- A körök idejéből {a['batch_varakozas_s']:.0f} mp a batch-sor várakozása ({a['batch_korok']} "
                     f"körben; fél áras éjszakai út, szándékos), nem munka.")
    if j["szereplok"]:
        sorok.append("- Szereplők (USD): " + ", ".join(f"{s['szereplo']} {s['usd']:.4f} ({s['korok']} kör)"
                                                       for s in j["szereplok"][:5]))
    if j["eszkozok"]:
        sorok.append("- Leggyakoribb eszközök: " + ", ".join(f"{e['eszkoz']} {e['hivas']}×" for e in j["eszkozok"][:6]))
    e = j["eljarasok"]["osszesen"]
    if e["kulonbozo"]:
        sorok.append(f"- Eljárások (skillek): {e['kulonbozo']} különböző, {e['olvasas']} olvasás, {e['mentes']} mentés.")
    if j["sosem_hasznalt"]:
        sorok.append(f"- Nem használt eszköz az időszakban: {len(j['sosem_hasznalt'])} db (pl. "
                     f"{', '.join(j['sosem_hasznalt'][:5])}).")
    jel = j.get("jelek") or {}
    if jel.get("gyanus_tartalom") or jel.get("padlo"):
        sorok.append(f"- Biztonság: {jel.get('gyanus_tartalom', 0)} körben gyanús külső tartalom (megjelölve), "
                     f"{jel.get('padlo', 0)} körben padló-ítélet.")
    return "\n".join(sorok)


def faber_hasznalat(napok: float = 7, *, tar=None, most: float | None = None, ismert: list[str] | None = None,
                    merce: dict | None = None) -> dict:
    """A Faber („FEJLESZT” mód, #3383) bemenete: mi lassú, mi drága, mi sosem használt, mi hibás — a
    mércével együtt (mi a küszöb, és miből látszik majd, hogy a javítás segített). Modellt nem hív."""
    m = {**MERCE, **(merce or {})}
    j = jelentes(napok, tar=tar, most=most, ismert=ismert)
    eszk = j["eszkozok"]
    eleg = [e for e in eszk if e["hivas"] >= m["min_hivas"]]
    # Faber #51: a „lassú” a munkaidő (a batch-sor várakozása nélkül); ahol a kettő eltér, a falióra is látszik
    levon = batch_levonas()
    ek, ok, op = (("kor_atlag_aktiv_ido_s", "atlag_aktiv_ido_s", "p90_aktiv_ido_s") if levon
                  else ("kor_atlag_ido_s", "atlag_ido_s", "p90_ido_s"))
    lassu = sorted([{"mi": "eszkoz", "nev": e["eszkoz"], "kor_atlag_ido_s": e[ek], "hivas": e["hivas"],
                     **({"fal_atlag_ido_s": e["kor_atlag_ido_s"]} if e[ek] != e["kor_atlag_ido_s"] else {}),
                     **({"sajat_atlag_ido_s": e["sajat_atlag_ido_s"]} if e.get("sajat_atlag_ido_s") is not None else {})}
                    for e in eleg if e[ek] >= m["lassu_kor_s"]]
                   + [{"mi": "osztaly", "nev": o["osztaly"], "kor_atlag_ido_s": o[ok], "p90_ido_s": o[op],
                       "korok": o["korok"],
                       **({"fal_atlag_ido_s": o["atlag_ido_s"]} if o[ok] != o["atlag_ido_s"] else {})}
                      for o in j["osztalyok"] if o["korok"] >= m["min_hivas"] and o[ok] >= m["lassu_kor_s"]],
                   key=lambda x: x["kor_atlag_ido_s"], reverse=True)[: m["top"]]
    draga = sorted([{"mi": "osztaly", "nev": o["osztaly"], "usd": o["usd"], "atlag_usd": o["atlag_usd"],
                     "korok": o["korok"]} for o in j["osztalyok"] if o["atlag_usd"] >= m["draga_kor_usd"]]
                   + [{"mi": "eszkoz", "nev": e["eszkoz"], "kor_atlag_usd": e["kor_atlag_usd"], "hivas": e["hivas"]}
                      for e in eleg if e["kor_atlag_usd"] >= m["draga_kor_usd"]],
                   key=lambda x: x.get("usd", x.get("kor_atlag_usd", 0)), reverse=True)[: m["top"]]
    hibas = [{"nev": e["eszkoz"], "hiba": e["hiba"], "hivas": e["hivas"], "hiba_arany": e["hiba_arany"],
              **({"hiba_okok": e["hiba_okok"]} if e.get("hiba_okok") else {})}
             for e in eleg if e["hiba_arany"] >= m["hiba_arany"]][: m["top"]]
    return {
        "idoszak": {"napok": napok, "tol": j["attekintes"].get("tol"), "ig": j["attekintes"].get("ig"),
                    "korok": j["attekintes"].get("korok", 0), "forras": f"nyom ({j['tar']})"},
        "lassu": lassu, "draga": draga, "hibas": hibas, "sosem_hasznalt": j["sosem_hasznalt"],
        "eljarasok": j["eljarasok"]["lista"],
        "merce": {**m, "batch_varakozas_levonva": levon,
                  "megjegyzes": "a lassú eszköz a kör ideje, amelyben futott (eszközönkénti időt a nyom nem mér, "
                                "kivéve a külső MCP-ket: sajat_atlag_ido_s); "
                                + ("a kör idejéből a batch-sor várakozása levonva (fél áras éjszakai út, nem munka; "
                                   "a falióra: fal_atlag_ido_s); " if levon else "")
                                + "a javítás hatása ugyanezen a mércén, a következő időszakban látszik"},
    }


def kassza_bontas(napok: float = 30, *, tar=None, most: float | None = None) -> dict:
    """A Kassza „hol fogy” sora: a modellköltés szereplőnként és modellenként (a nyomban könyvelt USD)."""
    j = jelentes(napok, tar=tar, most=most, ismert=[])
    return {"napok": napok, "forras": f"nyom ({j['tar']})", "usd": j["attekintes"].get("usd", 0.0),
            "szereplok": [{"szereplo": s["szereplo"], "usd": s["usd"], "korok": s["korok"]} for s in j["szereplok"]],
            "modellek": [{"modell": m["modell"], "usd": m["usd"], "korok": m["korok"]} for m in j["modellek"]],
            "napi": {k: v["usd"] for k, v in j["napi"].items()}}


def pult_metrikak(*, tar=None, most: float | None = None) -> dict:
    """A Bridge saját forgalma a Pult termékszerződésének alakjában (`pult.py`): forgalom = körök, hibák = a körök,
    amelyekben eszközhiba, üres válasz vagy hiány volt. Ami nincs mérve, az `nem_mert` (nem 0)."""
    most = time.time() if most is None else most
    t = _tar(tar)
    nyomok = [n for n in t.listaz(tol=most - 7 * NAP) if n.kezdet <= most]

    def ablak(sorok, mp):
        return [n for n in sorok if n.kezdet >= most - mp]

    def hibas(n):
        j = n.jelek or {}
        return bool(n.eszkoz_hibak or j.get("ures") or j.get("hiany"))
    forras = f"nyom ({'Postgres' if type(t).__name__.startswith('Pg') else 'memória'})"
    return {"pult": 1, "termek": "bridge", "generalva": datetime.fromtimestamp(most, IDOZONA).isoformat(),
            "metrikak": {
                "forgalom": {"24h": len(ablak(nyomok, NAP)), "7d": len(nyomok), "osszes": None, "egyseg": "kör",
                             "forras": forras, "reszleges": False,
                             "bontas": {s: {"24h": sum(1 for n in ablak(nyomok, NAP) if _csalad(n) == s),
                                            "7d": sum(1 for n in nyomok if _csalad(n) == s)}
                                        for s in sorted({_csalad(n) for n in nyomok})}},
                "hibak": {"24h": sum(1 for n in ablak(nyomok, NAP) if hibas(n)), "7d": sum(1 for n in nyomok if hibas(n)),
                          "osszes": None, "egyseg": "kör", "forras": forras, "reszleges": False,
                          "megjegyzes": "eszközhiba, üres válasz vagy kimondott hiány a körben"}},
            "nem_mert": {"belepesek": "a Bridge-nek nincs saját belépés-számlálója",
                         "regisztraciok": "a Bridge-nek nincs regisztrációja",
                         "keresesek": "a keresőszavak nem kerülnek a nyomba (adatvédelem)"},
            "top_szavak": [], "top_szavak_kuszob": 3}
