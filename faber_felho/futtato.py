"""A felhős Faber futtatója: EGY Managed Agents munkamenet egy kérelemre (Opus, API-n).

A menet (platform.claude.com/docs/en/managed-agents/sessions, …/events-and-streaming):
  1. A kérés a titok-őrön megy át (`homokozo.ellenoriz`) — lelet esetén NINCS munkamenet.
  2. `sessions.create` a kezdő üzenettel (`initial_events`) és a kemény plafonnal (`budget` = a lefoglalt keret).
  3. Lekérdezés `MERES_S`-enként (`sessions.retrieve`). Ha `idle`: az utolsó `session.status_idle` oka dönt
     (`end_turn` / `budget_reached` / `retries_exhausted` → vége; `requires_action` → a függő kérdések ELUTASÍTVA:
     felügyelet nélkül senki nem enged meg semmit, a dokumentáció ajánlása szerint), `terminated` → vége.
  4. Határidő (`FABER_MUHELY_IDO`, alapból 45 perc, mint a gépen) → `user.interrupt`, utána legfeljebb 2 perc.
  5. A költség a munkamenet `usage.list_cost`-ja (lista-ár, a futásidővel együtt; centben jön).
  6. A kimenetek (`/mnt/session/outputs/`) a Files API-ból, a munkamenetre szűkítve (`scope_id`), rövid
     újrapróbával (a dokumentáció szerint 1–3 mp az indexelés).
A munkamenetet NEM töröljük: a Console-ban ez a hibakereső nyom (a dokumentáció ajánlása).

Az SDK-hívások egy vékony illesztőn (`MAKliens`) mennek, a teszt hamis illesztőt ad.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from . import homokozo
from .naplo import naplo

MERES_S = 15.0
MEGSZAKITAS_UTAN_S = 120.0
MEGTAGADAS = ("Ezt a hívást felügyelet nélkül a gép nem engedi. Oldd meg másképp, vagy írd a jelentésbe, mi kellett "
              "volna hozzá.")


class TitokAHomokozoban(RuntimeError):
    pass


def muhely_ido() -> int:
    try:
        return int(os.environ.get("FABER_MUHELY_IDO", "2700"))
    except ValueError:
        return 2700


@dataclass
class Eredmeny:
    session_id: str = ""
    vege: str = ""                    # end_turn | budget_reached | retries_exhausted | terminated | idotullepes
    koltseg_usd: float = 0.0
    aktiv_mp: float = 0.0
    kimenetek: dict = field(default_factory=dict)    # fájlnév → bájtok
    megtagadva: int = 0
    hibak: list = field(default_factory=list)
    utolso_uzenet: str = ""


def _d(x) -> dict:
    """SDK-modell vagy szótár → szótár."""
    if isinstance(x, dict):
        return x
    for m in ("to_dict", "model_dump"):
        f = getattr(x, m, None)
        if callable(f):
            return f()
    return dict(getattr(x, "__dict__", {}))


class MAKliens:
    """Az Anthropic SDK (`anthropic` ≥ 2.12, `client.beta.sessions/files`) vékony illesztője."""

    BETA = ["managed-agents-2026-04-01"]

    def __init__(self, client):
        self.c = client

    def letrehoz(self, payload: dict) -> str:
        return self.c.beta.sessions.create(**payload).id

    def allapot(self, sid: str) -> dict:
        return _d(self.c.beta.sessions.retrieve(sid))

    def esemenyek(self, sid: str) -> list[dict]:
        return [_d(e) for e in self.c.beta.sessions.events.list(sid, order="asc", limit=100)]

    def kuld(self, sid: str, esemenyek: list[dict]) -> None:
        self.c.beta.sessions.events.send(sid, events=esemenyek)

    def kimenetek(self, sid: str) -> dict:
        out = {}
        for f in self.c.beta.files.list(scope_id=sid, betas=self.BETA):
            r = self.c.beta.files.download(f.id)
            adat = r.read() if hasattr(r, "read") else getattr(r, "content", b"")
            out[str(getattr(f, "filename", f.id)).rsplit("/", 1)[-1]] = adat
        return out


def _utolso_idle(esemenyek: list[dict]) -> dict | None:
    for e in reversed(esemenyek):
        if e.get("type") == "session.status_idle":
            return e
    return None


def _fuggo_kerdesek(esemenyek: list[dict], idle: dict) -> list[str]:
    """A `requires_action` idle függő eszköz-kérdései (event_ids), amelyekre még nem ment válasz."""
    valaszolt = {e.get("tool_use_id") for e in esemenyek if e.get("type") == "user.tool_confirmation"}
    ids = list(((idle.get("stop_reason") or {}).get("event_ids")) or [])
    if not ids:
        ids = [e["id"] for e in esemenyek if e.get("type") in ("agent.tool_use", "agent.mcp_tool_use")
               and e.get("evaluated_permission") == "ask"]
    return [i for i in ids if i not in valaszolt]


def futtat(kl, payload: dict, *, ido_s: float | None = None, meres_s: float = MERES_S, alszik=time.sleep,
           ora=time.monotonic, env: dict | None = None) -> Eredmeny:
    leletek = homokozo.ellenoriz(payload, env)
    if leletek:
        raise TitokAHomokozoban("; ".join(leletek))
    ido_s = muhely_ido() if ido_s is None else ido_s
    e = Eredmeny(session_id=kl.letrehoz(payload))
    naplo("munkamenet", session_id=e.session_id, cim=payload.get("title"), keret=payload.get("budget"))
    hatarido, megszakitva = ora() + ido_s, False
    tagadott: set[str] = set()      # egy kérdésre egyszer (a visszhang késhet a listában)
    while True:
        st = kl.allapot(e.session_id)
        statusz = st.get("status")
        if statusz == "terminated":
            e.vege = "terminated"
            break
        if statusz == "idle":
            evs = kl.esemenyek(e.session_id)
            idle = _utolso_idle(evs)
            ok = ((idle or {}).get("stop_reason") or {}).get("type")
            e.hibak = [str((x.get("error") or {}).get("message") or x.get("message") or "")[:300]
                       for x in evs if x.get("type") == "session.error"][-5:]
            uz = [x for x in evs if x.get("type") == "agent.message"]
            if uz:
                e.utolso_uzenet = "".join(c.get("text", "") for c in (uz[-1].get("content") or [])
                                          if isinstance(c, dict))[:4000]
            if ok == "requires_action":
                fugg = [i for i in _fuggo_kerdesek(evs, idle) if i not in tagadott]
                tagadott.update(fugg)
                if fugg:
                    kl.kuld(e.session_id, [{"type": "user.tool_confirmation", "tool_use_id": i, "result": "deny",
                                            "deny_message": MEGTAGADAS} for i in fugg])
                    e.megtagadva += len(fugg)
                    naplo("megtagadva", session_id=e.session_id, db=len(fugg))
            elif ok in ("end_turn", "budget_reached", "retries_exhausted"):
                e.vege = "idotullepes" if megszakitva else ok
                break
        if ora() > hatarido:
            if not megszakitva:
                kl.kuld(e.session_id, [{"type": "user.interrupt"}])
                megszakitva, hatarido = True, ora() + MEGSZAKITAS_UTAN_S
                naplo("megszakitas", session_id=e.session_id, ok="a műhely túllépte az időkeretet")
            else:
                e.vege = "idotullepes"
                break
        alszik(meres_s)
    st = kl.allapot(e.session_id)
    u = st.get("usage") or {}
    e.koltseg_usd = round(int(str((u.get("list_cost") or {}).get("amount") or "0")) / 100.0, 2)
    e.aktiv_mp = float(u.get("active_seconds") or 0.0)
    for _ in range(4):
        e.kimenetek = kl.kimenetek(e.session_id)
        if e.kimenetek:
            break
        alszik(2.0)
    naplo("munkamenet_vege", session_id=e.session_id, vege=e.vege, koltseg_usd=e.koltseg_usd, aktiv_mp=e.aktiv_mp,
          kimenetek=sorted(e.kimenetek), megtagadva=e.megtagadva)
    return e
