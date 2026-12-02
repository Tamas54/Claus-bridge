# Forrás: hermes-agent tools/todo_tool.py @ 90f5ed2 (MIT) + openbot shared/plan.ts @ 953383d6 (MIT) — EGY eszköz (`teendo`): a Hermes verziózott TodoStore-ja (változatlanul, az atvett/ alól), a futás állapotában; a verzió-ütközés hibát ad; a leírás a Hermes szabályai + az OpenBot költség-szabályai magyarul.
"""TEENDŐLISTA (2026-12-02, Hermes 2. hullám) — verziózott teendőlista a hosszú, több lépéses munkához. EGY eszköz.

MIÉRT
-----
Egy ügynök, amelyik leírja a lépéseit és kipipálja őket, nem áll meg az ötből a harmadiknál azzal, hogy kész (az
OpenBot `update_plan`-jának indoka); a Hermes `todo_list`-je ugyanezt adja verzióval: minden írás növeli a verziót, a
régi verzióra épített írást a kliens elutasíthatja. A két minta EGY eszköz lett (cli-Claus döntése, 12-02, az
OpenBot-felmérés után: „egy eszköz legyen, ne kettő”).

HOGYAN
------
  * A LOGIKA a Hermes `TodoStore`-ja változatlanul (`atvett/hermes_agent/tools/todo_tool.py`): `{id, content, status,
    parent?}` elemek, a lista sorrendje a prioritás, egyszerre EGY `in_progress`, csere vagy `merge`, 256 elem és
    4000 karakter plafon, a lógó szülő és a kör levágva.
  * AZ ÁLLAPOT a futásé/beszélgetésé (az OpenBot mintája): folyamatonkénti memória, kulcsonként (`ugy:<id>`,
    `kor:<chat_id>`, `ugynok:<rid>:<ms>`), korlátos (LRU). ÚJ TÁBLA NINCS: minden válasz a TELJES listát és a verziót
    hordozza, így a lista a beszélgetésben is ott van; ha a hurok átadja az üzeneteit (`hidratal`), a tár a legutolsó
    `teendo`-eredményből áll vissza ÚJ verzió nélkül (a Hermes `_hydrate_todo_store`-ja + `restore`). A beszélgetésen
    kívüli, napokig tartó munka tartós terve a feladat-főkönyvé (`feladat_fokonyv` `terv`), nem ezé — második tár nem
    kell.
  * VERZIÓ-ÜTKÖZÉS: a `verzio` (a legutóbb látott verzió) megadásával az írás csak akkor megy át, ha közben senki nem
    írta át; különben HIBA a mostani verzióval („olvasd újra”) — a lista érintetlen.
  * ESZKÖZ-LÁBNYOM: egy halasztott (`defer_loading`) eszköz a Feldwebel rejtett `teendolista` kategóriájában; a
    `feladat_ugynokok` (feladat, ügynök, vita — a hosszú munka) betöltésekor a modell kérésére jön, az előtöltés
    kihagyja (`elotoltes_nelkul`). A MAG-ban nincs.

MIT AD: `ESZKOZ`, `KATEGORIA`, `eszkoz_definiciok()`, `eszkoz(args, kulcs=…)` / `kor_kulcs(kor)`, `hidratal(kulcs,
messages)`, `injekcio(kulcs)` (a tömörítés utáni visszaírás szövege), `TeendoTar` (a Faber és a munkasor is
használhatja, saját kulccsal).
"""
from __future__ import annotations

import json
import logging
import threading
from collections import OrderedDict
from typing import Any

import atvett  # noqa: F401 — az atvett/ a sys.path-ra kerül
from hermes_agent.tools.todo_tool import (MAX_TODO_RESULT_CHARS, TODO_SCHEMA, VALID_STATUSES, TodoStore,
                                          todo_tool, tool_error)

logger = logging.getLogger("teendolista")

ESZKOZ = "teendo"
KATEGORIA = "teendolista"
MAX_KULCS = 512

#: a Hermes TODO_SCHEMA leírása magyarul + az OpenBot költség-szabályai (shared/plan.ts UPDATE_PLAN_TOOL_DESCRIPTION)
LEIRAS = (
    "Teendőlista a több lépéses munkához (3+ lépés). Akkor használd, ha a feladat 3 vagy több lépés, vagy a Kommandant "
    "több feladatot ad; egy-két lépésben megválaszolható kérdésre SOHA. „Mind az N tétel” feladatnál minden tétel külön "
    "sor legyen, hogy egy se maradjon el némán. Paraméter nélkül hívva visszaadja a mostani listát.\n"
    "A lista sorrendje a prioritás. Egyszerre CSAK EGY elem lehet in_progress. A nagy szakaszokat bontsd alfeladatokra "
    "(parent). Egy elemet csak akkor jelölj completed-nek, ha a munka IGAZOLTAN kész (ahol lehet, ellenőrizve), soha "
    "szándék alapján. Ha valami nem sikerül, cancelled, és vegyél fel egy javított elemet. Mindig a teljes listát adja "
    "vissza a verzióval.\n"
    "Az első lépés ELŐTT írd meg; utána a frissítést a következő eszközhívásoddal EGYÜTT küldd, ne külön lépésként. A "
    "listát ne ismételd el szövegben. Ha a `verzio`-t megadod (a legutóbb látott verzió), és közben a lista "
    "megváltozott, az írás hibát ad: olvasd újra.")


def eszkoz_definiciok() -> list[dict]:
    """A `teendo` eszköz (OpenAI-alakú függvény-definíció, a Hermes paraméter-sémájával + `verzio`)."""
    p = json.loads(json.dumps(TODO_SCHEMA["parameters"]))
    p["properties"]["todos"]["description"] = "A beírandó elemek."
    p["properties"]["todos"]["items"]["properties"]["content"]["description"] = "A lépés leírása"
    p["properties"]["todos"]["items"]["properties"]["parent"]["description"] = (
        "Egy másik elem azonosítója: ez lesz az alfeladata. Felső szintű elemnél hagyd el.")
    p["properties"]["merge"]["description"] = ("true: a meglévő elemek frissítése azonosító szerint, az újak "
                                               "hozzáadása. false: a teljes lista cseréje egy friss tervre.")
    p["properties"]["verzio"] = {"type": "integer", "description": "A legutóbb látott verzió (ütközés-őr)."}
    return [{"type": "function", "function": {"name": ESZKOZ, "description": LEIRAS, "parameters": p}}]


class VerzioUtkozes(ValueError):
    """Az írás régi verzióra épült."""


class TeendoTar:
    """Kulcsonkénti Hermes-TodoStore-ok, folyamatonként, korlátosan (LRU). Szálbiztos."""

    def __init__(self, max_kulcs: int = MAX_KULCS):
        self._d: "OrderedDict[str, TodoStore]" = OrderedDict()
        self._max = max_kulcs
        self._zar = threading.Lock()

    def tar(self, kulcs: str) -> TodoStore:
        with self._zar:
            s = self._d.get(kulcs)
            if s is None:
                s = self._d[kulcs] = TodoStore()
            self._d.move_to_end(kulcs)
            while len(self._d) > self._max:
                self._d.popitem(last=False)
            return s

    def ir(self, kulcs: str, todos: list, *, merge: bool = False, verzio: int | None = None) -> dict:
        """Írás verzió-őrrel. → a pillanatkép {todos, revision}. Ütközésnél `VerzioUtkozes` (a lista érintetlen)."""
        s = self.tar(kulcs)
        with self._zar:
            most = s.snapshot()["revision"]
            if verzio is not None and int(verzio) != most:
                raise VerzioUtkozes(f"verzió-ütközés: a lista közben megváltozott (te a {int(verzio)}. verzióra "
                                    f"építettél, a mostani a {most}.) — olvasd újra (paraméter nélkül), és arra írj")
            s.write(todos, merge)
            return s.snapshot()

    def olvas(self, kulcs: str) -> dict:
        return self.tar(kulcs).snapshot()

    def torol(self, kulcs: str) -> None:
        with self._zar:
            self._d.pop(kulcs, None)


_TAR = TeendoTar()


def tar() -> TeendoTar:
    return _TAR


def kor_kulcs(kor: dict | None) -> str:
    """A Feldwebel-kör kulcsa: az ügy (a Coordinator köre — több végrehajtó kör egy listán), különben a beszélgetés."""
    k = kor if isinstance(kor, dict) else {}
    if k.get("ugy"):
        return f"ugy:{k['ugy']}"
    return f"kor:{k.get('chat_id') or k.get('szerep') or 'feldwebel'}"


def eszkoz(args: dict | None, *, kulcs: str = "", kor: dict | None = None, teendo_tar: TeendoTar | None = None) -> str:
    """A `teendo` eszköz: `todos` megadva → írás (csere vagy `merge`, `verzio`-őrrel), különben olvasás. → a Hermes
    `todo_tool` JSON-ja ({todos, revision, summary}); hibánál {"error": …}. Sosem dob."""
    t = teendo_tar or _TAR
    kulcs = kulcs or kor_kulcs(kor)
    a = args if isinstance(args, dict) else {}
    try:
        todos = a.get("todos")
        if todos is not None and a.get("verzio") is not None:
            if not isinstance(todos, list):
                return tool_error(f"a todos lista kell, nem {type(todos).__name__}")
            try:
                t.ir(kulcs, todos, merge=bool(a.get("merge")), verzio=int(a["verzio"]))
            except VerzioUtkozes as e:
                return json.dumps({"error": str(e), "revision": t.olvas(kulcs)["revision"]}, ensure_ascii=False)
            except ValueError as e:
                return tool_error(str(e))
            return todo_tool(None, store=t.tar(kulcs))
        return todo_tool(todos=todos, merge=bool(a.get("merge")), store=t.tar(kulcs))
    except Exception as e:  # noqa: BLE001
        logger.warning("teendolista: az eszköz hibával: %s", e)
        return tool_error(f"a teendőlista hibája: {type(e).__name__}")


def _tool_neve(tc: Any) -> str:
    fn = tc.get("function") if isinstance(tc, dict) else None
    return str((fn or {}).get("name") or (tc or {}).get("name") or "") if isinstance(tc, dict) else ""


def hidratal(kulcs: str, messages: list | None, *, teendo_tar: TeendoTar | None = None) -> bool:
    """A tár visszaállítása a beszélgetés legutolsó `teendo`-eredményéből, ÚJ verzió nélkül (a Hermes
    `_hydrate_todo_store` + `TodoStore.restore`-ja). A túl nagy (hamisított) eredményt eldobja. → történt-e."""
    t = teendo_tar or _TAR
    hivasok: set[str] = set()
    utolso = None
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                if _tool_neve(tc) == ESZKOZ:
                    hivasok.add(str(tc.get("id") or ""))
        elif m.get("role") == "tool" and str(m.get("tool_call_id") or "") in hivasok:
            utolso = m.get("content")
    if not isinstance(utolso, str) or len(utolso) > MAX_TODO_RESULT_CHARS:
        return False
    try:
        d = json.loads(utolso)
    except (TypeError, ValueError):
        return False
    if not isinstance(d, dict) or not isinstance(d.get("todos"), list):
        return False
    try:
        t.tar(kulcs).restore(d["todos"], revision=d.get("revision") or 0)
        return True
    except ValueError:
        return False


def injekcio(kulcs: str, *, teendo_tar: TeendoTar | None = None) -> str | None:
    """A tömörítés utáni visszaírás szövege (csak a nyitott elemek; a Hermes `format_for_injection`-je)."""
    return (teendo_tar or _TAR).tar(kulcs).format_for_injection()


__all__ = ["ESZKOZ", "KATEGORIA", "LEIRAS", "TeendoTar", "VerzioUtkozes", "VALID_STATUSES", "eszkoz",
           "eszkoz_definiciok", "hidratal", "injekcio", "kor_kulcs", "tar"]
