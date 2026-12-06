"""BELSŐ ESZKÖZ (2026-12-06, web-Claus #3883) — a Bridge MINDEN eszköze egy bejáraton: leltár, hívás, Faber-kártyák.

MIÉRT
-----
A Kommandant, 12-05, web-Clausnak: „Igen. Minden eszközt látnod kell.” A web-Claus a Bridge MCP-listáján 97 eszközt
látott, a belső (a Feldwebel saját és halasztott) eszközökből egyet sem: skill-tár, memória-mag, beszélgetés-kereső,
munkasor, Kassza, Irattár, Mérleg, Emberek, Fül, Pult, Ügyvivő, CégTár, család-használat… A kérése (#3883): (1)
LELTÁR — minden eszköz, egy sorban, ki hívhatja, a web-claus hívhatja-e; a darabszám egyezzen a belső nyilvántartással;
(2) KIVEZETÉS egy bejáraton (a `kulso_eszkoz` mintájára, hogy az MCP-lista ne nőjön húsz eszközzel); (3) a FABER
KÁRTYÁI olvasásra; (4) ami kifelé hat, az a web felől is csak tervezetig megy, a meglévő kapun át; (5) új eszköz =
új sor a leltárban, magától.

HOGYAN
------
* A leltár FUTÁS KÖZBEN áll össze a három nyilvántartásból, így az új eszköz magától benne van (5.):
    - az MCP-eszközök: a FastMCP regisztrációja (`mcp.list_tools()`);
    - a Feldwebel készlete: `responder._eszkozkeszlet()` — a mag, a betöltő és minden halasztott eszköz;
    - a külső szerverek: `kulso_mcp.SZERVEREK` (a `kulso_eszkoz` mögött);
  és összeveti a BIZALMI KAPU táblájával (`bizalom.ESZKOZ_OSZTALY`, „minden regisztrált eszköz egy sora”): a
  `nyilvantartas` mező megmondja, mi van a leltárban és nincs a táblában, és fordítva.
* A hívás a Feldwebel diszpécserén (`responder._execute_tool`) és a BIZALMI KAPUN megy, HÁTTÉRKÖRKÉNT, `web-claus`
  szereppel: az olvasás és a tervezet fut; az írás, küldés, fizetés, belépés, törlés, beállítás NEM — a kapu élesítéséig
  (`BIZALOM_MOD=el`) ez a Kommandant saját körének joga (4.). A modell Claude (a web-claus Claude): a csak-Claude
  eszközök (személyes adat) futnak, kínai modell ide nem jut.
* A Faber kártyái (`faber_kartyak`): a kabin ugyanazt a nézetét adja, a gomb kódja nélkül — a web-claus nem dönt.

KI HÍVHATJA: a Kommandant saját példányai (core), a zárt MCP-ajtón át (`api_kapu.mcp_zarva`), mint a `kulso_eszkoz`.
"""
from __future__ import annotations

import json
import logging

logger = logging.getLogger("belso_eszkoz")

SZEREP = "web-claus"
MODELL = "claude-opus-5-5"          # a web-claus Claude: a csak-Claude eszközök (személyes adat) neki futnak
LEIRAS_MAX = 160
#: Ezek a bejárat saját műveletei (nem eszközök).
SAJAT = ("leltar", "sugo", "faber_kartyak")


def _egy_sor(s: str) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= LEIRAS_MAX else s[:LEIRAS_MAX - 1] + "…"


def _fv(t: dict) -> dict:
    """Az eszköz-definíció függvény-része (OpenAI-alak: `function`; Anthropic-alak: maga)."""
    return t.get("function") if isinstance(t.get("function"), dict) else t


async def mcp_eszkozok(mcp) -> list[dict]:
    try:
        lista = await mcp.list_tools()
    except Exception as e:  # noqa: BLE001
        logger.warning("belso_eszkoz: az MCP-lista nem olvasható: %s", e)
        return []
    return [{"nev": t.name, "leiras": _egy_sor((t.description or "").strip().split("\n\n")[0])} for t in lista]


async def feldwebel_eszkozok() -> list[dict]:
    from feldwebel import responder
    from feldwebel import eszkoz_ut
    kat = {}
    for k, v in {**eszkoz_ut.KATEGORIAK, **eszkoz_ut.REJTETT_KATEGORIAK}.items():
        for n in v.get("eszkozok", ()):
            kat.setdefault(n, k)
    ki = []
    for t in await responder._eszkozkeszlet():
        f = _fv(t)
        nev = f.get("name")
        if not nev or nev == eszkoz_ut.BETOLTO_NEV:
            continue
        ki.append({"nev": nev, "leiras": _egy_sor(f.get("description")), "kategoria": kat.get(nev, ""),
                   "halasztott": bool(t.get("defer_loading")), "sema": f.get("parameters") or f.get("input_schema")})
    return ki


def kulso_szerverek() -> list[dict]:
    import kulso_mcp
    return [{"nev": n, "leiras": _egy_sor((s or {}).get("leiras") if isinstance(s, dict) else "")}
            for n, s in kulso_mcp.SZERVEREK.items()]


def web_claus_hivhatja(nev: str, hol: str) -> tuple[bool, str]:
    """(hívhatja-e a web-claus, hogyan / miért nem)."""
    import bizalom
    if hol == "mcp":
        return True, "közvetlenül (MCP-eszköz)"
    if hol == "kulso":
        return True, f"kulso_eszkoz(szerver=\"{nev}\")"
    o = bizalom.osztaly(nev, {})
    if o in bizalom.FUTO_OSZTALY:
        return True, f"belso_eszkoz(eszkoz=\"{nev}\") — {bizalom.OSZTALY_NEV.get(o, o)}"
    from feldwebel import responder
    if nev in responder.BELSO_MUNKAADAS:      # háttérkörben is fut: a belső munkaadás (a Kommandant „szabad delegálás”-a)
        mezo = "tipus" if nev == "faber" else "muvelet"
        return True, (f"részben: belso_eszkoz(eszkoz=\"{nev}\"), {mezo} = "
                      + " | ".join(responder.BELSO_MUNKAADAS[nev]) + " — a többi művelete a kapu élesítéséig nem")
    return False, (f"{bizalom.OSZTALY_NEV.get(o, o)}: a kapu élesítéséig (BIZALOM_MOD=el) csak a Kommandant saját "
                   "körében fut — a web-claus felől tervezetet kérj, vagy a Feldwebelt")


async def leltar(mcp) -> dict:
    import bizalom
    mcp_l, fw_l, ku_l = await mcp_eszkozok(mcp), await feldwebel_eszkozok(), kulso_szerverek()
    sorok, latott = [], set()
    for t in mcp_l:
        ok, hogyan = web_claus_hivhatja(t["nev"], "mcp")
        sorok.append({"nev": t["nev"], "leiras": t["leiras"], "hol": "mcp",
                      "hivhatja": "a Kommandant példányai (core); a család a saját profilja szerint",
                      "web_claus": ok, "hogyan": hogyan})
        latott.add(t["nev"])
    for t in ku_l:                         # a Feldwebel készletében is ott vannak (szerverenként egy eszköz): egy sor
        ok, hogyan = web_claus_hivhatja(t["nev"], "kulso")
        sorok.append({"nev": t["nev"], "leiras": t["leiras"], "hol": "kulso",
                      "hivhatja": "a Kommandant példányai (core); a Feldwebel is", "web_claus": ok, "hogyan": hogyan})
        latott.add(t["nev"])
    for t in fw_l:
        if t["nev"] in latott:             # ugyanaz az eszköz több helyen: egy sor (az MCP-é / a külső szerveré)
            continue
        ok, hogyan = web_claus_hivhatja(t["nev"], "feldwebel")
        sorok.append({"nev": t["nev"], "leiras": t["leiras"], "hol": "feldwebel", "kategoria": t["kategoria"],
                      "hivhatja": "Feldwebel, Leutnant; web-claus a belso_eszkoz-on át", "web_claus": ok,
                      "hogyan": hogyan})
        latott.add(t["nev"])
    nevek = {s["nev"] for s in sorok}
    import kulso_mcp
    tabla = set(bizalom.ESZKOZ_OSZTALY) | set(bizalom._ARG_FUGGO) | set(kulso_mcp.SZERVEREK)
    return {
        "darab": len(sorok),
        "helyenkent": {h: sum(1 for s in sorok if s["hol"] == h) for h in ("mcp", "feldwebel", "kulso")},
        "web_claus_hivhatja": sum(1 for s in sorok if s["web_claus"]),
        "nyilvantartas": {
            "bizalmi_tabla": len(tabla),        # az osztály-tábla + az argumentumtól függők + a külső szerverek
            "leltarban_de_a_tablaban_nincs": sorted(nevek - tabla),
            "tablaban_de_most_nem_el": sorted(tabla - nevek),
            "megjegyzes": ("A bizalmi tábla (bizalom.ESZKOZ_OSZTALY) a Nachtschicht, a futár és a feladat-ügynök "
                           "eszközeit is tartja; ami ott van, de most nem él, az kapcsolóhoz vagy Claude-elsődlegességhez "
                           "kötött, vagy más ügynöké. A táblában nem szereplő eszköz osztálya „írás” (tiltott)."),
        },
        "eszkozok": sorok,
        "hasznalat": ("belso_eszkoz(eszkoz=\"<név>\", parameterek={…}) hív; belso_eszkoz(eszkoz=\"sugo\", "
                      "parameterek={\"nev\": \"<név>\"}) a sémát adja; belso_eszkoz(eszkoz=\"faber_kartyak\") a Faber "
                      "kérelmei."),
    }


async def sugo(nev: str) -> dict:
    for t in await feldwebel_eszkozok():
        if t["nev"] == nev:
            ok, hogyan = web_claus_hivhatja(nev, "feldwebel")
            return {"nev": nev, "leiras": t["leiras"], "kategoria": t["kategoria"], "sema": t["sema"],
                    "web_claus": ok, "hogyan": hogyan}
    return {"hiba": f"nincs ilyen belső eszköz: {nev!r} — a leltárban nézd meg (belso_eszkoz(eszkoz=\"leltar\"))"}


def faber_kartyak(get_db, bot_token: str, limit: int = 40) -> dict:
    import faber_relay
    import ui_kabin
    conn = get_db()
    try:
        k = ui_kabin.faber_kartyak(conn, faber_relay.kulcs(bot_token))
    finally:
        conn.close()
    return {"darab": len(k), "kartyak": [ui_kabin._kartya_kifele(c) for c in k[:limit]],
            "megjegyzes": "Olvasásra. A döntés (Mehet / Mégse) a Kommandanté: a kabinban vagy a Telegramon."}


async def hiv(nev: str, parameterek: dict | None) -> str:
    """Egy belső eszköz hívása a Feldwebel diszpécserén és a bizalmi kapun, háttérkörként, `web-claus` szereppel."""
    from feldwebel import get_ctx
    from feldwebel import responder
    elerheto = {t["nev"] for t in await feldwebel_eszkozok()}
    if nev not in elerheto:
        return json.dumps({"hiba": f"nincs ilyen belső eszköz: {nev!r}",
                           "tipp": "belso_eszkoz(eszkoz=\"leltar\") — ha MCP-eszköz, közvetlenül hívd"},
                          ensure_ascii=False)
    kor = {"hatter": True, "szerep": SZEREP, "chat_id": None, "text": ""}
    logger.info("belso_eszkoz: web-claus → %s", nev)
    return await responder._execute_tool(nev, parameterek if isinstance(parameterek, dict) else {}, get_ctx(), kor,
                                         modell=MODELL)
