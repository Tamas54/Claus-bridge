"""STUDIO-PARANCSOK ALAKJA (2026-12-14, Faber #46) — a `studio` eszköz parancslistája (`commands`) a helyes alakban megy
ki, és ha a Studio mégis visszadobja, a modell a hibával együtt a helyes példát is megkapja.

MIÉRT
-----
A használat-mérés (hasznalat.faber_hasznalat, 7 nap) szerint a `studio` eszköz hívásainak 80%-a hibás volt (8/10).
A nyomban látható eset (12-08, a Láncreakció-felkészítő köre) három egymás utáni `wordcraft`-bukás, mindhárom a
parancsok ALAKJA miatt, nem a Studio miatt:
  1. `{"command": "text.paragraphs", "paragraphs": [...]}` — a paraméter `params` nélkül, laposan
     → „text.paragraphs: … nothing to insert”;
  2. `{"text.paragraphs": {"paragraphs": [...]}}` — a parancs neve kulcsként → „Command id missing”;
  3. `{"id": "p1", …}` — az `id`-ben lépés-címke, nem parancsnév → „unknown command `p1`”.
A Studio (`app/tools/wordcraft.py` `_cmd_arg`, `app/tools/crafts.py` `split_command`) csak két alakot fogad:
`{"command" | "id": "<parancs.név>", "params": {...}}` vagy `"<parancs.név>={json}"`. A hiba után a Bridge eddig a
puszta JSON-sémát adta vissza (`commands: array`), abból a helyes alak nem derül ki — a modell harmadszor is mellényúlt.
A 12-08-i `studio_dokumentum` (8feff40) az ÚJ dokumentumot leveszi erről az útról; a meglévő fájl szerkesztése
(`wordcraft`), a kép (`photocraft`), a vektor (`vectorcraft`) és az `office` ugyanígy parancslistát kér.

HOGYAN
------
Előbb determinisztikus (a házi elv): a `kulso_mcp.hiv` a `studio` parancslistás eszközeinél (`PARANCSOS`) a kimenő
paramétert az `elokeszit()`-en át küldi. Ez csak a fenti félreérthetetlen alakokat írja át (a parancsnév pontozott,
pl. `text.insert`, `para.normal`); amit nem ért, változatlanul megy tovább, és a Studio hibája kimondva jön vissza.
A javítás a válaszban kimondva (`bridge_javitas`, ha a válasz JSON), és a naplóban. Bukáskor a `kiegeszit()` a hiba
mellé a helyes alakot és egy példát tesz (`helyes_alak`) — a hibát nem nyeli el, a `hiba` kulcs marad (a nyom és a
HOPSZ ugyanúgy hibának látja). Hálózat, modell, DB nincs; sosem dob.

MIT AD
------
  * `elokeszit(eszkoz, parameterek) -> (parameterek, javitasok)` — a kimenő paraméter a helyes alakban, és a lista,
    mit írt át (üres, ha semmit);
  * `kiegeszit(eszkoz, valasz, javitasok) -> str` — a Studio válasza a javítás jelével, bukáskor a helyes alakkal;
  * `normal_parancs(c) -> (c, javitas | None)` — egy parancs (a teszt és más hívó számára).
"""
from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger("studio_parancs")

#: a Studio parancslistát (`commands`) kérő eszközei — mind a `{"command", "params"}` alakot várja
PARANCSOS = frozenset({"wordcraft", "photocraft", "vectorcraft", "office"})
#: a parancsnév: pontozott azonosító (`text.insert`, `caret.docEnd`, `review.trackChanges`) — a lépés-címke (`p1`) nem
_PARANCSNEV = re.compile(r"^[A-Za-z][\w-]*(?:\.[\w-]+)+$")
#: a parancsnév szokásos félrecímkézései (a modell más API-kból hozza)
_NEV_KULCSOK = ("cmd", "name", "type", "op", "action")
#: a paraméterek szokásos félrecímkézései
_PARAM_KULCSOK = ("args", "arguments", "parameters")
#: a parancs saját, nem-paraméter kulcsai (laposan küldött paraméternél ezek nem mennek a `params`-ba)
_KERET_KULCSOK = frozenset({"command", "id", "params", *_NEV_KULCSOK, *_PARAM_KULCSOK})

HELYES_ALAK = ('commands: lista, elemenként {"command": "<parancs.név>", "params": {...}} (vagy "<parancs.név>={json}"). '
               'Példa: [{"command": "text.paragraphs", "params": {"paragraphs": ["első bekezdés", "második"]}}, '
               '{"command": "format.bold", "params": {"value": true}}]. A parancsnév pontozott (text.insert, para.normal); '
               'az "id" a parancsnév, nem lépés-címke. A parancsok listája: read="commands".')


def _nev_e(x) -> bool:
    return isinstance(x, str) and bool(_PARANCSNEV.match(x.strip()))


def _text_paragraphs(params: dict) -> tuple[dict, str | None]:
    """`text.paragraphs`: a `paragraphs` lista, a `text` szöveg — a felcserélt típust a helyére teszi."""
    p = dict(params)
    if isinstance(p.get("paragraphs"), str) and not p.get("text"):
        p["text"] = p.pop("paragraphs")
        return p, "text.paragraphs: a szöveges paragraphs → text"
    if isinstance(p.get("text"), list) and not p.get("paragraphs"):
        p["paragraphs"] = [str(x) for x in p.pop("text")]
        return p, "text.paragraphs: a listás text → paragraphs"
    return p, None


def normal_parancs(c):
    """Egy parancs a Studio alakjában. Vissza: (parancs, a javítás leírása vagy None). Amit nem ért, változatlan."""
    if not isinstance(c, dict):
        return c, None
    nev, honnan = None, None
    if _nev_e(c.get("command")) or (c.get("command") and not _nev_e(c.get("id"))):
        nev, honnan = c["command"], "command"
    elif _nev_e(c.get("id")):
        nev, honnan = c["id"], "id"
    else:
        for k in _NEV_KULCSOK:
            if _nev_e(c.get(k)):
                nev, honnan = c[k], k
                break
    params = c.get("params") if isinstance(c.get("params"), dict) else None
    if params is None:
        for k in _PARAM_KULCSOK:
            if isinstance(c.get(k), dict):
                params = c[k]
                break
    if nev is None:
        # a parancsnév kulcsként: {"text.paragraphs": {...}} (mellette esetleg lépés-címke: {"id": "p1", …})
        nevkulcsok = [k for k in c if k not in _KERET_KULCSOK and _nev_e(k)]
        if len(nevkulcsok) != 1:
            return c, None
        nev, honnan = nevkulcsok[0], "kulcs"
        ertek = c[nev]
        if isinstance(ertek, dict):
            params = ertek
        elif isinstance(ertek, list) and nev == "text.paragraphs":
            params = {"paragraphs": ertek}
        elif isinstance(ertek, str) and nev.startswith("text."):
            params = {"text": ertek}
        elif ertek is None or ertek is True or ertek == {}:
            params = {}
        else:
            return c, None
    if params is None:
        # laposan küldött paraméter: {"command": "text.insert", "text": "…"}
        params = {k: v for k, v in c.items() if k not in _KERET_KULCSOK and k != nev}
    jav = []
    if honnan not in ("command", "id"):                 # a pontozott `id` a Studio szerint is parancsnév: jó alak
        jav.append(f"{nev}: a parancsnév a(z) „{honnan}” helyett a command-ban")
    if not isinstance(c.get("params"), dict) and params:
        jav.append(f"{nev}: a paraméterek a params-ba")
    if nev == "text.paragraphs":
        params, j = _text_paragraphs(params)
        if j:
            jav.append(j)
    if not jav:
        return c, None
    uj = {"command": str(nev).strip(), **({"params": params} if params else {})}
    return uj, "; ".join(jav)


def elokeszit(eszkoz: str, parameterek) -> tuple[dict, list[str]]:
    """A kimenő paraméter a helyes parancsalakkal. Csak a `PARANCSOS` eszközöknél nyúl hozzá; sosem dob."""
    if eszkoz not in PARANCSOS or not isinstance(parameterek, dict) or "commands" not in parameterek:
        return parameterek, []
    try:
        cmds, jav = parameterek["commands"], []
        if isinstance(cmds, str):                       # a modell szövegként küldte a JSON-listát
            try:
                betoltve = json.loads(cmds)
            except ValueError:
                betoltve = None
            if isinstance(betoltve, (list, dict)):
                cmds = betoltve
                jav.append("commands: a szövegként küldött JSON → lista")
        if isinstance(cmds, dict):                      # egyetlen parancs lista nélkül
            cmds = [cmds]
            jav.append("commands: az egy parancs → lista")
        if not isinstance(cmds, list):
            return parameterek, []
        uj = []
        for c in cmds:
            c2, j = normal_parancs(c)
            uj.append(c2)
            if j:
                jav.append(j)
        if not jav:
            return parameterek, []
        logger.info("studio_parancs[%s]: %d javítás: %s", eszkoz, len(jav), "; ".join(jav)[:300])
        return {**parameterek, "commands": uj}, jav
    except Exception as e:  # noqa: BLE001 — a javító hibája ne vigye el a hívást: a nyers paraméter megy
        logger.warning("studio_parancs[%s]: %s", eszkoz, e)
        return parameterek, []


def kiegeszit(eszkoz: str, valasz: str, javitasok: list[str]) -> str:
    """A Studio válasza (a `kulso_mcp.nyers_hiv` szövege) a javítás jelével; bukáskor a helyes alakkal. Sosem dob."""
    if eszkoz not in PARANCSOS or not isinstance(valasz, str):
        return valasz
    if not javitasok and not valasz.lstrip().startswith('{"hiba"'):
        return valasz                                   # a jó válasz bájtra változatlan (a gépi hívók is olvassák)
    try:
        d = json.loads(valasz)
    except (ValueError, TypeError):
        return valasz
    if not isinstance(d, dict):
        return valasz
    try:
        if d.get("hiba"):
            d["helyes_alak"] = HELYES_ALAK
        if javitasok:
            d["bridge_javitas"] = javitasok[:10]
        return json.dumps(d, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning("studio_parancs.kiegeszit: %s", e)
        return valasz
