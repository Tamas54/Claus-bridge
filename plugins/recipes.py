"""
Recipe/Workflow Layer Plugin — Operation Zahnrad Phase 2
Deklarativ workflow leirasok SQLite-ban. Az agentek is letrehozhatnak recipe-ket.
A rendszer deploy nelkul tanul uj kepessegeket.
"""

import json
import logging
import os
from datetime import datetime, timezone

# S-002 — a `required_tools` fail-closed ellenőrzése. Lásd recipe_health.py.
import recipe_health

logger = logging.getLogger("plugins.recipes")

__plugin_meta__ = {
    "name": "recipes",
    "version": "1.0.0",
    "description": "Recipe/Workflow rendszer -- deklarativ workflow-k letrehozasa, listazasa, vegrehajtasa",
}

# SQL for table creation
_INIT_SQL = """
CREATE TABLE IF NOT EXISTS pyramid_recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    description TEXT,
    required_tools TEXT DEFAULT '[]',
    prompt_template TEXT NOT NULL,
    created_by TEXT DEFAULT 'kommandant',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    enabled BOOLEAN DEFAULT 1,
    cron_schedule TEXT DEFAULT NULL,
    cron_model TEXT DEFAULT 'glm5',
    cron_enabled BOOLEAN DEFAULT 0,
    cron_delivery TEXT DEFAULT 'both',
    cron_last_run TIMESTAMP DEFAULT NULL,
    cron_deep_research INTEGER DEFAULT 0,
    cron_deep_thinking INTEGER DEFAULT 0,
    vertical TEXT DEFAULT NULL,
    vertical_command TEXT DEFAULT NULL
);
"""

_MIGRATE_SQL = """
ALTER TABLE pyramid_recipes ADD COLUMN cron_schedule TEXT DEFAULT NULL;
ALTER TABLE pyramid_recipes ADD COLUMN cron_model TEXT DEFAULT 'glm5';
ALTER TABLE pyramid_recipes ADD COLUMN cron_enabled BOOLEAN DEFAULT 0;
ALTER TABLE pyramid_recipes ADD COLUMN cron_delivery TEXT DEFAULT 'both';
ALTER TABLE pyramid_recipes ADD COLUMN cron_last_run TIMESTAMP DEFAULT NULL;
ALTER TABLE pyramid_recipes ADD COLUMN cron_deep_research INTEGER DEFAULT 0;
ALTER TABLE pyramid_recipes ADD COLUMN cron_deep_thinking INTEGER DEFAULT 0;
ALTER TABLE pyramid_recipes ADD COLUMN vertical TEXT DEFAULT NULL;
ALTER TABLE pyramid_recipes ADD COLUMN vertical_command TEXT DEFAULT NULL;
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# KI NYULHAT A RECEPTEKHEZ (2026-08-29)
# ============================================================
# A HIBA, AMIT EZ ZAR
# -------------------
# A `create/update/delete/execute_recipe` toolokon EGYETLEN jogosultsagi
# ellenorzes sem volt. Nem tiltas volt, hanem HIANY: a `_enforce()` a
# `server.py`-ban 34 helyen fut, de a recipe-plugin `deps` dictjeben nem
# volt semmilyen permission-hivhato, tehat a plugin nem is TUDTA meghivni.
#
# Kozben a `/mcp` vegpont hitelesitetlen (`FastMCP("Claus Bridge")`, semmi
# auth), a `/mcp/{xx}-{token}` ut pedig a `force_caller()`-rel `caller`+`auth`
# kwargot injektal MINDEN toolba — amit a FastMCP 3.2.4 pydantic-validacioja
# elutasit annal a toolnal, amelyik nem deklaralja oket (MERVE). Vagyis ez a
# negy tool ma KIZAROLAG a hitelesitetlen `/mcp` uton erheto el.
# A `caller: str = ""` + `auth: str = ""` parameterek hozzaadasa ezert nem
# szigoritas, hanem az elso alkalom, hogy a TOKENES ut egyaltalan mukodik.
#
# HAROM SZINT, SZANDEKOSAN NEM EGY
# --------------------------------
#  1. `_enforce(caller, verb)` mind a negy igen — pontosan az a hivas, ami a
#     server.py 34 helyen all. Nincs masodik mechanizmus.
#  2. ANONIM HIVO: az `execute_recipe` (es a `list_recipes`) atengedi, a
#     harom IRO ige NEM. Indok lent, `_gate()`.
#  3. TOKENES UT: csak a cron BEKAPCSOLASA. Az az egyetlen muvelet, ami utan
#     soha tobbe nincs ember a hurokban — a `caller` viszont szabad szoveg a
#     nyilt `/mcp`-n, tehat onmagaban nem bizonyit semmit (ugyanaz az ervelés,
#     mint az `oversight_open`-nel a server.py-ban).

#: „Nincs azonossag" ket irasmodja. Az `execute_recipe` a `caller`
#: alapertelmezeset `"unknown"`-nak deklaralja, a tobbi harom eddig sehogy —
#: mindketto ugyanazt jelenti: a hivo nem mondta meg, ki o.
ANONYMOUS_CALLERS = ("", "unknown")


def _is_anonymous(caller) -> bool:
    return str(caller or "").strip().lower() in ANONYMOUS_CALLERS


def _denied(reason_code: str, message: str, **extra) -> str:
    """A tiltas alakja megegyezik a `_enforce()`-eval: {error, status:denied}.

    A `reason_code` a tobblet — gepi ok, nem szabad szoveg (S-002 doktrina).
    """
    out = {"error": message, "status": "denied", "reason_code": reason_code}
    out.update(extra)
    return json.dumps(out, ensure_ascii=False)


def _cron_token_required() -> bool:
    """A cron-bekapcsolashoz kell-e a tokenes ut. Alapbol IGEN.

    Veszkapcsolo: `BRIDGE_RECIPE_CRON_REQUIRE_TOKEN=off` — a Railway env-jet
    csak a Kommandant irja, tehat ez operator-vezerelt, nem tamado-vezerelt.
    „Off" eseten is marad a 2. szint: NEVESITETT, profilban engedett hivo
    kell. Anonim utemezes SEMMILYEN beallitassal nem lehetseges.
    """
    return (os.environ.get("BRIDGE_RECIPE_CRON_REQUIRE_TOKEN", "on")
            .strip().lower() not in ("0", "off", "false", "no"))


# ============================================================
# MENETREND-IRAS — EGY MOTOR MINDEN FELULETNEK
# ============================================================
#
# MIERT (2026-08-30): a menetrend-irasnak KET implementacioja volt. Az
# `update_recipe` (ez a fajl) validalt es kapuzott; a Feldwebel sajat
# `schedule_recipe` aga viszont KOZVETLENUL irt a DB-be, egyetlen
# `len(parts) != 5` ellenorzessel. A Kommandant Telegramon utemez — vagyis
# eppen az orizetlen agat hasznalta.
#
# Ezen az uton veszett el a reggeli hirbrief 2026-04-10-en: ket utemezes
# ugyanarra a receptre, a masodik nema modon felulirta az elsot, es a valasz
# mindketszer ugyanazt a sikert jelentette. A `cron_schedule` EGYETLEN oszlop:
# egy recept egy idopontban fut.
#
# Innentol mindket felulet ITT megy at. A jogosultsagi kapu marad a hivo
# oldalan (mas a chat es mas a nyilt /mcp fenyegetes-modellje) — de a
# VALIDACIO es a CSERE KIMONDASA kozos.

def schedule_change_note(name: str, prev: str | None, new: str | None) -> dict:
    """{replaced_schedule, message} ha a menetrend valtozott, kulonben {}.

    EGY GAZDA: ezt a szoveget ket felulet hasznalja (a Feldwebel Telegramon es
    az MCP-oldali `update_recipe`). Ket peldany ket kulon megfogalmazassa valna,
    es a Kommandant ket helyen mast olvasna ugyanarrol a muveletrol.
    """
    if prev == new or (not prev and not new):
        return {}
    if prev and not new:
        return {
            "replaced_schedule": {"from": prev, "to": None},
            "message": (f"Az utemezes TOROLVE: a(z) '{name}' korabbi `{prev}` "
                        f"menetrendje megszunt. A recept kezzel tovabbra is "
                        f"futtathato."),
        }
    if prev and new:
        return {
            "replaced_schedule": {"from": prev, "to": new},
            "message": (
                f"FIGYELEM — CSERE, NEM BOVITES: a(z) '{name}' korabbi `{prev}` "
                f"menetrendje MEGSZUNT, helyette `{new}` fut. Egy recepthez EGY "
                f"utemezes tartozik. Ha KET idopontban is kell futnia, MASODIK "
                f"RECEPT kell — ugyanarra a receptre a masodik utemezes torli az "
                f"elsot."),
        }
    return {}   # nem volt korabbi menetrend: ez az ELSO utemezes, nem csere


def apply_schedule(conn, name: str, schedule: str, *, model: str = "",
                   delivery: str = "") -> dict:
    """A menetrend beirasa egy receptre. A hivo tranzakciojaban fut.

    Visszaad egy valasz-dictet. Ha volt korabbi, ELTERO menetrend, a valasz
    `replaced_schedule` + `message` mezoben KIMONDJA, hogy cserelt — soha nem
    hallgatja el, hogy valami megszunt.
    """
    row = conn.execute(
        "SELECT cron_schedule FROM pyramid_recipes WHERE name = ?", (name,)).fetchone()
    if row is None:
        return {"error": f"Recipe '{name}' nem talalhato."}
    prev = row["cron_schedule"] if not isinstance(row, tuple) else row[0]

    if (schedule or "").strip().lower() in ("off", "none", ""):
        conn.execute("UPDATE pyramid_recipes SET cron_schedule = NULL, "
                     "cron_enabled = 0, updated_at = ? WHERE name = ?", (_now(), name))
        out = {"status": "disabled", "name": name, "cron_schedule": None}
        note = schedule_change_note(name, prev, None)
        if note:
            out.update(note)
            logger.warning("Recipe %s: cron_schedule TOROLVE (volt: %s)", name, prev)
        return out

    ok, err = validate_cron_schedule(schedule)
    if not ok:
        logger.warning("Recipe %s: cron_schedule elutasitva (%r): %s", name, schedule, err)
        return {"error": err, "status": "rejected", "reason_code": "invalid_cron_schedule"}

    new = schedule.strip()
    sets = ["cron_schedule = ?", "cron_enabled = 1", "updated_at = ?"]
    params: list = [new, _now()]
    if model:
        sets.insert(1, "cron_model = ?")
        params.insert(1, model)
    if delivery:
        sets.insert(1, "cron_delivery = ?")
        params.insert(1, delivery)
    params.append(name)
    conn.execute(f"UPDATE pyramid_recipes SET {', '.join(sets)} WHERE name = ?", params)

    out = {"status": "scheduled", "name": name, "cron_schedule": new}
    if model:
        out["model"] = model
    note = schedule_change_note(name, prev, new)
    if note:
        out.update(note)
        logger.warning("Recipe %s: cron_schedule CSERE %s -> %s", name, prev, new)
    else:
        out["message"] = f"'{name}' utemezve: {new}."
    return out


def _gate(deps, verb: str, caller: str, auth: str, *,
          mutating: bool, require_token: bool = False) -> str | None:
    """None = mehet. Kulonben a tiltas JSON-je (ugyanaz az alak, mint `_enforce`)."""
    enforce = deps.get("enforce_func")

    # ── 1. Maga a kapu megvan-e? ────────────────────────────────────────
    # A hianyzo huzalozas az IRO igeknel tiltas, nem elnezes: ez az egyetlen
    # ok, amiert a lyuk letezett, es egy nema visszaeses pont ugyanigy nezne
    # ki. Az `execute_recipe` viszont atmegy — ott a huzalozatlan allapot ma
    # is a normalis (a ket meglevo teszt-fajl igy hivja), es a rontas
    # nagysagrenddel kisebb: mar bent levo, egyszer jovahagyott promptot
    # futtat, uj utasitast nem tud beirni.
    if not callable(enforce):
        if mutating:
            logger.error("Recipe %s DENIED: a permission-reteg nincs behuzalozva "
                         "(deps['enforce_func'] hianyzik)", verb)
            return _denied(
                "permission_layer_unwired",
                f"ZUGANG VERWEIGERT: {verb} — a jogosultsagi reteg nincs "
                "behuzalozva (deps['enforce_func']). Iro muvelet nem futhat "
                "ellenorizetlenul.")
        logger.warning("Recipe %s: nincs enforce_func a deps-ben — atengedve", verb)
        return None

    # ── 2. Anonim hivo ──────────────────────────────────────────────────
    # A `_enforce()` az ures callert ATENGEDI, es ezt SZANDEKOSAN NEM
    # valtoztatjuk meg globalisan: a 34 hivohelybol 25-nek `caller: str = ""`
    # az alapertelmezese, es az asztali hej (openmausbot/server/bridge.ts)
    # MERTEN `caller` NELKUL hivja mind a 47 olvaso toolt. Globalis zaras =
    # az egesz integracio elesik.
    # Az IRO igeknel viszont nincs olyan jogos hivo, akinek ne lenne neve:
    # itt az „ismeretlen" pontosan a tamado allapota.
    if _is_anonymous(caller):
        if mutating:
            logger.error("Recipe %s DENIED: anonim hivo", verb)
            return _denied(
                "anonymous_caller",
                f"ZUGANG VERWEIGERT: {verb} nevesitett hivot kovetel. "
                "Add meg a `caller`-t (regisztralt instance vagy core), vagy "
                "hivd a tokenes uton (/mcp/km-{token}), ami magatol beirja.",
                caller=str(caller or ""))
        return None

    # ── 3. A MEGLEVO profil-reteg ───────────────────────────────────────
    denied = enforce(caller, verb)
    if denied:
        logger.warning("Recipe %s DENIED profillal: caller=%s", verb, caller)
        return denied

    # ── 4. Tokenes ut — csak a cron bekapcsolasara ──────────────────────
    if require_token and _cron_token_required():
        authed = deps.get("authenticated_func")
        if not callable(authed):
            logger.error("Recipe %s DENIED: nincs authenticated_func a deps-ben", verb)
            return _denied(
                "permission_layer_unwired",
                f"ZUGANG VERWEIGERT: {verb} — a hitelesites-ellenorzo nincs "
                "behuzalozva (deps['authenticated_func']).")
        if not authed({"auth": auth}):
            logger.error("Recipe %s DENIED: cron-bekapcsolas token nelkul "
                         "(caller=%s)", verb, caller)
            return _denied(
                "token_path_required",
                "ZUGANG VERWEIGERT: cron-utemezes bekapcsolasahoz a TOKENES ut "
                "kell (/mcp/km-{token}). A `caller` a nyilt /mcp vegponton "
                "szabad szoveg — egy utemezett prompt viszont ember nelkul fut "
                "tovabb, hataridő nelkul. A cron KIKAPCSOLASA "
                "(cron_enabled=False / cron_schedule='none') nem igenyel tokent.",
                caller=caller)

    return None


# ============================================================
# CRON-KIFEJEZES: SZINTAXIS + GYAKORISAGI KORLAT
# ============================================================
# Az eddigi ellenorzes annyi volt, hogy „ot mezo". Ket kovetkezmenye volt:
#
#  1. `*/5 * * * *` atment, de a `server._cron_matches` a step-szintaxist nem
#     ismeri: `int("*/5")` → ValueError, ami a `_cron_loop` KOZOS try-agan
#     landolt. EGY ilyen sor MINDEN utemezett recipe-t megallitott, percenkent,
#     csendben. (A matcher azota nem dob — ez itt a beiras oldali fek.)
#  2. `* * * * *` egy dragan futo prompton napi 1440 agent-futas.

#: (lo, hi) mezonkent, a `_cron_matches` szemantikaja szerint.
CRON_FIELD_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
CRON_FIELD_NAMES = ("perc", "ora", "nap", "honap", "hetnap")

#: Ket egymast koveto futas kozott megkovetelt legkisebb tavolsag, percben.
DEFAULT_CRON_MIN_INTERVAL_MIN = 15


def cron_min_interval_min() -> int:
    try:
        return max(1, int(os.environ.get("BRIDGE_RECIPE_CRON_MIN_INTERVAL_MIN",
                                         DEFAULT_CRON_MIN_INTERVAL_MIN)))
    except (TypeError, ValueError):
        return DEFAULT_CRON_MIN_INTERVAL_MIN


def _cron_field_values(field: str, lo: int, hi: int):
    """A mezore illeszkedo ertekek halmaza, vagy None ha a mezo ervenytelen.

    PONTOSAN azt a nyelvtant fogadja el, amit a `server._cron_matches` KI TUD
    ertekelni — beleertve a furcsasagait is. Pl. a `1-3,5` azert ervenytelen,
    mert a matcher eloszor a `-`-t nezi, es `int("3,5")`-ot probalna.
    """
    field = (field or "").strip()
    if field == "*":
        return set(range(lo, hi + 1))
    if "-" in field:
        a, _, b = field.partition("-")
        if not (a.isdigit() and b.isdigit()):
            return None
        a, b = int(a), int(b)
        if not (lo <= a <= hi and lo <= b <= hi and a <= b):
            return None
        return set(range(a, b + 1))
    out = set()
    for piece in field.split(","):
        piece = piece.strip()
        if not piece.isdigit():
            return None
        v = int(piece)
        if not (lo <= v <= hi):
            return None
        out.add(v)
    return out or None


def _min_gap_minutes(minutes: set, hours: set) -> int:
    """A ket legkozelebbi futas kozti perc egy napon belul.

    A nap/honap/hetnap mezoket SZANDEKOSAN figyelmen kivul hagyja: azok csak
    RITKITANAK (egesz napokat vesznek ki), a napon beluli legkisebb tavolsagot
    nem csokkentik. Amit igy szamolunk, az tehat also becsles — a korlat a
    biztonsagos iranyba teved.
    """
    fires = sorted(h * 60 + m for h in hours for m in minutes)
    if len(fires) < 2:
        return 24 * 60
    gaps = [b - a for a, b in zip(fires, fires[1:])]
    gaps.append(fires[0] + 24 * 60 - fires[-1])  # atfordulas ejfelen
    return min(gaps)


def validate_cron_schedule(schedule: str):
    """(ok: bool, hibauzenet: str). Ures hibauzenet, ha ok."""
    parts = (schedule or "").strip().split()
    if len(parts) != 5:
        return False, ("cron_schedule: 5 mezo kell (perc ora nap honap hetnap), "
                       "pl. '0 7 * * *'")

    values = []
    for field, (lo, hi), fname in zip(parts, CRON_FIELD_BOUNDS, CRON_FIELD_NAMES):
        vals = _cron_field_values(field, lo, hi)
        if vals is None:
            return False, (
                f"cron_schedule: a(z) '{fname}' mezo ervenytelen: {field!r}. "
                f"Megengedett: '*', szam ({lo}-{hi}), tartomany ('{lo}-{hi}') "
                f"vagy lista ('{lo},{hi}'). A lepes-szintaxist (pl. '*/15') ez a "
                "cron-motor NEM ismeri — ird ki felsorolassal ('0,15,30,45').")
        values.append(vals)

    floor = cron_min_interval_min()
    gap = _min_gap_minutes(values[0], values[1])
    if gap < floor:
        return False, (
            f"cron_schedule: ez a kifejezes {gap} percenkent futna, a "
            f"megengedett legsurubb {floor} perc. Egy utemezett recipe minden "
            "futasa agent-hivas (penz + kvota), es ember nelkul fut tovabb. "
            "Allitsd ritkabbra, vagy emeld a "
            "BRIDGE_RECIPE_CRON_MIN_INTERVAL_MIN kuszobot.")

    return True, ""


# ============================================================
# S-002 (2. fel) — A HIBAS FUTAS NEM "EXECUTED"
# ============================================================
# A `pyramid.task_dispatcher` mar ma is TIPIZALT hibat ad vissza
# (`unhandled_tool_call`), de a poller eddig csak a `content`-et olvasta, es
# minden befejezett taskra "executed"-et mondott — akkor is, ha az egyetlen
# kimenet egy "ERROR: UnhandledToolCall..." szoveg volt. A nema siker nem
# tunt el, csak feljebb koltozott egy reteggel.

#: Tipizalatlan, de bizonyitottan hibas tartalom-kezdetek (a regi, oszlop
#: nelkuli sorokra is mukodik).
ERROR_CONTENT_PREFIXES = ("ERROR:", "TIMEOUT", "(no response)")


def _row_get(row, key, default=""):
    """sqlite3.Row / dict egysegesen."""
    try:
        if hasattr(row, "keys"):
            return row[key] if key in row.keys() else default
        return row.get(key, default)
    except Exception:  # noqa: BLE001
        return default


def row_error_code(row) -> str:
    """Egy ai_task_results sor tipizalt hibakodja; "" ha ertekelheto eredmeny."""
    code = (_row_get(row, "error_code", "") or "").strip()
    if code:
        return code
    content = (_row_get(row, "content", "") or "").strip()
    if not content:
        return "empty_response"
    if content.startswith(ERROR_CONTENT_PREFIXES):
        return "error_response"
    return ""


def failed_agents(rows) -> dict:
    """{agent: hibakod} a hibas sorokra. Ures dict = minden sor ertekelheto."""
    out = {}
    for r in rows or []:
        code = row_error_code(r)
        if code:
            out[_row_get(r, "agent", "?")] = code
    return out


def _select_with_error_code(conn, sql_with, sql_without, params):
    """Ugyanaz a lekerdezes az `error_code` oszloppal, es nelkule.

    A migralatlan (regi) DB-n a nevesitett oszlop OperationalError-t dobna —
    az olvaso sosem torhet el emiatt.
    """
    try:
        return conn.execute(sql_with, params).fetchall()
    except Exception as e:  # noqa: BLE001 — sqlite3.OperationalError: no such column
        logger.debug("error_code column unavailable (%s) — legacy query", e)
        return conn.execute(sql_without, params).fetchall()


def _task_status(conn, task_id):
    rows = _select_with_error_code(
        conn,
        "SELECT status, COALESCE(error_code, '') AS error_code FROM ai_tasks WHERE id = ?",
        "SELECT status FROM ai_tasks WHERE id = ?",
        (task_id,),
    )
    return rows[0] if rows else None


def _result_rows(conn, task_id, agent=None, limit=None):
    where = "task_id = ?"
    params = [task_id]
    if agent is not None:
        where += " AND agent = ?"
        params.append(agent)
    tail = " ORDER BY id" + (f" LIMIT {int(limit)}" if limit else "")
    return _select_with_error_code(
        conn,
        f"SELECT agent, content, COALESCE(error_code, '') AS error_code "
        f"FROM ai_task_results WHERE {where}{tail}",
        f"SELECT agent, content FROM ai_task_results WHERE {where}{tail}",
        tuple(params),
    )


def _apply_template(template: str, context: dict) -> str:
    """Substitute {var} and {var:default} placeholders in template."""
    import re
    # Extract defaults: {var:default_value}
    defaults = {}
    def replace_defaults(match):
        var_name, default_val = match.group(1), match.group(2)
        defaults[var_name] = default_val
        return "{" + var_name + "}"
    template = re.sub(r'\{(\w+):([^}]+)\}', replace_defaults, template)
    # Merge: context overrides defaults
    merged = {**defaults, **context}
    try:
        return template.format(**merged)
    except KeyError:
        return template  # Missing vars → return as-is


def register_tools(app, deps):
    """Register recipe CRUD + execute MCP tools."""
    get_db = deps["get_db"]

    # Ensure table exists + migrate if needed
    conn = get_db()
    conn.executescript(_INIT_SQL)
    # Migrate: add cron columns if missing (safe to run multiple times)
    for stmt in _MIGRATE_SQL.strip().split("\n"):
        stmt = stmt.strip().rstrip(";")
        if not stmt:
            continue
        try:
            conn.execute(stmt)
        except Exception:
            pass  # Column already exists
    conn.commit()
    conn.close()
    logger.info("pyramid_recipes table ensured")

    # Seed default recipes if table is empty
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM pyramid_recipes").fetchone()[0]
    if count == 0:
        ts = _now()
        _seed_recipes = [
            ("daily_briefing",
             "Napi reggeli brief: email + naptar + taskok + hirek",
             '["gmail_poll", "calendar_poll", "list_tasks"]',
             "Keszits tomor napi briefet a Kommandantnak: "
             "1) Fontos emailek (felado + targy + urgencia) "
             "2) Mai naptar esemenyek "
             "3) Nyitott taskok "
             "4) Trending hirek. "
             "Maximum 300 szo, prioritas szerint rendezve.",
             "system", None, None),
            ("weekly_macro_report",
             "Heti makrogazdasagi osszefoglalo (vertikum: makro)",
             '["web_search"]',
             "(vertikum-vezérelt — runtime a vertical_plugins/makro/commands/makro-brief.md-t használja)",
             "system", "makro", "makro-brief"),
            ("weekly_geopolitics_brief",
             "Heti geopolitikai brief (vertikum: geopolitika)",
             '["web_search"]',
             "(vertikum-vezérelt — runtime a vertical_plugins/geopolitika/commands/heti-jelentes.md-t használja)",
             "system", "geopolitika", "heti-jelentes"),
        ]
        for name_s, desc, tools, prompt, by, vert, vert_cmd in _seed_recipes:
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, prompt_template, created_by, created_at, updated_at, "
                "cron_schedule, cron_model, cron_enabled, cron_delivery, vertical, vertical_command) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'glm5', 0, 'both', ?, ?)",
                (name_s, desc, tools, prompt, by, ts, ts, vert, vert_cmd),
            )
        conn.commit()
        logger.info("Seeded %d default recipes", len(_seed_recipes))
    conn.close()

    # Idempotens vertikum-migráció: a meglévő (production) Bridge-eken a
    # `weekly_macro_report` recipe már létezik, de vertikum nélkül. Itt
    # bekapcsoljuk vertikumosra. A `weekly_geopolitics_brief`-et beillesztjük,
    # ha még nincs. Mindkettő idempotens — minden plugin-load-on biztonságos.
    conn = get_db()
    try:
        ts2 = _now()
        # 1) weekly_macro_report → makro vertikum (csak ha még nincs vertikuma)
        cur = conn.execute(
            "UPDATE pyramid_recipes SET vertical='makro', vertical_command='makro-brief', updated_at=? "
            "WHERE name='weekly_macro_report' AND (vertical IS NULL OR vertical='')",
            (ts2,)
        )
        if cur.rowcount:
            logger.info("Vertikum-migration: weekly_macro_report → makro/makro-brief")
        # 2) weekly_geopolitics_brief INSERT (ha hiányzik)
        exists = conn.execute(
            "SELECT 1 FROM pyramid_recipes WHERE name='weekly_geopolitics_brief'"
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, prompt_template, "
                "created_by, created_at, updated_at, cron_model, cron_enabled, cron_delivery, "
                "vertical, vertical_command) "
                "VALUES (?, ?, ?, ?, 'system', ?, ?, 'glm5', 0, 'both', 'geopolitika', 'heti-jelentes')",
                (
                    "weekly_geopolitics_brief",
                    "Heti geopolitikai brief (vertikum: geopolitika)",
                    '["web_search"]',
                    "(vertikum-vezérelt — runtime a vertical_plugins/geopolitika/commands/heti-jelentes.md-t használja)",
                    ts2, ts2,
                ),
            )
            logger.info("Vertikum-seed: weekly_geopolitics_brief beillesztve")

        # 3) ECONOMIC BRIEF — idempotens sor + atnevezes a regi `market_brief`-rol.
        #
        #    MIERT ATNEVEZES (2026-08-30): a recept "NOFX stratégiai brief" volt,
        #    egy amerikai reszvenybot bemenete, `cron_delivery='none'`-szal. Ket
        #    dolog derult ki: (a) a `NOFX_BRIEF_URL` a produkcioban NINCS
        #    beallitva, tehat a gepi payload egy efemer fajlba ment, amit minden
        #    deploy elmosott — FOGYASZTOJA NEM VOLT; (b) a Kommandant viszont
        #    Telegramon MEGKAPJA es EMBERKENT olvassa. Vagyis a brief valodi
        #    kozonsege vegig egy ember volt, mikozben a neve, a tartalma es a
        #    menetrendje egy botnak szolt.
        #
        #    Ezert: uj nev (economic_brief_*), emberi menetrend (8:30 / 17:30
        #    Budapest, hetkoznap — hetvegen nincs uj makro- es piaci adat), es a
        #    tartalom sulypontja a magyar/EU makro-szemlere kerult. A gepi mezok
        #    megmaradnak: ha a NOFX egyszer eled, a szerzodes valtozatlan.
        _RENAME = {"market_brief_morning": "economic_brief_morning",
                   "market_brief_afternoon": "economic_brief_afternoon"}
        for _old, _new in _RENAME.items():
            if conn.execute("SELECT 1 FROM pyramid_recipes WHERE name=?", (_old,)).fetchone() \
                    and not conn.execute("SELECT 1 FROM pyramid_recipes WHERE name=?", (_new,)).fetchone():
                conn.execute("UPDATE pyramid_recipes SET name=?, updated_at=? WHERE name=?",
                             (_new, ts2, _old))
                logger.info("economic_brief: %s -> %s atnevezve", _old, _new)

        _mb_rows = [
            ("economic_brief_morning",
             "Economic Brief — reggel 8:30: HU/EU/US makró-szemle + piaci helyzet",
             "30 8 * * 1-5"),
            ("economic_brief_afternoon",
             "Economic Brief — délután 17:30: európai zárás + US nap közben",
             "30 17 * * 1-5"),
        ]
        for mb_name, mb_desc, mb_cron in _mb_rows:
            mb_exists = conn.execute(
                "SELECT 1 FROM pyramid_recipes WHERE name=?", (mb_name,)
            ).fetchone()
            if not mb_exists:
                conn.execute(
                    "INSERT INTO pyramid_recipes (name, description, required_tools, prompt_template, "
                    "created_by, created_at, updated_at, cron_schedule, cron_model, cron_enabled, cron_delivery) "
                    "VALUES (?, ?, '[]', ?, 'system', ?, ?, ?, 'deepseek', 1, 'telegram')",
                    (mb_name, mb_desc,
                     "(special-cased — runtime: feldwebel.market_brief.generate_market_brief)",
                     ts2, ts2, mb_cron),
                )
                logger.info("economic_brief-seed: %s (cron=%s) beillesztve", mb_name, mb_cron)
            else:
                # A leiras es a menetrend a KODBOL jon, hogy a ket felulet ne
                # csusszon szet. A `cron_delivery` 'none'-rol 'telegram'-ra:
                # a brief EMBERI termek, a kezbesites nem opcio.
                conn.execute(
                    "UPDATE pyramid_recipes SET description=?, cron_schedule=?, "
                    "cron_delivery='telegram', updated_at=? WHERE name=? AND "
                    "(description<>? OR cron_schedule<>? OR cron_delivery<>'telegram')",
                    (mb_desc, mb_cron, ts2, mb_name, mb_desc, mb_cron),
                )

        # 4) daily_press_review — pure fetch+store of the Echolot daily brief
        #    into the unified RAG (NO LLM). Special-cased in _cron_loop by name.
        #    06:00 Budapest daily; the row only carries the schedule.
        pr_exists = conn.execute(
            "SELECT 1 FROM pyramid_recipes WHERE name='daily_press_review'"
        ).fetchone()
        if not pr_exists:
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, prompt_template, "
                "created_by, created_at, updated_at, cron_schedule, cron_model, cron_enabled, cron_delivery) "
                "VALUES (?, ?, '[]', ?, 'system', ?, ?, ?, 'deepseek', 1, 'none')",
                ("daily_press_review",
                 "Napi sajtószemle (Echolot brief VILÁG+ITTHON) → RAG (no-LLM fetch+store)",
                 "(special-cased — runtime: plugins.daily_press_review.fetch_and_store_press_review)",
                 ts2, ts2, "0 6 * * *"),
            )
            logger.info("daily_press_review-seed: beillesztve (cron=0 6 * * *)")

        # 4b) NYELVTERULETI MAKRO-BRIEFEK — 12 kiadas, nulla LLM.
        #     06:40-kor fut: a 06:00-s press review UTAN, a 07:00-s hirszemle
        #     ELOTT, hogy a napi adat mar kesz legyen, amikor barki olvassa.
        ab_exists = conn.execute(
            "SELECT 1 FROM pyramid_recipes WHERE name='area_briefs'").fetchone()
        if not ab_exists:
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, "
                "prompt_template, created_by, created_at, updated_at, cron_schedule, "
                "cron_model, cron_enabled, cron_delivery) "
                "VALUES (?, ?, '[]', ?, 'system', ?, ?, ?, 'deepseek', 1, 'none')",
                ("area_briefs",
                 "Nyelvteruleti makro-briefek (12 kiadas, nulla LLM) -> briefs tabla",
                 "(special-cased — runtime: plugins.area_briefs.cron_entry)",
                 ts2, ts2, "40 6 * * *"))
            logger.info("area_briefs-seed: beillesztve (cron=40 6 * * *)")

        # 4/b) NAPI PIACI HELYZET — KULON recept, KULON utemben.
        #
        # ⚠️ MIERT NEM ELEG EGY RECEPT (Kommandant, 2026-08-31): a makro-szemle
        # HETES ervenyessegu (havi statisztikakbol), a piaci helyzet NAPI. Egy
        # kozos futas vagy feleslegesen iratna ujra a makrot, vagy elavultan
        # hagyna a piacot — a ketto nem hozhato kozos nevezore.
        #
        # Harom idopont, a kereskedesi naphoz igazitva (UTC):
        #   07:10  europai nyitas utan
        #   13:10  delelotti kep + amerikai nyitas elott
        #   21:30  AZ AMERIKAI ZARAS UTAN
        #
        # ⚠️ A HARMADIK IDOPONT ELOSZOR 19:10 VOLT, ES AZ HIBA. Az amerikai
        # tozsde 16:00 ET-kor zar, ami nyaron 20:00, telen 21:00 UTC — a
        # 19:10 tehat KERESKEDES KOZBEN van (15:10 ET), nem utana. A napi
        # archivum a nap UTOLSO pulzusat orzi meg, tehat ha az utolso futas
        # meg a szesszio kozepen van, az archivum sose latja a zaroerteket.
        # A 21:30 mindket idoszamitasban zaras utan van.
        #
        # (Kommandant, 2026-09-01: "A nap zarokepe az erdekes." — a dontes
        # tehat az, hogy a napon beluli pulzusok felulirjak egymast, es ami
        # megmarad, az a zarokep. Ehhez viszont az utolso futasnak TENYLEG
        # zaras utan kell lennie.)
        #
        # A `cron_schedule` EGYETLEN oszlop, tehat harom recept kell — ugyanaz
        # a tanulsag, mint a reggeli/delutani hirszemlenel (lasd lentebb).
        for _sorszam, _cron in (("reggel", "10 7 * * 1-5"),
                                ("delben", "10 13 * * 1-5"),
                                ("zaras", "30 21 * * 1-5")):
            _nev = f"market_pulse_{_sorszam}"
            if conn.execute("SELECT 1 FROM pyramid_recipes WHERE name=?",
                            (_nev,)).fetchone():
                continue
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, "
                "prompt_template, created_by, created_at, updated_at, cron_schedule, "
                "cron_model, cron_enabled, cron_delivery) "
                "VALUES (?, ?, '[]', ?, 'system', ?, ?, ?, 'dsflash', 1, 'none')",
                (_nev,
                 "Napi piaci helyzet a 12 kiadashoz (a makro-szemle valtozatlan)",
                 "(special-cased — runtime: plugins.area_briefs.cron_pulse)",
                 ts2, ts2, _cron))
            logger.info("market_pulse-seed: %s beillesztve (cron=%s)", _nev, _cron)

        # 5) HIRSZEMLE — KET recept, kanonikus prompttal (plugins/news_brief.py).
        #    Miert ket sor: a `cron_schedule` EGYETLEN oszlop, tehat egy recept
        #    egy idopontban fut. A reggeli + delutani briefet 2026-04-10-en
        #    ugyanarra a sorra irtak, es a masodik nema modon eltorolte az elsot.
        try:
            from plugins.news_brief import seed_briefs
            for _msg in seed_briefs(conn, ts2):
                logger.info("news_brief-seed: %s", _msg)
        except Exception as nbe:  # noqa: BLE001
            logger.error("news_brief seed hiba: %s", nbe)

        # 6) PREPRINT-RADAR (2026-12-10, preprint_radar.py) — heti recept, a runtime a server._cron_loop
        #    special-case-e (preprint_radar.cron_indit). Ha már van, a Kommandant beállítása marad.
        try:
            import preprint_radar
            for _msg in preprint_radar.recept_seed(conn, ts2):
                logger.info("preprint_radar-seed: %s", _msg)
        except Exception as pre:  # noqa: BLE001
            logger.error("preprint_radar seed hiba: %s", pre)

        conn.commit()
    except Exception as me:
        logger.error("Vertikum-migration error: %s", me)
    finally:
        conn.close()

    @app.tool()
    async def create_recipe(name: str, description: str, prompt_template: str,
                            required_tools: str = "[]", created_by: str = "kommandant",
                            vertical: str = "", vertical_command: str = "",
                            caller: str = "", auth: str = "") -> str:
        """Create a new recipe (declarative workflow).

        Recipes are reusable workflow templates that any agent can execute.
        They live in SQLite — no code, no deploy needed.

        Args:
            name: Unique recipe name (e.g. 'daily_briefing', 'weekly_macro_report')
            description: Human-readable description of what the recipe does
            prompt_template: The full prompt that will be sent to the executing agent
                (ignored at runtime if vertical+vertical_command set)
            required_tools: JSON list of tool names needed (e.g. '["gmail_poll", "calendar_poll"]')
            created_by: Who created it (kommandant, web-claus, cli-claus, or agent name)
            vertical: Optional vertical_plugins folder name (e.g. 'makro', 'geopolitika').
                If set, the runtime loads vertical_plugins/<vertical>/commands/<vertical_command>.md
                as system prompt + skills/*.md concatenated, instead of using prompt_template.
            vertical_command: Required if vertical set. The commands/<name>.md basename.
            caller: Instance ID for the permission check. MANDATORY — a recipe is a
                prompt the system will later run on its own, so it may not be
                written by an unnamed caller. Filled automatically on the
                /mcp/{prefix}-{token} path.
            auth: Filled automatically on the token path. Not required here.

        NOTE: `created_by` is PROVENANCE (a label stored on the row), not
        identity — it is not forced by the token path. The permission check
        reads `caller`.
        """
        denied = _gate(deps, "create_recipe", caller, auth, mutating=True)
        if denied:
            return denied
        # 11-23: az `ugynok_` előtag a feladat-ügynököké (feladat_ugynok.py) — meta és Claude-útválasztás nélkül
        # SiliconFlow-ra kerülne
        import feladat_ugynok
        _fenntartott = feladat_ugynok.fenntartott_nev(name)
        if _fenntartott:
            return json.dumps({"error": _fenntartott, "status": "rejected", "reason_code": "reserved_prefix"},
                              ensure_ascii=False)
        if (vertical and not vertical_command) or (vertical_command and not vertical):
            return json.dumps({"error": "vertical and vertical_command must be set together"})
        # Validate required_tools is valid JSON
        try:
            tools_list = json.loads(required_tools) if isinstance(required_tools, str) else required_tools
            if not isinstance(tools_list, list):
                return json.dumps({"error": "required_tools must be a JSON list"})
            required_tools = json.dumps(tools_list, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError):
            return json.dumps({"error": "required_tools must be valid JSON list"})

        conn = get_db()
        try:
            ts = _now()
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, prompt_template, created_by, created_at, updated_at, vertical, vertical_command) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, description, required_tools, prompt_template, created_by, ts, ts,
                 vertical or None, vertical_command or None),
            )
            conn.commit()
            recipe_id = conn.execute("SELECT id FROM pyramid_recipes WHERE name = ?", (name,)).fetchone()[0]
            conn.close()
            logger.info("Recipe created: %s (id=%d) by %s", name, recipe_id, created_by)
            return json.dumps({
                "status": "created",
                "recipe_id": recipe_id,
                "name": name,
                "message": f"Recipe '{name}' letrehozva. Futtatas: execute_recipe(name='{name}')",
            }, ensure_ascii=False)
        except Exception as e:
            conn.close()
            if "UNIQUE constraint" in str(e):
                return json.dumps({"error": f"Recipe '{name}' mar letezik. Hasznald az update_recipe-t."})
            return json.dumps({"error": str(e)})

    @app.tool()
    async def list_recipes(enabled_only: bool = True) -> str:
        """List available recipes (workflow templates).

        Args:
            enabled_only: If true, only show enabled recipes (default: true)
        """
        conn = get_db()
        q = ("SELECT id, name, description, required_tools, created_by, created_at, enabled, "
             "cron_schedule, cron_model, cron_enabled, cron_delivery, cron_last_run, "
             "cron_deep_research, cron_deep_thinking, vertical, vertical_command "
             "FROM pyramid_recipes ")
        if enabled_only:
            rows = conn.execute(q + "WHERE enabled = 1 ORDER BY name").fetchall()
        else:
            rows = conn.execute(q + "ORDER BY name").fetchall()
        conn.close()

        # S-002: a kihagyások ott legyenek, ahol az ember a recipe-ekre néz.
        # Egy log-sor nem látszik; a recipe kártyáján a "last_skip" igen.
        skips = recipe_health.last_skip_by_recipe(get_db)

        recipes = []
        for r in rows:
            entry = {
                "id": r[0], "name": r[1], "description": r[2],
                "required_tools": json.loads(r[3]) if r[3] else [],
                "created_by": r[4], "created_at": r[5],
                "enabled": bool(r[6]),
            }
            if r[1] in skips:
                entry["last_skip"] = dict(skips[r[1]])
                # 11-30 (web-Claus): a 11-22-i kihagyás a 11-30-i sikeres futás után is ott állt, mintha most is
                # akadna — ha a recept azóta lefutott, a kihagyás kimondva elavult
                _skip_ido = str(entry["last_skip"].get("occurred_at") or "")
                if r[7] and r[11] and _skip_ido and str(r[11]) > _skip_ido:
                    entry["last_skip"]["elavult"] = True
                    entry["last_skip"]["megjegyzes"] = f"azóta lefutott ({r[11]}) — ez a kihagyás már nem áll fenn"
            if r[7]:  # cron_schedule exists
                entry["cron"] = {
                    "schedule": r[7], "model": r[8] or "glm5",
                    "enabled": bool(r[9]), "delivery": r[10] or "both",
                    "last_run": r[11],
                    "deep_research": bool(r[12]) if len(r) > 12 else False,
                    "deep_thinking": bool(r[13]) if len(r) > 13 else False,
                }
            if len(r) > 14 and r[14]:  # vertical
                entry["vertical"] = r[14]
                entry["vertical_command"] = r[15]
            recipes.append(entry)

        return json.dumps({"count": len(recipes), "recipes": recipes}, ensure_ascii=False)

    @app.tool()
    async def execute_recipe(name: str, context: str = "", model: str = "deepseek",
                             caller: str = "unknown", auth: str = "",
                             deep_research: bool = False, deep_thinking: bool = False) -> str:
        """Execute a recipe via ai_task — results appear on the dashboard, web search enabled.

        Single-agent (default): model='kimi', 'deepseek', or 'glm5' — fast, one agent works.
        model='leutnant' (11-30): a Leutnant (Claude Sonnet, a Feldwebel eszközeivel) — csak Claude, SiliconFlow soha;
        a recept személyes adatot (levél, naptár) is kaphat.
        Multi-agent: model='all' — all 3 agents work in parallel + synthesis. Slower but thorough.

        Args:
            name: Recipe name to execute
            context: Optional extra context to append to the prompt
            model: 'kimi', 'deepseek', 'glm5', 'leutnant' for single agent, or 'all' for multi-agent broadcast
            caller: Who triggered the execution
            deep_research: Multi-round web_search loop with `[forrás N]` citations + URL list.
                Use for press review / fact-checking. ~3-5x slower per agent.
            deep_thinking: Enable explicit reasoning (Kimi thinking, V4-Pro effort=high).
                Combinable with deep_research (very slow, very thorough).
            auth: Filled automatically on the /mcp/{prefix}-{token} path.

        PERMISSION: a NAMED caller is checked against its profile (same
        `_enforce` as the 34 server.py call sites). An unnamed caller
        (`""` / `"unknown"`) still passes — deliberately. This verb cannot
        introduce a new instruction; it runs a prompt that is already in the
        table. Closing it would break the desktop shell, which calls the
        Bridge without a `caller` by design, and the two existing test files.
        """
        denied = _gate(deps, "execute_recipe", caller, auth, mutating=False)
        if denied:
            return denied
        # 11-23: a feladat-ügynök (feladat_ugynok.py) csak Claude-on fut — ez az út SiliconFlow-ügynökre adná
        import feladat_ugynok
        _ugynok = feladat_ugynok.execute_elutasitas(name)
        if _ugynok:
            return json.dumps({"error": _ugynok, "status": "rejected", "reason_code": "feladat_ugynok"},
                              ensure_ascii=False)
        # 12-10: a heti preprint-radar a saját útján indul (az ai_task-út a helyőrző promptot futtatná)
        import preprint_radar
        if preprint_radar.recept_e(name):
            return json.dumps({"status": "started", "recipe": name, **preprint_radar.cron_indit(kezi=True)},
                              ensure_ascii=False)
        conn = get_db()
        row = conn.execute(
            "SELECT id, name, description, required_tools, prompt_template, enabled, "
            "vertical, vertical_command "
            "FROM pyramid_recipes WHERE name = ?", (name,)
        ).fetchone()
        conn.close()

        if not row:
            return json.dumps({"error": f"Recipe '{name}' nem talalhato."})
        if not row[5]:
            return json.dumps({"error": f"Recipe '{name}' le van tiltva."})

        # ══ S-002: FAIL-CLOSED KAPU ═══════════════════════════════════
        # Ugyanaz a doktrína, mint a cron-úton (server.py _cron_loop): ha egy
        # KÖTELEZŐ tool bizonyítottan halott, nem gyártunk kimenetet belőle.
        # A kézi futtatás hangos, tipizált választ kap — nem egy briefet,
        # aminek a fele hiányzó bemenetből lett kitalálva.
        verdict = recipe_health.check_required_tools(name, row[3])
        if not verdict.ok:
            recipe_health.record_skip(get_db, verdict, trigger="manual")
            logger.error("Recipe SKIP (manual): %s — reason=%s dead=%s",
                         name, verdict.reason_code, verdict.dead_tools)
            return json.dumps(verdict.to_dict(), ensure_ascii=False)

        vertical = row[6]
        vertical_command = row[7]
        prompt = row[4]

        # ────────────────────────────────────────────────────────────
        # VERTIKUM-ROUTE: ha a recipe vertikum-vezérelt, megkerüljük a
        # flat prompt_template-et és a vertical_plugins/<vertical>/commands
        # + skills szabványos szerkezetét adjuk system promptként mind
        # a 3 agentnek (3-agent + szintézis = "verhetetlen, ha adatolt
        # és cikkelt", lásd feedback_bridge_3agent_synthesis memo).
        # ────────────────────────────────────────────────────────────
        if vertical and vertical_command:
            try:
                from vertical_plugins import load_command, load_skills
                cmd_md = load_command(vertical, vertical_command)
                skills_md = load_skills(vertical)
            except Exception as e:
                return json.dumps({"error": f"vertikum betöltés sikertelen: {vertical}/{vertical_command}: {e}"})

            vertical_system = (
                f"{cmd_md}\n\n"
                "═══ DOMAIN SKILLS (alkalmazd a workflow-ban) ═══\n\n"
                f"{skills_md}\n\n"
                "═══ END DOMAIN SKILLS ═══"
            )

            # Prefetch — vertikum-recipe-hez kötelező friss adatblokk
            factual_context = ""
            try:
                from plugins._recipe_prefetch import run_prefetch
                factual_context = await run_prefetch(name, deps) or ""
                if factual_context:
                    logger.info("Vertikum-recipe prefetch: %s (%d chars)", name, len(factual_context))
            except Exception as pe:
                logger.error("Vertikum-recipe prefetch failed for %s: %s", name, pe)

            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            user_prompt = (
                f"[Mai dátum: {today}]\n\n"
                "Itt a friss adatblokk. Csinálj briefet a system promptban leírt struktúrában.\n\n"
                "=== FACTUAL CONTEXT ===\n"
                f"{factual_context if factual_context else '(prefetch nem futott vagy nem érhető el — csak a saját tudásodra hagyatkozhatsz, jelöld a hiányokat a záró szekcióban)'}\n"
                "=== END FACTUAL CONTEXT ===\n\n"
                "SZIGORÚ SZABÁLY: minden szám/állítás a fenti CONTEXT blokkból. "
                "Ha valami nincs ott, a 'Hiányzó / nem-elérhető források' záró szekcióba flaggeld."
            )

            ai_task_func = deps.get("ai_task_func")
            if not ai_task_func:
                return json.dumps({"error": "ai_task nem elerheto"})

            agents_to_use = ("kimi", "deepseek", "glm5") if model == "all" else (model,)
            agent_tasks_dict = {
                aid: {
                    "prompt": user_prompt,
                    "system_prompt": vertical_system,
                    "minimal": True,
                    "max_tokens": 4000,
                }
                for aid in agents_to_use
            }

            try:
                result_json = await ai_task_func(
                    title=f"Recipe: {name} (vertikum: {vertical})",
                    description=user_prompt,
                    assigned_by=caller or "recipe-system",
                    agent_tasks=json.dumps(agent_tasks_dict),
                    deep_research=deep_research,
                    deep_thinking=deep_thinking,
                )
                return result_json
            except Exception as e:
                logger.error("Vertikum-recipe execute failed for %s: %s", name, e)
                return json.dumps({"error": f"vertikum-recipe végrehajtás sikertelen: {e}"})

        # Template variables: if context is JSON dict, substitute {var} and {var:default}
        if context:
            try:
                ctx_dict = json.loads(context) if isinstance(context, str) else context
                if isinstance(ctx_dict, dict):
                    prompt = _apply_template(prompt, ctx_dict)
                else:
                    prompt += f"\n\nKONTEXTUS:\n{context}"
            except (json.JSONDecodeError, TypeError):
                prompt += f"\n\nKONTEXTUS:\n{context}"

        required_tools = json.loads(row[3]) if row[3] else []
        if required_tools:
            prompt += f"\n\nELERHETO TOOL-OK: {', '.join(required_tools)}"

        # Inject current date
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        prompt += f"\n\n[Mai datum: {today}. Az adatoknak FRISSNEK kell lenniuk!]"

        # ── Operation Kabare: pre-fetch real data in Python ──
        # A sub-agentek csak web_search-t kapnak. Ha van prefetcher a recipe-hez,
        # itt lehuzzuk a valodi adatokat (ECB, Yahoo, Calendar, Gmail, DB) es
        # CONTEXT blokkkent injektaljuk. A prompt template koti, hogy csak ezt
        # hasznalja — igy nem tud arfolyamot halucinalni.
        try:
            from plugins._recipe_prefetch import run_prefetch
            factual_context = await run_prefetch(name, deps)
            if factual_context:
                prompt += (
                    "\n\n=== FACTUAL CONTEXT (Python-ban lehuzott valos adatok) ===\n"
                    f"{factual_context}\n"
                    "=== END FACTUAL CONTEXT ===\n\n"
                    "SZIGORU SZABALY: MINDEN szamadatnak (arfolyam, ar, index, idopont, "
                    "nev, cim) a fenti FACTUAL CONTEXT blokkbol kell szarmaznia. "
                    "TILOS fejbol szamot, adatot, forrast irni. Ha valami nincs a "
                    "CONTEXT-ben, ird: 'adat nem elerheto'. SOHA ne talalj ki semmit."
                )
                logger.info("Recipe prefetch injected for: %s (%d chars)",
                            name, len(factual_context))
        except Exception as e:
            logger.error("Recipe prefetch injection failed for %s: %s", name, e)

        # Route through ai_task for dashboard visibility + web search
        ai_task_func = deps.get("ai_task_func")
        if not ai_task_func:
            return json.dumps({"error": "ai_task nem elerheto"})

        multi_agent = model == "all"

        try:
            if multi_agent:
                # BROADCAST: all 3 agents + synthesis
                result_json = await ai_task_func(
                    title=f"Recipe: {name} (multi-agent)",
                    description=prompt,
                    assigned_by=caller or "recipe-system",
                    deep_research=deep_research,
                    deep_thinking=deep_thinking,
                )
            else:
                # DISPATCH: single agent
                max_tokens = 16000 if model == "glm5" else 8000
                agent_tasks = json.dumps({model: {"prompt": prompt, "max_tokens": max_tokens}})
                result_json = await ai_task_func(
                    title=f"Recipe: {name}",
                    description=prompt,
                    assigned_by=caller or "recipe-system",
                    agent_tasks=agent_tasks,
                    deep_research=deep_research,
                    deep_thinking=deep_thinking,
                )

            result = json.loads(result_json)
            task_id = result.get("task_id")

            if not task_id:
                return result_json

            # Poll for results (ai_task runs in background thread)
            import asyncio
            max_wait = 300 if multi_agent else 180  # multi-agent gets more time
            for _ in range(max_wait // 2):
                await asyncio.sleep(2)
                conn = get_db()
                status = _task_status(conn, task_id)

                if status and status["status"] == "completed":
                    # Grab all results
                    rows = _result_rows(conn, task_id)
                    conn.close()

                    if multi_agent:
                        parts = {}
                        for r in rows:
                            parts[r["agent"]] = r["content"]
                        failed = failed_agents(rows)
                        if failed and len(failed) == len(parts):
                            # S-002 (2. fel): minden agent hibas volt — ez NEM
                            # vegrehajtott futas. A tipizalt ok a valaszban van,
                            # nem csak egy log-sorban.
                            logger.error("Recipe FAILED (all agents): %s (task #%d, %s)",
                                         name, task_id, failed)
                            return json.dumps({
                                "status": "failed",
                                "recipe": name,
                                "mode": "multi-agent",
                                "task_id": task_id,
                                "reason_code": "agent_run_failed",
                                "failed_agents": failed,
                                "message": ("Egyetlen agent sem adott ertekelheto eredmenyt — "
                                            "nem keszult kimenet."),
                            }, ensure_ascii=False)
                        logger.info("Recipe multi-agent: %s by %s (task #%d, %d agents)",
                                    name, caller, task_id, len(parts))
                        out = {
                            "status": "executed",
                            "recipe": name,
                            "mode": "multi-agent",
                            "task_id": task_id,
                            "agents": parts,
                        }
                        if failed:
                            out["failed_agents"] = failed  # reszleges hiba is lathato
                        return json.dumps(out, ensure_ascii=False)
                    else:
                        content = rows[0]["content"] if rows else "(nincs eredmeny)"
                        agent = rows[0]["agent"] if rows else model
                        failed = failed_agents(rows)
                        if not rows or (failed and len(failed) == len(rows)):
                            logger.error("Recipe FAILED: %s (task #%d, %s)", name, task_id, failed)
                            return json.dumps({
                                "status": "failed",
                                "recipe": name,
                                "model": agent,
                                "task_id": task_id,
                                "reason_code": "agent_run_failed",
                                "failed_agents": failed,
                                "message": ("A futas nem adott ertekelheto eredmenyt — "
                                            "nem keszult kimenet."),
                            }, ensure_ascii=False)
                        logger.info("Recipe executed: %s by %s via %s (task #%d)",
                                    name, caller, agent, task_id)
                        return json.dumps({
                            "status": "executed",
                            "recipe": name,
                            "model": agent,
                            "task_id": task_id,
                            "result": content,
                        }, ensure_ascii=False)

                if status and status["status"] == "failed":
                    code = status["error_code"] if "error_code" in status.keys() else ""
                    conn.close()
                    return json.dumps({
                        "status": "failed",
                        "recipe": name,
                        "task_id": task_id,
                        "reason_code": code or "task_failed",
                        "error": f"Recipe task #{task_id} failed",
                        "message": "A futas hibas volt — nem keszult kimenet.",
                    }, ensure_ascii=False)

                # For single-agent, check if our agent's result is already in
                if not multi_agent:
                    row2 = _result_rows(conn, task_id, agent=model, limit=1)
                    conn.close()
                    if row2:
                        # S-002 (2. fel): ez az ELSO-EREDMENY rovidzar korabban
                        # akkor is "executed"-et mondott, ha az egyetlen sor egy
                        # UnhandledToolCall hibaszoveg volt.
                        failed = failed_agents(row2)
                        if failed:
                            logger.error("Recipe FAILED (early row): %s (task #%d, %s)",
                                         name, task_id, failed)
                            return json.dumps({
                                "status": "failed",
                                "recipe": name,
                                "model": model,
                                "task_id": task_id,
                                "reason_code": "agent_run_failed",
                                "failed_agents": failed,
                                "message": ("A futas nem adott ertekelheto eredmenyt — "
                                            "nem keszult kimenet."),
                            }, ensure_ascii=False)
                        logger.info("Recipe executed: %s by %s via %s (task #%d)",
                                    name, caller, model, task_id)
                        return json.dumps({
                            "status": "executed",
                            "recipe": name,
                            "model": model,
                            "task_id": task_id,
                            "result": row2[0]["content"],
                        }, ensure_ascii=False)
                else:
                    conn.close()

            return json.dumps({"status": "running", "task_id": task_id,
                               "message": f"Recipe task #{task_id} meg fut. Eredmeny a dashboardon."})

        except Exception as e:
            logger.error("Recipe execution failed: %s — %s", name, e)
            return json.dumps({"error": f"Vegrehajtasi hiba: {e}"})

    @app.tool()
    async def update_recipe(name: str, description: str = "", prompt_template: str = "",
                            required_tools: str = "", enabled: bool = True,
                            cron_schedule: str = "", cron_model: str = "",
                            cron_enabled: bool = False, cron_delivery: str = "",
                            cron_deep_research: bool = False, cron_deep_thinking: bool = False,
                            vertical: str = "", vertical_command: str = "",
                            caller: str = "", auth: str = "") -> str:
        """Update an existing recipe. Supports cron scheduling.

        Args:
            name: Recipe name to update
            description: New description (empty = keep current)
            prompt_template: New prompt template (empty = keep current)
            required_tools: New tool list as JSON (empty = keep current)
            enabled: Enable/disable the recipe
            cron_schedule: Cron expression e.g. '0 7 * * *' (empty = keep current, 'none' = remove)
            cron_model: Which agent for cron: kimi/deepseek/glm5/leutnant/all (empty = keep current).
                'leutnant' = Claude Sonnet (csak Claude; a reggeli brief leveleit és naptárát is kaphatja).
            cron_enabled: Enable/disable cron scheduling
            cron_delivery: Where to send results: dashboard/telegram/both (empty = keep current)
            cron_deep_research: When the cron triggers, run with deep_research=True
                (multi-round web_search for the designated research-agent only).
                Default False. NOTE: this flag is always written explicitly (like
                cron_enabled), so pass the desired final state on every update.
            cron_deep_thinking: When the cron triggers, run with deep_thinking=True
                (Kimi thinking ON, V4-Pro reasoning_effort=high). Default False.
            caller: Instance ID for the permission check. MANDATORY.
            auth: Filled automatically on the /mcp/{prefix}-{token} path.
                REQUIRED to turn cron ON — see below.

        PERMISSION, two steps:
          * every update needs a NAMED caller allowed by its profile;
          * TURNING CRON ON additionally needs the token path. That single
            transition is the one after which no human is ever in the loop
            again, and `caller` is free text on the open /mcp endpoint.
            Turning cron OFF needs no token: a safety valve must never
            require a key.
        """
        # A cron BEKAPCSOLASA a szigorubb ag. A kikapcsolas nem az.
        # A `"none"` osszehasonlitas SZO SZERINT ugyanaz, mint lent a torlo
        # agban — kulonben a kapu es a termek kulon utra menne.
        cron_turning_on = bool(cron_enabled) and cron_schedule != "none"
        denied = _gate(deps, "update_recipe", caller, auth, mutating=True,
                       require_token=cron_turning_on)
        if denied:
            return denied

        conn = get_db()
        row = conn.execute(
            "SELECT id, cron_schedule, cron_enabled FROM pyramid_recipes WHERE name = ?",
            (name,)).fetchone()
        if not row:
            conn.close()
            return json.dumps({"error": f"Recipe '{name}' nem talalhato."})
        _prev_schedule = row["cron_schedule"]

        updates = []
        params = []

        if description:
            updates.append("description = ?")
            params.append(description)
        if prompt_template:
            updates.append("prompt_template = ?")
            params.append(prompt_template)
        if required_tools:
            try:
                tools_list = json.loads(required_tools) if isinstance(required_tools, str) else required_tools
                updates.append("required_tools = ?")
                params.append(json.dumps(tools_list, ensure_ascii=False))
            except (json.JSONDecodeError, TypeError):
                conn.close()
                return json.dumps({"error": "required_tools must be valid JSON list"})

        updates.append("enabled = ?")
        params.append(1 if enabled else 0)

        # Cron fields
        if cron_schedule == "none":
            updates.append("cron_schedule = NULL")
            updates.append("cron_enabled = 0")
        elif cron_schedule:
            # Az „ot mezo" ellenorzes helyett teljes szintaxis + gyakorisagi
            # korlat. Lasd `validate_cron_schedule` a fajl elejen.
            ok, cron_err = validate_cron_schedule(cron_schedule)
            if not ok:
                conn.close()
                logger.warning("Recipe %s: cron_schedule elutasitva (%r): %s",
                               name, cron_schedule, cron_err)
                return json.dumps({"error": cron_err,
                                   "status": "rejected",
                                   "reason_code": "invalid_cron_schedule"},
                                  ensure_ascii=False)
            updates.append("cron_schedule = ?")
            params.append(cron_schedule.strip())
        if cron_model:
            updates.append("cron_model = ?")
            params.append(cron_model)
        # cron_enabled always set explicitly
        updates.append("cron_enabled = ?")
        params.append(1 if cron_enabled else 0)
        if cron_delivery:
            updates.append("cron_delivery = ?")
            params.append(cron_delivery)
        # cron_deep_research / cron_deep_thinking — always set explicitly,
        # same convention as cron_enabled.
        updates.append("cron_deep_research = ?")
        params.append(1 if cron_deep_research else 0)
        updates.append("cron_deep_thinking = ?")
        params.append(1 if cron_deep_thinking else 0)

        # Vertikum-mezők. "none" = NULL-re törlés, "" = nem érintjük, egyébként set.
        if vertical == "none":
            updates.append("vertical = NULL")
            updates.append("vertical_command = NULL")
        else:
            if vertical:
                updates.append("vertical = ?")
                params.append(vertical)
            if vertical_command:
                updates.append("vertical_command = ?")
                params.append(vertical_command)

        updates.append("updated_at = ?")
        params.append(_now())
        params.append(name)

        conn.execute(f"UPDATE pyramid_recipes SET {', '.join(updates)} WHERE name = ?", params)
        conn.commit()
        conn.close()

        cron_info = ""
        if cron_schedule and cron_schedule != "none" and cron_enabled:
            cron_info = f", cron={cron_schedule} ({cron_model or 'glm5'})"
        logger.info("Recipe updated: %s (enabled=%s%s)", name, enabled, cron_info)

        out = {"status": "updated", "name": name, "enabled": enabled,
               "cron_enabled": cron_enabled, "cron_schedule": cron_schedule or None}

        # ── A CSERE KIMONDASA (2026-08-30) ────────────────────────────────
        # EGY RECEPTHEZ EGY UTEMEZES TARTOZIK: a `cron_schedule` egyetlen
        # oszlop ezen a soron. Aki masodszor utemezi ugyanazt a receptet, az
        # nem HOZZAAD, hanem FELULIR — es errol korabban semmi nem szolt.
        #
        # AZ ELO KAR (2026-04-10, a Telegram-jegyzokonyvbol): a Kommandant egy
        # REGGELI (7:00) es egy DELUTANI (16:00) hirbriefet kert. A Feldwebel
        # ugyanarra a receptre irta mindkettot; a masodik masodperceken belul
        # eltorolte az elsot, majd jelentette: "A ket utemezes aktiv." A
        # reggeli brief SOHA nem letezett, es ez negy es fel honapig nem derult
        # ki. Klasszikus nema siker: a 200-as valasz nem bizonyitek.
        #
        # Ezert a valasz mostantol KIMONDJA a cseret. Nem tiltjuk — a felulíras
        # legitim muvelet —, de a hivo (agent vagy ember) nem hiheti tobbe,
        # hogy hozzaadott valamit.
        # A szoveg gazdaja a `schedule_change_note` — ugyanaz, amit a Feldwebel
        # Telegram-aga is hasznal. Csak akkor ertelmezzuk, ha a hivo TENYLEG
        # nyult a menetrendhez (`cron_schedule` ures = nem erintette).
        if cron_schedule:
            _new_schedule = None if cron_schedule == "none" else cron_schedule.strip()
            out.update(schedule_change_note(name, _prev_schedule, _new_schedule))
            if "replaced_schedule" in out:
                logger.warning("Recipe %s: cron_schedule %s -> %s",
                               name, _prev_schedule, _new_schedule)
        return json.dumps(out, ensure_ascii=False)

    @app.tool()
    async def delete_recipe(name: str, caller: str = "", auth: str = "") -> str:
        """Delete a recipe permanently.

        Args:
            name: Recipe name to delete
            caller: Instance ID for the permission check. MANDATORY.
            auth: Filled automatically on the /mcp/{prefix}-{token} path.

        PERMISSION: needs a NAMED caller allowed by its profile. No token
        requirement — deleting is loud and recoverable from a backup, unlike
        an unattended schedule, and the Kommandant's own client must keep
        working on the plain /mcp path.
        """
        denied = _gate(deps, "delete_recipe", caller, auth, mutating=True)
        if denied:
            return denied
        conn = get_db()
        row = conn.execute("SELECT id FROM pyramid_recipes WHERE name = ?", (name,)).fetchone()
        if not row:
            conn.close()
            return json.dumps({"error": f"Recipe '{name}' nem talalhato."})

        conn.execute("DELETE FROM pyramid_recipes WHERE name = ?", (name,))
        conn.commit()
        conn.close()
        logger.info("Recipe deleted: %s", name)
        return json.dumps({"status": "deleted", "name": name})
