# Forrás: hermes-agent agent/subagents/{config,spawn,child_run,registry,results,redaction,auto_resume}.py @ 90f5ed2 (MIT) — a fegyelem (szerep, mélység 1, 10 gyerek, zárt hibázás, takarítás, eredmény-séma, kitakarás) és az auto_resume a Bridge alügynökeire (ai_task, feladat-ügynök lánc, Pyramid-vita); a tár Postgres (pgtar), a gateway/profil/SQLite rész kimaradt.
"""ALÜGYNÖK-FEGYELEM (2026-12-02, Hermes 2. hullám) — ki indíthat alügynököt, hányat, milyen mélyen, és mi lesz, ha elbukik.

MIÉRT
-----
A Bridge sok helyen indít alügynököt: az `ai_task` (Kimi, DeepSeek, GLM, Leutnant egy háttérszálon), a feladat-ügynök
`utasit`-ja (a lánc), a Coordinator átadásai, a Pyramid-vita szólói és parancs-tételei. A Hermes Agent fegyelme ezt
szabályozza, és ezt vesszük át:
  * SZEREPEK: levél (`leaf`) — nem indíthat; karmester (`orchestrator`) — indíthat. A szerep a MÉLYSÉGBŐL jön, nem a
    modell kéréséből (a Hermes: „capability is depth-derived”).
  * MÉLYSÉGKORLÁT 1: a fő ügynök (0) gyereke (1) már levél — unoka nincs. Minden szint megsokszorozza a költséget.
  * LEGFELJEBB 10 GYEREK egyszerre egy szülőnél; a túl nagy köteget ELUTASÍTJA (nem sorba állítja).
  * ZÁRT HIBÁZÁS: a gyerek bukása a szülőnél kimondott bukás (egy eredmény-bejegyzés `status: failed`-del), és a
    gyerek saját gyerekei leállnak (takarítás). A fegyelem saját hibája elutasítás, nem átengedés.
  * EREDMÉNY-SÉMA: a Hermes bejegyzése (task_index, status, summary, exit_reason, duration_seconds, model, error…),
    kitakarva (`hopsz.kitakar`: a titkok soha nem mennek tovább a szülőnek és a naplónak).
  * AUTO-RESUME: a megállt (újraindulás, szolgáltatói korlát) alügynök EMBER NÉLKÜL folytatódik, amíg a szülő akarja:
    legfeljebb 2 automatikus próba (a próba a futás ELŐTT számít, így egy újraindulást okozó folytatás sem pöröghet),
    határidő az első megállástól (alap 360 perc), egy bukás-jelentés a végén; a szülő leállítása lemondja.

HOGYAN (egy-egy hívási pont)
----------------------------
  * `ai_task` (server.py): `ai_task_elott(locals())` — mélység + gyereklimit + szünet, az args a folytatáshoz;
    `_ai_task_kor`: `szalban(...)` — a szál a gyerek mélységén fut, nyilvántartva; ha kivétellel áll meg, az `ai_tasks`
    sora AZONNAL bukott (eddig egy óráig „fut” maradt), és ha be van kapcsolva, a folytatás rekordja is.
  * feladat-ügynök (`feladat_ugynok.hatterben`): `indithat` + `kontextus` — a lánc (`lanc`) a mélység.
  * Pyramid-vita (`pyramid.vita.letrehoz`): `indithat("vita", gyerekek=len(resztvevok))`.
  * Az auto-resume a cron-hurokban (`cron_lepes`), az `ai_task`-ra: a Coordinator nyitott ügyének résztvevője a
    szülő, aki „akarja”; a folytatás ugyanazokkal az args-okkal új feladat, és az ügy résztvevője átkötődik.

KAPCSOLÓK
  * `ALUGYNOK_FEGYELEM` = `ki` | `arnyek` (ALAP) | `be`. Árnyékban a nyilvántartás, a mélység-kontextus, a zárt
    hibázás és a takarítás fut (csak tényleges bukásra hat), a KORLÁTOK (mélység, 10 gyerek, szünet) csak a naplóba
    kerülnek. Miért: a mai feladat-ügynök lánc 3 hosszú lehet (A → B → C, `MAX_LANC`), a Hermes-mélység ezt A → B-re
    vágja — ez a Kommandant döntése. Be-módban a korlátok élnek.
  * `ALUGYNOK_MAX_MELYSEG` (alap 1), `ALUGYNOK_MAX_GYEREK` (alap 10), `ALUGYNOK_SZUNET=1` (új indítás nincs).
  * `ALUGYNOK_FOLYTATAS=be` — az auto-resume (alap KI, mint a Hermesben: `delegation.auto_resume` opt-in).
    `ALUGYNOK_FOLYTATAS_HATARIDO_PERC` (alap 360).

TÁR: a folytatás rekordjai Postgresben (`alugynok_folytatas`, a `pgtar.sema` magától létrehozza); teszt alatt és DSN
nélkül memória. Az élő gyerekek nyilvántartása folyamaton belüli (a Hermes `_active_subagents`-e).
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable

import pgtar

logger = logging.getLogger("alugynok")

MODOK = ("ki", "arnyek", "be")
MAX_DEPTH = 1                                   # a Hermes MAX_DEPTH-e: szülő (0) → gyerek (1)
_DEFAULT_MAX_CONCURRENT_CHILDREN = 10           # a Hermes _DEFAULT_MAX_CONCURRENT_CHILDREN-e
SUBAGENT_FAILURE_STATUSES = frozenset({"failed", "error", "timeout"})
_RESULT_METADATA = frozenset({"task_index", "model", "group", "_child_role", "status", "exit_reason", "subagent_id",
                              "fajta", "duration_seconds"})


def mod() -> str:
    m = (os.environ.get("ALUGYNOK_FEGYELEM") or "arnyek").strip().lower()
    if m in ("0", "off", "nem", "false"):
        return "ki"
    if m in ("1", "on", "igen", "true", "eles"):
        return "be"
    return m if m in MODOK else "arnyek"


def _env_int(nev: str, alap: int, also: int) -> int:
    try:
        return max(also, int(os.environ.get(nev) or alap))
    except (TypeError, ValueError):
        logger.warning("%s nem egész szám; az alap (%d) marad", nev, alap)
        return alap


def max_melyseg() -> int:
    """A Hermes `_get_max_spawn_depth`-e: legalább 1, felső korlát nincs (minden szint sokszorozza a költséget)."""
    return _env_int("ALUGYNOK_MAX_MELYSEG", MAX_DEPTH, 1)


def max_gyerek() -> int:
    """A Hermes `_get_max_concurrent_children`-e: alap 10, legalább 1."""
    return _env_int("ALUGYNOK_MAX_GYEREK", _DEFAULT_MAX_CONCURRENT_CHILDREN, 1)


# ══ 1. A MÉLYSÉG ÉS A SZEREP (kontextusban) ═════════════════════════════════════════════════════════════════════════

_MELYSEG: contextvars.ContextVar[int] = contextvars.ContextVar("alugynok_melyseg", default=0)
_SZULO: contextvars.ContextVar[str] = contextvars.ContextVar("alugynok_szulo", default="")
_HIVAS: contextvars.ContextVar[dict | None] = contextvars.ContextVar("alugynok_hivas", default=None)


def melyseg() -> int:
    """A futó ügynök mélysége (0: fő ügynök — a Feldwebel köre, egy MCP-kérés, egy cron-futás)."""
    return _MELYSEG.get()


def szulo_azon() -> str:
    """A futó ügynök azonosítója, ha maga is alügynök; különben a fő ügynök köre (a nyom beszélgetése, pl. a Feldwebel
    egy Telegram-beszélgetése — a Hermes szülő-sessionje), és ha az sincs (cron), „fo”."""
    sajat = _SZULO.get()
    if sajat:
        return sajat
    try:
        import nyom
        gy = nyom.aktiv()
        b = getattr(getattr(gy, "nyom", None), "beszelgetes", "") if gy is not None else ""
        return f"kor:{b}" if b else "fo"
    except Exception:  # noqa: BLE001
        return "fo"


def szerep(d: int | None = None) -> str:
    """`orchestrator`, ha ezen a mélységen még indíthat; különben `leaf` (a Hermes effective_role-ja)."""
    d = melyseg() if d is None else d
    return "orchestrator" if d < max_melyseg() else "leaf"


# ══ 2. AZ ÉLŐ GYEREKEK (a Hermes registry-je) ══════════════════════════════════════════════════════════════════════

@dataclass
class Gyerek:
    azon: str
    szulo: str
    fajta: str
    cel: str
    melyseg: int
    szerep: str
    indult: float = field(default_factory=time.time)
    feladat: Any = None                             # asyncio.Task, ha van
    loop: Any = None
    leallitva: threading.Event = field(default_factory=threading.Event)
    allapot: str = "fut"

    def nezet(self) -> dict:
        return {"azon": self.azon, "szulo": self.szulo, "fajta": self.fajta, "cel": self.cel[:200],
                "melyseg": self.melyseg, "szerep": self.szerep, "allapot": self.allapot,
                "mp": round(time.time() - self.indult, 1)}


_ELO: dict[str, Gyerek] = {}
_ELO_ZAR = threading.Lock()
_SZUNET = threading.Event()


def szunet(be: bool | None = None) -> bool:
    """A kezelő vészféke (Hermes: `set_spawn_paused`): ÚJ indítás nincs; a futók maradnak. `ALUGYNOK_SZUNET=1` is."""
    if be is True:
        _SZUNET.set()
    elif be is False:
        _SZUNET.clear()
    return _SZUNET.is_set() or (os.environ.get("ALUGYNOK_SZUNET") or "").strip().lower() in ("1", "be", "igen", "true")


def elo_gyerekek(szulo: str | None = None) -> list[dict]:
    with _ELO_ZAR:
        return [g.nezet() for g in _ELO.values() if szulo is None or g.szulo == szulo]


def _elo_szama(szulo: str) -> int:
    with _ELO_ZAR:
        return sum(1 for g in _ELO.values() if g.szulo == szulo and g.allapot == "fut")


def regisztral(fajta: str, azon: str, *, szulo: str | None = None, melyseg_: int | None = None,
               cel: str = "") -> Gyerek:
    """Egy gyerek a nyilvántartásba. `melyseg_`: a GYEREK mélysége (alap: a mostani + 1)."""
    d = (melyseg() + 1) if melyseg_ is None else int(melyseg_)
    g = Gyerek(azon=str(azon), szulo=str(szulo or szulo_azon()), fajta=str(fajta), cel=str(cel or ""), melyseg=d,
               szerep=szerep(d))
    with _ELO_ZAR:
        _ELO[g.azon] = g
    return g


def kiregisztral(azon: str, allapot: str = "kesz") -> None:
    with _ELO_ZAR:
        g = _ELO.pop(str(azon), None)
    if g is not None:
        g.allapot = allapot


def takarit(szulo: str, *, ok: str = "a szülő leállt") -> int:
    """A szülő élő gyerekeinek leállítása (a Hermes interrupt-propagációja és `_close_child`-ja): a feladatuk megszakad,
    a szálaik leállás-jelet kapnak (kooperatív). → hány gyerek. Sosem dob."""
    with _ELO_ZAR:
        gyerekek = [g for g in _ELO.values() if g.szulo == str(szulo)]
    for g in gyerekek:
        try:
            g.leallitva.set()
            t, loop = g.feladat, g.loop
            if t is not None and not t.done():
                if loop is not None and loop.is_running():
                    loop.call_soon_threadsafe(t.cancel)
                else:
                    t.cancel()
            takarit(g.azon, ok=ok)              # az unokák is (ha a mélység-őr árnyékban engedte)
        except Exception as e:  # noqa: BLE001
            logger.warning("alugynok: a gyerek (%s) nem állítható le: %s", g.azon, e)
    if gyerekek:
        logger.info("alugynok: %d gyerek leállítva (%s): %s", len(gyerekek), ok, ", ".join(g.azon for g in gyerekek))
    return len(gyerekek)


# ══ 3. AZ INDÍTÁS ENGEDÉLYE (mélység, gyereklimit, szünet — zárt hibázás) ══════════════════════════════════════════

#: a Hermes elutasító szövegei magyarul (a jelentésük változatlan)
SZUNET_SZOVEG = ("Az alügynök-indítás szünetel (a kezelő vészféke, `ALUGYNOK_SZUNET`). A futó alügynökök maradnak; "
                 "újat indítani csak a szünet feloldása után lehet.")
MELYSEG_SZOVEG = ("Az alügynök-indítás mélységkorlátja elérve (mélység={d}, legfeljebb={m}). Ez a munka maga is "
                  "alügynök: a feladatot végezd el magad ebben a körben. Mélyebb láncot csak a Kommandant engedhet "
                  "(`ALUGYNOK_MAX_MELYSEG`) — kemény plafon nincs, de minden szint megsokszorozza a költséget.")
TUL_SOK_SZOVEG = ("Túl sok feladat: {n} jött, de egyszerre legfeljebb {m} alügynök futhat. Csökkentsd a feladatok "
                  "számát, vagy bontsd több hívásra.")
KAPACITAS_SZOVEG = ("Az alügynök-kapacitás betelt ({elo} fut, legfeljebb {m}). Várd meg, amíg egy végez (az eredménye "
                    "megjön), vagy végezd el ezt a részt magad.")


def _indok(fajta: str, gyerekek: int, szulo: str, d: int) -> str | None:
    if szunet():
        return SZUNET_SZOVEG
    if d >= max_melyseg():
        return MELYSEG_SZOVEG.format(d=d, m=max_melyseg())
    m = max_gyerek()
    if gyerekek > m:
        return TUL_SOK_SZOVEG.format(n=gyerekek, m=m)
    elo = _elo_szama(szulo)
    if elo + gyerekek > m:
        return KAPACITAS_SZOVEG.format(elo=elo, m=m)
    return None


def indithat(fajta: str, *, gyerekek: int = 1, szulo: str | None = None, melyseg_: int | None = None) -> str | None:
    """Indíthat-e a hívó `gyerekek` alügynököt. → None (mehet) vagy a kimondott elutasítás. `melyseg_`: a SZÜLŐ
    mélysége (alap: a mostani kontextusé; −1: nincs szülő-ügynök, például a cron). Árnyékban a tiltás csak a naplóba
    megy (None). ZÁRT HIBÁZÁS: a fegyelem saját hibája be-módban elutasítás."""
    if mod() == "ki":
        return None
    try:
        d = melyseg() if melyseg_ is None else int(melyseg_)
        if d < 0:
            ok = SZUNET_SZOVEG if szunet() else None
        else:
            ok = _indok(str(fajta), max(1, int(gyerekek)), str(szulo or szulo_azon()), d)
    except Exception as e:  # noqa: BLE001
        logger.error("alugynok: az engedély hibával (zárt hibázás): %s", e, exc_info=True)
        ok = f"az alügynök-fegyelem hibája (zárt hibázás): {type(e).__name__}"
    if ok and mod() != "be":
        logger.info("alugynok (árnyék): %s indítását elutasítaná: %s", fajta, ok)
        return None
    if ok:
        logger.info("alugynok: %s indítása elutasítva: %s", fajta, ok)
    return ok


# ══ 4. AZ EREDMÉNY-BEJEGYZÉS ÉS A KITAKARÁS (results / redaction) ═════════════════════════════════════════════════

def _kitakar(s) -> str:
    try:
        import hopsz
        return hopsz.kitakar(str(s or ""))
    except Exception:  # noqa: BLE001 — zárt: a kitakarás hibájánál a szöveg nem megy tovább
        return "[a kitakarás nem érhető el]"


def kitakar_ertek(v: Any, _mely: int = 0) -> Any:
    """JSON-alakú gyerek-kimenet kitakarva (a Hermes `redact_child_value`-ja): a túl mély vagy ismeretlen érték nem
    megy tovább."""
    if _mely > 64:
        return "[túl mély]"
    if isinstance(v, str):
        return _kitakar(v)
    if isinstance(v, dict):
        return {_kitakar(k): kitakar_ertek(x, _mely + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [kitakar_ertek(x, _mely + 1) for x in v]
    if v is None or isinstance(v, (bool, int, float)):
        return v
    return "[nem továbbítható érték]"


def kitakar_eredmeny(eredmeny: dict) -> dict:
    """A bejegyzés kitakarva; a gépi metaadat (index, állapot, modell, idő) érintetlen (a Hermes `redact_child_result`)."""
    return {k: (v if k in _RESULT_METADATA else kitakar_ertek(v)) for k, v in (eredmeny or {}).items()}


def eredmeny_bejegyzes(*, azon: str, fajta: str, status: str, osszegzes: str = "", hiba: str = "",
                       index: int = 0, mp: float = 0.0, modell: str | None = None, exit_reason: str | None = None,
                       hiba_ok: str | None = None) -> dict:
    """A szülőnek látható bejegyzés (a Hermes `_build_result_entry` szerződése, a Bridge mezőivel), kitakarva.
    `status`: completed | failed | interrupted | timeout. A strukturált bukás mindig győz az összegzés jelenlétén."""
    status = status if status in ("completed", "failed", "interrupted", "timeout") else "failed"
    if status == "completed" and not str(osszegzes or "").strip():
        status = "failed"
    e = {"task_index": int(index), "subagent_id": str(azon), "fajta": str(fajta), "status": status,
         "summary": osszegzes or "", "duration_seconds": round(float(mp or 0), 2), "model": modell,
         "exit_reason": exit_reason or {"completed": "completed", "failed": "error", "interrupted": "interrupted",
                                        "timeout": "timeout"}[status]}
    if status in SUBAGENT_FAILURE_STATUSES or status == "interrupted":
        e["error"] = hiba or "Az alügynök nem adott választ."
        if hiba_ok:
            e["failure_reason"] = hiba_ok
    return kitakar_eredmeny(e)


# ══ 5. A GYEREK FUTÁSA (kontextus, nyilvántartás, zárt hibázás, takarítás) ════════════════════════════════════════

@contextmanager
def gyerek(fajta: str, azon: str, *, szulo: str | None = None, melyseg_: int | None = None, cel: str = "",
           hibanal: Callable[[dict], Any] | None = None, elnyel: bool = False):
    """Egy alügynök futása: a GYEREK mélységén és azonosítójával a kontextusban, a nyilvántartásban. Ha kivétellel áll
    meg: a szülő EGY bukott bejegyzést kap (`hibanal`), a gyerek saját gyerekei leállnak, és (`elnyel` nélkül) a
    kivétel továbbmegy. Kikapcsolt fegyelemnél csak a futás."""
    if mod() == "ki":
        yield None
        return
    g = regisztral(fajta, azon, szulo=szulo, melyseg_=melyseg_, cel=cel)
    t1, t2 = _MELYSEG.set(g.melyseg), _SZULO.set(g.azon)
    t0 = time.monotonic()
    try:
        yield g
        g.allapot = "kesz"
    except BaseException as e:
        megszakitas = isinstance(e, (asyncio.CancelledError, KeyboardInterrupt, SystemExit))
        g.allapot = "leallitva" if megszakitas else "bukott"
        takarit(g.azon, ok="a szülő alügynök elbukott")
        if hibanal is not None:
            try:
                hibanal(eredmeny_bejegyzes(azon=g.azon, fajta=g.fajta, status="interrupted" if megszakitas else "failed",
                                           hiba=f"{type(e).__name__}: {str(e)[:500]}", mp=time.monotonic() - t0))
            except Exception as he:  # noqa: BLE001
                logger.error("alugynok: a bukás nem jutott el a szülőhöz (%s): %s", g.azon, he)
        if megszakitas or not elnyel:
            raise
        logger.error("alugynok: %s (%s) kivétellel állt meg: %s", g.azon, g.fajta, e)
    finally:
        _MELYSEG.reset(t1)
        _SZULO.reset(t2)
        kiregisztral(g.azon, g.allapot)


def kontextus(fajta: str, azon: str, *, melyseg_: int, szulo: str | None = None, cel: str = "") -> contextvars.Context:
    """ÚJ, üres kontextus (mint a `contextvars.Context()`) a gyerek mélységével és azonosítójával — a
    `loop.create_task(..., context=...)`-nak. A nyilvántartást a `csatol` teszi."""
    ctx = contextvars.Context()
    if mod() != "ki":
        ctx.run(_MELYSEG.set, int(melyseg_))
        ctx.run(_SZULO.set, str(azon))
    return ctx


def csatol(fajta: str, azon: str, task, *, szulo: str | None = None, melyseg_: int | None = None,
           cel: str = "", hibanal: Callable[[dict], Any] | None = None) -> None:
    """Egy már elindított asyncio-feladat a nyilvántartásba; a végén kikerül, kivételnél a szülő bukott bejegyzést kap
    (`hibanal`) és a gyerek gyerekei leállnak. Sosem dob."""
    if mod() == "ki":
        return
    try:
        g = regisztral(fajta, azon, szulo=szulo, melyseg_=melyseg_, cel=cel)
        g.feladat = task
        try:
            g.loop = task.get_loop()
        except Exception:  # noqa: BLE001
            g.loop = None
        t0 = time.monotonic()

        def _vege(t, g=g):
            hiba = None
            if t.cancelled():
                allapot = "leallitva"
            else:
                hiba = t.exception()
                allapot = "bukott" if hiba is not None else "kesz"
            with _ELO_ZAR:
                if _ELO.get(g.azon) is g:
                    _ELO.pop(g.azon, None)
            g.allapot = allapot
            if hiba is not None:
                takarit(g.azon, ok="a szülő alügynök elbukott")
                if hibanal is not None:
                    try:
                        hibanal(eredmeny_bejegyzes(azon=g.azon, fajta=g.fajta, status="failed",
                                                   hiba=f"{type(hiba).__name__}: {str(hiba)[:500]}",
                                                   mp=time.monotonic() - t0))
                    except Exception as he:  # noqa: BLE001
                        logger.error("alugynok: a bukás nem jutott el a szülőhöz (%s): %s", g.azon, he)
        task.add_done_callback(_vege)
    except Exception as e:  # noqa: BLE001
        logger.warning("alugynok: a feladat nem csatolható (%s): %s", azon, e)


# ══ 6. AZ AI_TASK HORGAI (server.py) ═══════════════════════════════════════════════════════════════════════════════

def _ai_task_gyerekek(hivas: dict) -> int:
    at = hivas.get("agent_tasks")
    if at:
        try:
            d = json.loads(at) if isinstance(at, str) else at
            if isinstance(d, dict):
                return max(1, len(d))
        except (TypeError, ValueError):
            return 1
    return 4 if hivas.get("leutnanttal") else 3


def ai_task_elott(hivas: dict) -> str | None:
    """Az `ai_task` első sora: a `locals()` (a paraméterek). → hiba-JSON (elutasítva) vagy None. A hívás paraméterei
    a kontextusba kerülnek (a folytatáshoz: a `szalban` innen veszi). Sosem dob."""
    try:
        args = {}
        for k, v in dict(hivas or {}).items():
            if k.startswith("_"):
                continue
            try:
                json.dumps(v)               # csak a JSON-ként tárolható paraméter (a folytatás ebből indít újra)
            except (TypeError, ValueError):
                continue
            args[k] = v
        _HIVAS.set(args)
        ok = indithat("ai_task", gyerekek=_ai_task_gyerekek(args))
        return json.dumps({"error": ok, "alugynok": {"melyseg": melyseg(), "szerep": szerep()}},
                          ensure_ascii=False) if ok else None
    except Exception as e:  # noqa: BLE001 — a régi út nem állhat meg a horog miatt
        logger.warning("alugynok: az ai_task előtti horog hibával: %s", e)
        return None


def ai_task_bukott(get_db, task_id: int) -> Callable[[dict], None]:
    """Zárt hibázás az `ai_tasks` sorára: a szál kivétele után a sor AZONNAL `failed` (`error_code=alugynok_hiba`), nem
    marad egy óráig „fut”-ban. A hívó (a Coordinator, a `read_task_results`) így a bukást látja."""
    def _bukott(bejegyzes: dict) -> None:
        conn = get_db()
        try:
            conn.execute("UPDATE ai_tasks SET status = 'failed', error_code = ?, completed_at = ? WHERE id = ? "
                         "AND status IN ('pending', 'running')",
                         ("alugynok_hiba", time.strftime("%Y-%m-%dT%H:%M:%S"), int(task_id)))
            conn.commit()
        finally:
            conn.close()
        logger.error("alugynok: az ai_task #%s bukott (zárt hibázás): %s", task_id, bejegyzes.get("error"))
    return _bukott


def szalban(fut: Callable[[], Any], fajta: str, azon, *, cel: str = "",
            hibanal: Callable[[dict], Any] | None = None) -> Callable[[], Any]:
    """Egy háttérszál célfüggvénye gyerekként. A szál nem örökli a hívó kontextusát, ezért a szülő mélysége, azonosítója
    és a hívás paraméterei MOST kerülnek rögzítésre (a kérés kontextusában), és a szálban állnak be. A szál kivétele a
    szülőnél bukás (`hibanal`), nem csend. Ha a folytatás be van kapcsolva, a rekordja is itt születik."""
    if mod() == "ki":
        return fut
    szulo, d, args = szulo_azon(), melyseg() + 1, dict(_HIVAS.get() or {})
    gyerek_azon = f"{fajta}:{azon}"

    def _szal():
        if folytatas_be() and args:
            _biztos(nyilvantart, gyerek_azon, fajta=fajta, szulo=szulo, cel=cel, args=args)
        try:
            with gyerek(fajta, gyerek_azon, szulo=szulo, melyseg_=d, cel=cel, hibanal=hibanal, elnyel=True):
                fut()
        finally:
            if folytatas_be() and args:
                _biztos(kesz, gyerek_azon)
    return _szal


def _biztos(fv, *a, **kw):
    try:
        return fv(*a, **kw)
    except Exception as e:  # noqa: BLE001
        logger.warning("alugynok: %s kimaradt: %s", getattr(fv, "__name__", "?"), e)
        return None


# ══ 7. AUTO-RESUME (a Hermes agent/subagents/auto_resume.py-ja) ════════════════════════════════════════════════════

AUTO_AT, AUTO_ON_BOOT = "auto_at", "auto_on_boot"
MAX_AUTO_ATTEMPTS = 2
DEFAULT_DEADLINE_MINUTES = 360
SUPERSEDED = "superseded"
#: ezek a visszautasítások semmit nem futtattak, és egy későbbi körben sikerülhetnek: a próba visszajár
_TRANSIENT_REFUSALS = ("még fut", "folyamatban", "szünetel", "kapacitás", "still running", "paused", "capacity")


def folytatas_be() -> bool:
    """`ALUGYNOK_FOLYTATAS` (opt-in, alap KI — a Hermes `delegation.auto_resume`-ja)."""
    return (os.environ.get("ALUGYNOK_FOLYTATAS") or "").strip().lower() in ("1", "be", "igen", "true", "on")


def _deadline_s() -> float:
    try:
        return max(0.0, float(os.environ.get("ALUGYNOK_FOLYTATAS_HATARIDO_PERC") or DEFAULT_DEADLINE_MINUTES)) * 60
    except (TypeError, ValueError):
        return DEFAULT_DEADLINE_MINUTES * 60.0


_INDULAS = time.time()


def _owner_identity() -> dict:
    """A folyamat azonossága (pid + indulási idő: az újrahasznosított pid más idővel jön)."""
    return {"owner_pid": os.getpid(), "owner_started_at": round(_INDULAS, 3)}


SEMA = """
CREATE TABLE IF NOT EXISTS alugynok_folytatas (
    azon      text PRIMARY KEY,
    allapot   text NOT NULL,
    adat      jsonb NOT NULL,
    frissitve timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS alugynok_folytatas_allapot ON alugynok_folytatas (allapot)"""


class MemFolytatasTar:
    def __init__(self):
        self._d: dict[str, dict] = {}
        self._zar = threading.Lock()

    def olvas(self, azon: str) -> dict | None:
        with self._zar:
            r = self._d.get(azon)
            return json.loads(json.dumps(r)) if r is not None else None

    def lista(self, allapotok: tuple = ()) -> list[dict]:
        with self._zar:
            return [json.loads(json.dumps(r)) for r in self._d.values() if not allapotok or r["state"] in allapotok]

    def modosit(self, azon: str, fv: Callable[[dict | None], dict | None]) -> dict | None:
        """EGY tranzakció: olvas, a függvény dönt (None: nincs írás), ír. A Hermes CAS-írásainak helyén."""
        with self._zar:
            regi = self._d.get(azon)
            uj = fv(json.loads(json.dumps(regi)) if regi is not None else None)
            if uj is None:
                return None
            self._d[azon] = json.loads(json.dumps(uj))
            return json.loads(json.dumps(uj))


class PgFolytatasTar:
    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def olvas(self, azon: str) -> dict | None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "alugynok_folytatas", SEMA)
            r = k.execute("SELECT adat FROM alugynok_folytatas WHERE azon = %s", [azon]).fetchone()
        return r["adat"] if r else None

    def lista(self, allapotok: tuple = ()) -> list[dict]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "alugynok_folytatas", SEMA)
            if allapotok:
                sorok = k.execute("SELECT adat FROM alugynok_folytatas WHERE allapot = ANY(%s) ORDER BY frissitve",
                                  [list(allapotok)]).fetchall()
            else:
                sorok = k.execute("SELECT adat FROM alugynok_folytatas ORDER BY frissitve").fetchall()
        return [r["adat"] for r in sorok]

    def modosit(self, azon: str, fv: Callable[[dict | None], dict | None]) -> dict | None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "alugynok_folytatas", SEMA)
            r = k.execute("SELECT adat FROM alugynok_folytatas WHERE azon = %s FOR UPDATE", [azon]).fetchone()
            uj = fv(r["adat"] if r else None)
            if uj is None:
                return None
            k.execute("INSERT INTO alugynok_folytatas (azon, allapot, adat) VALUES (%s, %s, %s) ON CONFLICT (azon) "
                      "DO UPDATE SET allapot = EXCLUDED.allapot, adat = EXCLUDED.adat, frissitve = now()",
                      [azon, uj.get("state") or "?", pgtar.jsonb(uj)])
            # a lezárt rekord 14 nap után megy (a folytatható a határidőn belül úgyis eldől)
            k.execute("DELETE FROM alugynok_folytatas WHERE allapot IN ('done', 'gave_up', 'superseded', "
                      "'dismissed', 'failed') AND frissitve < now() - interval '14 days'")
            return uj


_MEM_TAR = MemFolytatasTar()
_TAR = None


def folytatas_tar():
    if _TAR is not None:
        return _TAR
    return PgFolytatasTar() if pgtar.van() else _MEM_TAR


def beallit_tar(tar=None) -> None:
    global _TAR
    _TAR = tar


def nyilvantart(azon: str, *, fajta: str, szulo: str, cel: str = "", args: dict | None = None,
                endpoint: str = "") -> dict | None:
    """Egy futó gyerek rekordja (a folytatáshoz kell: ki a szülő, mi volt a hívás). Az indító folyamat a gazdája."""
    def fv(regi):
        r = regi or {"subagent_id": azon, "auto_attempts": 0}
        return {**r, "subagent_id": azon, "fajta": fajta, "szulo": szulo, "goal": str(cel or "")[:500],
                "args": args if args is not None else r.get("args") or {}, "endpoint": endpoint or fajta,
                "state": "running", "started_at": time.time(), **_owner_identity()}
    return folytatas_tar().modosit(azon, fv)


def kesz(azon: str, *, ok: bool = True) -> dict | None:
    """A gyerek végzett (vagy elbukott): nem folytatható többé."""
    def fv(regi):
        if regi is None or regi.get("state") not in ("running", "claimed"):
            return None
        return {**regi, "state": "done" if ok else "failed", "ended_at": time.time()}
    return folytatas_tar().modosit(azon, fv)


def give_up_reason(record: dict, now: float | None = None, *, at: float | None = None) -> str | None:
    """Miért adja fel az ütemező (a próbák elfogytak, a határidő lejárt, vagy a következő próba azon túl lenne)."""
    if int(record.get("auto_attempts") or 0) >= MAX_AUTO_ATTEMPTS:
        return (f"{MAX_AUTO_ATTEMPTS} automatikus próba után feladta (az utolsó megállás: "
                f"{record.get('failure_reason') or record.get('outcome') or 'ismeretlen'})")
    elso = float(record.get("auto_first_stopped_at") or record.get("stopped_at") or time.time())
    deadline = elso + _deadline_s()
    if (now or time.time()) > deadline or (at is not None and at > deadline):
        return (f"feladta: az automatikus folytatás határideje ({_deadline_s() / 60:g} perc az első megállástól) "
                + ("lejárt" if at is None or (now or time.time()) > deadline else "a korlát feloldása előtt lejár"))
    return None


def megallt(azon: str, *, resume_mode: str = AUTO_ON_BOOT, ok: str = "", kovetkezo: float | None = None,
            stop_cause: str = "") -> dict | None:
    """A gyerek megállt (újraindulás, szolgáltatói korlát): folytatható rekord, és ha az ütemező folytatni fogja,
    `auto_promised` (a szülő ebből tudja, hogy nem kell újraindítania). A felhasználói leállítás NEM ilyen (`lemond`)."""
    most = time.time()

    def fv(regi):
        if regi is None or regi.get("state") in ("done", "failed", "dismissed", "gave_up"):
            return None
        r = {**regi, "state": "resumable", "resume_mode": resume_mode, "stopped_at": most,
             "auto_first_stopped_at": regi.get("auto_first_stopped_at") or most,
             "failure_reason": ok or regi.get("failure_reason") or "", "stop_cause": stop_cause or ok,
             "next_attempt_at": kovetkezo}
        # a megígért, de most az utolsó esélyét elhasznált rekord is „ígért” marad: az ütemező adja az EGY bukás-jelentését
        r["auto_promised"] = bool(folytatas_be() and (not give_up_reason(r, at=kovetkezo) or regi.get("auto_promised")))
        return r
    return folytatas_tar().modosit(azon, fv)


def lemond(azon: str | None = None, *, szulo: str | None = None, ok: str = "a szülője leállította") -> int:
    """A szülő már nem akarja (leállította, lezárta): a rekord `superseded` (megmarad, kézzel folytatható), az
    ütemező nem ébreszti fel. → hány rekord."""
    n = 0
    for r in folytatas_tar().lista(("running", "resumable", "claimed")):
        if (azon and r.get("subagent_id") == azon) or (szulo and r.get("szulo") == szulo):
            if folytatas_tar().modosit(r["subagent_id"], lambda x: {**x, "state": SUPERSEDED, "note": ok}
                                       if x and x.get("state") in ("running", "resumable", "claimed") else None):
                n += 1
    return n


def boot(most: float | None = None) -> list[str]:
    """Induláskor: a futó rekordok, amelyeket egy MÁSIK (elhalt) folyamat futtatott → megállt (AUTO_ON_BOOT, a kimenet
    ismeretlen). → az azonosítók."""
    me = _owner_identity()
    ki = []
    for r in folytatas_tar().lista(("running", "claimed")):
        if (r.get("owner_pid"), r.get("owner_started_at")) == (me["owner_pid"], me["owner_started_at"]):
            continue
        if megallt(r["subagent_id"], resume_mode=AUTO_ON_BOOT, ok="újraindulás", stop_cause="gateway_shutdown"):
            ki.append(r["subagent_id"])
    return ki


def _cause(record: dict) -> str:
    if record.get("resume_mode") == AUTO_AT:
        return f"egy szolgáltatói korlát ({record.get('failure_reason') or 'rate_limit'})"
    if record.get("stop_cause") in ("gateway_shutdown", "újraindulás"):
        return "a Bridge újraindulása (élesítés)"
    return "az őt futtató folyamat összeomlása (a kimenet ismeretlen)"


def resume_message(record: dict) -> str:
    """A folytatás üzenete (a Hermes `resume_message`-e magyarul, a jelentés változatlan)."""
    return (f"A futásodat {_cause(record)} állította meg; folytasd ott, ahol abbahagytad. Mielőtt bármit újrafuttatnál, "
            "aminek mellékhatása van, nézd meg a legutóbbi eszközhívásod hatását (kódnál a git status-t is). Ha a "
            "legutóbbi eszközhívásodnak nincs rögzített eredménye, és nem tudod megállapítani, hogy lefutott-e, NE "
            "ismételd meg: a választ kezdd így: „ELAKADT:”, és nevezd meg azt az eszközhívást.")


def _due(record: dict, now: float) -> bool:
    if record.get("resume_mode") == AUTO_AT:
        return isinstance(record.get("next_attempt_at"), (int, float)) and now >= float(record["next_attempt_at"])
    me = _owner_identity()
    return (record.get("owner_pid"), record.get("owner_started_at")) != (me["owner_pid"], me["owner_started_at"])


def _blocked(record: dict) -> str | None:
    if record.get("auto_off"):
        return f"nem folytatódik automatikusan: {record['auto_off']}"
    if int(record.get("auto_attempts") or 0) >= MAX_AUTO_ATTEMPTS:
        return (f"{MAX_AUTO_ATTEMPTS} automatikus próba elfogyott (az utolsó megállás: "
                f"{record.get('failure_reason') or 'ismeretlen'}); kézzel folytatható")
    if not record.get("auto_promised"):
        return "a megállása nem ígért automatikus folytatást; kézzel folytatható"
    return None


def _verdict(record: dict, now: float, szulo_akarja: Callable[[dict], str | None]) -> tuple[str, Any]:
    """(fajta, adat): wait | never (megjegyzés) | give_up (ok) | supersede (ok) | run."""
    if record.get("auto_gave_up"):
        return "wait", None
    promised = bool(record.get("auto_promised"))
    if promised and (reason := give_up_reason(record, now)):
        return "give_up", reason
    if not _due(record, now):
        return "wait", None
    if blocked := _blocked(record):
        return ("give_up" if promised else "never"), blocked
    try:
        reason = szulo_akarja(record)
    except Exception as e:  # noqa: BLE001 — zárt: ha nem tudjuk, akarja-e, nem ébresztjük fel
        reason = f"a szülő állapota nem olvasható ({type(e).__name__})"
    if reason:
        return "supersede", reason
    return "run", None


def _claim(record: dict) -> dict | None:
    """EGY írás: csak a még `resumable` (és ugyanannyi próbánál álló) rekordot foglalja, és a próbát a futás ELŐTT
    elkölti — egy folytatás, ami megöli a folyamatot, sem pöröghet újraindulásokon át."""
    attempts = int(record.get("auto_attempts") or 0)

    def fv(regi):
        if regi is None or regi.get("state") != "resumable" or int(regi.get("auto_attempts") or 0) != attempts:
            return None
        # a gazda mezői a rekordé (a folyamaté, amelyik FUTTATTA); a foglalás csak a saját mezőit írja
        return {**regi, "state": "claimed", "auto_attempts": attempts + 1, "auto_claim": True,
                "claimed_by": _owner_identity()}
    return folytatas_tar().modosit(record["subagent_id"], fv)


def _settle_refusal(record: dict, error: str) -> None:
    """A semmit nem futtató visszautasítás: a foglalás visszamegy; átmeneti oknál a próba visszajár, más oknál az
    automatikus folytatás véget ér (a rekord kézzel folytatható marad)."""
    atmeneti = any(w in error for w in _TRANSIENT_REFUSALS)

    def fv(regi):
        if regi is None or regi.get("state") != "claimed":
            return None
        r = {**regi, "state": "resumable", "auto_claim": False, "note": f"automatikus folytatás visszautasítva: "
                                                                       f"{error}"[:500]}
        if atmeneti:
            r["auto_attempts"] = max(0, int(regi.get("auto_attempts") or 1) - 1)
        else:
            r["auto_off"] = error[:300]
        return r
    folytatas_tar().modosit(record["subagent_id"], fv)


def _give_up(record: dict, reason: str, jelent: Callable[[dict, str], Any] | None) -> bool:
    """EGY bukás-jelentés a szülőnek: előbb a rekord (`auto_gave_up`), utána a jelentés — így kétszer soha."""
    def fv(regi):
        if regi is None or regi.get("auto_gave_up"):
            return None
        return {**regi, "state": "gave_up", "auto_gave_up": reason}
    if folytatas_tar().modosit(record["subagent_id"], fv) is None:
        return False
    if jelent is not None:
        try:
            jelent(record, f"automatikus folytatás: {reason}")
        except Exception as e:  # noqa: BLE001
            logger.error("alugynok: a feladás jelentése bukott (%s): %s", record.get("subagent_id"), e)
    logger.info("alugynok: %s automatikus folytatása %s", record.get("subagent_id"), reason)
    return True


def tick(start: Callable[[dict, str], Any], *, szulo_akarja: Callable[[dict], str | None], capacity: int,
         jelent: Callable[[dict, str], Any] | None = None, now: float | None = None) -> list[str]:
    """Egy kör a folytatható rekordokon (a Hermes `tick`-je). `start(record, uzenet)` → hibaszöveg vagy None (elindult).
    `szulo_akarja(record)` → None (akarja) vagy az ok, amiért már nem. → a folytatott azonosítók. Kikapcsolva csak a
    megígért rekordok kapják meg az egy jelentésüket."""
    now = now or time.time()
    if not folytatas_be():
        for r in folytatas_tar().lista(("resumable",)):
            if r.get("auto_promised") and not r.get("auto_gave_up"):
                _give_up(r, "feladta: az automatikus folytatás ki lett kapcsolva (ALUGYNOK_FOLYTATAS)", jelent)
        return []
    starts = 0 if szunet() else max(int(capacity), 0)
    resumed, endpoints = [], set()
    for record in folytatas_tar().lista(("resumable",)):
        kind, payload = _verdict(record, now, szulo_akarja)
        sid = record["subagent_id"]
        if kind == "give_up":
            _give_up(record, payload, jelent)
            continue
        if kind == "never":
            if record.get("auto_note") != payload:
                folytatas_tar().modosit(sid, lambda x, n=payload: {**x, "auto_note": n} if x else None)
            continue
        if kind == "supersede":
            folytatas_tar().modosit(sid, lambda x, n=payload: {**x, "state": SUPERSEDED, "note": n} if x else None)
            logger.info("alugynok: %s nem folytatódik automatikusan: %s", sid, payload)
            continue
        endpoint = json.dumps(record.get("endpoint"))
        if kind != "run" or endpoint in endpoints or len(resumed) >= starts:
            continue        # végpontonként egy folytatás körönként: az egy korláton osztozók egymás után jönnek
        endpoints.add(endpoint)
        claimed = _claim(record)
        if claimed is None:
            continue
        try:
            error = start(claimed, resume_message(claimed))
        except Exception as e:  # noqa: BLE001 — egy rekord hibája nem állítja meg a kört
            logger.warning("alugynok: %s automatikus folytatása hibával", sid, exc_info=True)
            error = f"{type(e).__name__}: {e}"
        if error:
            _settle_refusal(claimed, str(error))
            continue
        logger.info("alugynok: %s automatikusan folytatva (%d/%d. próba)", sid, int(claimed.get("auto_attempts") or 0),
                    MAX_AUTO_ATTEMPTS)
        resumed.append(sid)
    return resumed


def varakozik(azon: str) -> bool:
    """A gyerek automatikus folytatásra vár (megígért, folytatható vagy épp foglalt) — a szülő ne tekintse bukottnak."""
    if not folytatas_be():
        return False
    try:
        r = folytatas_tar().olvas(azon)
    except Exception:  # noqa: BLE001
        return False
    return bool(r and r.get("auto_promised") and r.get("state") in ("resumable", "claimed")
                and not r.get("auto_gave_up"))


# ══ 8. A CRON-LÉPÉS: az ai_task folytatása a Coordinator nyitott ügyében ════════════════════════════════════════════

_BOOT_KESZ = False


def _ai_task_szulo_akarja(record: dict) -> str | None:
    """A szülő (a Coordinator nyitott ügye, amelynek ez a feladat a résztvevője) akarja-e még."""
    import coordinator
    tid = int(str(record.get("subagent_id") or "").rpartition(":")[2] or 0)
    return None if coordinator.resztvevo_var("ai_task", {"task_id": tid}) else \
        "nincs nyitott ügy, amelyik várná (a szülő lezárult vagy leállt)"


async def cron_lepes(*, ai_task: Callable | None = None, get_db=None, indulaskor: list | None = None) -> list[str]:
    """A cron-hurok lépése (server.py). Az első hívásban a `boot` (a másik folyamat futó rekordjai megálltak); ha az
    `indulaskor` lista (az ai_task-őr induláskori lezártjai) megvan, az automatikusan folytatandók kikerülnek belőle
    (a Kommandant nem kap „indítsd újra” üzenetet arról, amit a rendszer magától folytat). Utána a `tick`: az
    ai_task új feladatként indul ugyanazokkal az args-okkal, és az ügy résztvevője átkötődik. Sosem dob."""
    global _BOOT_KESZ
    if mod() == "ki" or not folytatas_be() or ai_task is None:
        return []
    try:
        if not _BOOT_KESZ:
            _BOOT_KESZ = True
            boot()
        if indulaskor:
            indulaskor[:] = [x for x in indulaskor if not varakozik(f"ai_task:{x.get('id')}")]
        inditok: list = []

        def start(record: dict, uzenet: str) -> str | None:
            if record.get("fajta") != "ai_task":
                return "ismeretlen fajta"
            args = dict(record.get("args") or {})
            args["context"] = (f"{uzenet}\n\n{args.get('context') or ''}").strip()
            inditok.append((record, args))
            return None
        resumed = tick(start, szulo_akarja=_ai_task_szulo_akarja, capacity=max_gyerek(),
                       jelent=lambda r, ok: _ai_task_feladta(r, ok))
        for record, args in inditok:
            await _ai_task_ujra(ai_task, record, args)
        return resumed
    except Exception as e:  # noqa: BLE001
        logger.error("alugynok: a folytatás cron-lépése hibával: %s", e, exc_info=True)
        return []


async def _ai_task_ujra(ai_task: Callable, record: dict, args: dict) -> None:
    import coordinator
    regi = int(str(record.get("subagent_id") or "").rpartition(":")[2] or 0)
    try:
        ki = json.loads(await ai_task(**args))
    except Exception as e:  # noqa: BLE001
        ki = {"error": f"{type(e).__name__}: {e}"}
    uj = ki.get("task_id") if isinstance(ki, dict) else None
    if not uj:
        _settle_refusal(record, str((ki or {}).get("error") or "az ai_task nem indult"))
        return
    folytatas_tar().modosit(record["subagent_id"], lambda x: {**x, "state": "done", "resumed_as": int(uj)} if x else None)
    # a próbák és az első megállás az új rekordra öröklődnek (a plafon és a határidő a gyereké, nem a feladatszámé)
    folytatas_tar().modosit(f"ai_task:{int(uj)}", lambda x: {
        **(x or {"subagent_id": f"ai_task:{int(uj)}", "fajta": "ai_task", "state": "running", "args": args}),
        "auto_attempts": int(record.get("auto_attempts") or 0),
        "auto_first_stopped_at": record.get("auto_first_stopped_at"), "elozmeny": record["subagent_id"]})
    coordinator.resztvevo_atkot("ai_task", {"task_id": regi}, {"task_id": int(uj)},
                                f"az újraindulás után automatikusan folytatva (#{uj})")


def _ai_task_feladta(record: dict, ok: str) -> None:
    import coordinator
    tid = int(str(record.get("subagent_id") or "").rpartition(":")[2] or 0)
    coordinator.resztvevo_atkot("ai_task", {"task_id": tid}, None, ok)
