"""Signal-hívás a gépen futó signal-cli-n át (a `signal-gep` szolgáltatás hívásreléjén keresztül).

A signal-cli a Kommandant fiókjának összekapcsolt eszköze; egy fiókot egyszerre csak egy signal-cli kezelhet, ezért a
hívás a már futó folyamaton megy (`~/faber/signal_gep.py`, `HivasRele`): Unix socket, soronként egy JSON-RPC 2.0 kérés.
A relé csak a hívás-metódusokat engedi (`startCall`, `acceptCall`, `hangupCall`, `rejectCall`, `listCalls`), és a
feloldáshoz a `listContacts`-ot; üzenetet a relén át küldeni nem lehet.

Az állapot a signal-cli `callEvent` értesítéséből jön (a protokollé, nem találgatás):
  RINGING_OUTGOING → RINGING   RINGING_INCOMING → RINGING (bejövő)   CONNECTING → CONNECTING
  CONNECTED → ACTIVE           RECONNECTING → CONNECTING            ENDED → ENDED (hibás okkal FAILED)
A hang: a tunnel csöves módjában a `inputDeviceName`/`outputDeviceName` `unix:<út>` — ide kapcsolódik `hanghivas.hang`.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from hanghivas.allapot import Allapot, SzolgaltatoHiba
from hanghivas.szolgaltato import Diagnozis, HangVeg, Kepessegek, Szolgaltato, SzolgaltatoEsemeny

#: a relé socketje (a `signal_gep.py` ugyanezt használja)
def rele_ut() -> str:
    return os.environ.get("SIGNAL_GEP_RELE") or str(
        Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "claus-hang" / "signal-rele.sock")


#: a signal-cli JSON-RPC paraméternevei (a parancssor kapcsolóiból: `recipient`, `--call-id` → `callId`)
P_CIMZETT, P_HIVAS = "recipient", "callId"
ALLAPOTOK = {"RINGING_OUTGOING": Allapot.RINGING, "RINGING_INCOMING": Allapot.RINGING,
             "CONNECTING": Allapot.CONNECTING, "CONNECTED": Allapot.ACTIVE, "RECONNECTING": Allapot.CONNECTING,
             "ENDED": Allapot.ENDED}
#: ezek az okok hibát jelentenek (a többi vég rendes: letették, elutasították, nem vették fel)
_HIBAS_OK = re.compile(r"fail|error|hiba|timeout_connect|ice", re.I)
SIGNAL_CLI = os.path.expanduser("~/.local/bin/signal-cli")
TUNNEL_ALAP = os.path.expanduser("~/.local/opt/signal-call-tunnel/signal-call-tunnel")
MIN_VERZIO = (0, 14, 2)
#: egy JSON-RPC sor felső határa: a `listContacts` válasza EGY sor, a Kommandant névjegyeivel ~100 KB fölött is lehet
#: (12-03, élesben: az asyncio 64 KB-os alapkorlátja a sort nem olvasta be, a kérés „nem válaszolt”-tal bukott)
SOR_MAX = 32 * 1024 * 1024                 # a hívástámogatás ettől van (CHANGELOG 0.14.2: „experimental voice calling”)


def _verzio(szoveg: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", szoveg or "")
    return tuple(int(x) for x in m.groups()) if m else None


def esemenybol(p: dict) -> SzolgaltatoEsemeny | None:
    """Egy `callEvent` (vagy `startCall`/`acceptCall` válasz) → esemény. Ismeretlen állapot (IDLE): None."""
    allapot = ALLAPOTOK.get(str(p.get("state") or "").upper())
    if allapot is None or p.get("callId") is None:
        return None
    ok = str(p.get("reason") or "")
    if allapot == Allapot.ENDED and ok and _HIBAS_OK.search(ok):
        allapot = Allapot.FAILED
    irany = None
    if "isOutgoing" in p:
        irany = "ki" if p.get("isOutgoing") else "be"
    elif str(p.get("state")).upper() == "RINGING_INCOMING":
        irany = "be"
    hang = HangVeg.signal_eszkoznevbol(p.get("outputDeviceName") or p.get("inputDeviceName"))
    return SzolgaltatoEsemeny(szolgaltato_id=str(p["callId"]), allapot=allapot, irany=irany,
                              cim=p.get("number") or p.get("uuid"), hang=hang, ok=ok)


def _normal(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())


def kontakt_nevek(c: dict) -> set[str]:
    prof = c.get("profile") or {}
    nevek = {c.get("name"), c.get("givenName"), c.get("nickName"),
             " ".join(x for x in (prof.get("givenName"), prof.get("familyName")) if x),
             " ".join(x for x in (c.get("givenName"), c.get("familyName")) if x)}
    return {_normal(n) for n in nevek if n}


class SignalSzolgaltato(Szolgaltato):
    nev = "signal"
    hiany_oka = "a signal-cli hívásfunkciója ezt nem adja"

    def __init__(self, ut: str | None = None, *, ido_s: float = 15.0):
        self.ut, self.ido_s = ut or rele_ut(), ido_s
        self._r: asyncio.StreamReader | None = None
        self._w: asyncio.StreamWriter | None = None
        self._var: dict[str, asyncio.Future] = {}
        self._n = 0
        self._esem: asyncio.Queue = asyncio.Queue()
        self._olvaso: asyncio.Task | None = None

    # ── kapcsolat ──
    async def indit(self) -> None:
        if self._w is not None:
            return
        try:
            self._r, self._w = await asyncio.wait_for(asyncio.open_unix_connection(self.ut, limit=SOR_MAX),
                                                      timeout=5)
        except (OSError, asyncio.TimeoutError) as e:
            raise SzolgaltatoHiba(f"a Signal hívásreléje nem érhető el ({self.ut}): {type(e).__name__} — fut a "
                                  f"signal-gep szolgáltatás, és be van kapcsolva a hívás (\"hivas\": true)?") from e
        self._olvaso = asyncio.ensure_future(self._olvas())
        await self._kerdez("subscribeCallEvents", {})

    async def zar(self) -> None:
        if self._w is None:
            return
        try:
            await asyncio.wait_for(self._kerdez("unsubscribeCallEvents", {}), timeout=3)
        except (SzolgaltatoHiba, asyncio.TimeoutError):
            pass
        self._w.close()
        if self._olvaso:
            self._olvaso.cancel()
        self._r = self._w = None

    async def _olvas(self) -> None:
        try:
            while self._r is not None:
                try:
                    sor = await self._r.readline()
                except ValueError:                      # a sor a korlát fölött: a kapcsolat nem olvasható tovább
                    break
                if not sor:
                    break
                try:
                    obj = json.loads(sor)
                except ValueError:
                    continue
                if "id" in obj and "method" not in obj:
                    f = self._var.pop(str(obj["id"]), None)
                    if f is not None and not f.done():
                        f.set_result(obj)
                elif obj.get("method") == "callEvent":
                    p = obj.get("params") or {}
                    p = p.get("result", p) if isinstance(p, dict) else {}
                    e = esemenybol(p)
                    if e is not None:
                        await self._esem.put(e)
        finally:
            for f in self._var.values():
                if not f.done():
                    f.set_exception(SzolgaltatoHiba("a hívásrelé bontotta a kapcsolatot"))
            self._var.clear()
            await self._esem.put(None)

    async def _kerdez(self, metodus: str, params: dict):
        if self._w is None:
            raise SzolgaltatoHiba("nincs kapcsolat a hívásreléhez (indit)")
        self._n += 1
        kid = f"hh{self._n}"
        f = asyncio.get_running_loop().create_future()
        self._var[kid] = f
        self._w.write((json.dumps({"jsonrpc": "2.0", "id": kid, "method": metodus, "params": params}) + "\n").encode())
        await self._w.drain()
        try:
            v = await asyncio.wait_for(f, timeout=self.ido_s)
        except asyncio.TimeoutError as e:
            self._var.pop(kid, None)
            raise SzolgaltatoHiba(f"a signal-cli nem válaszolt ({metodus}, {self.ido_s:.0f} s)") from e
        if "error" in v:
            raise SzolgaltatoHiba(f"{metodus}: {(v.get('error') or {}).get('message') or v.get('error')}")
        return v.get("result")

    # ── képesség és diagnózis ──
    async def kepessegek(self) -> Kepessegek:
        return Kepessegek(nev=self.nev, kimeno=True, bejovo=True, letetel=True, allapot_esemeny=True,
                          kontakt_feloldas=True, hang="pipe", kiserleti=True,
                          megjegyzes="a signal-cli 0.14 hívásfunkciója (kísérleti) + signal-call-tunnel csöves hanggal; "
                                     "1:1 hanghívás, csoporthívás és videó nincs")

    async def diagnozis(self) -> Diagnozis:
        d = Diagnozis(self.nev)
        try:
            ki = subprocess.run([SIGNAL_CLI, "--version"], capture_output=True, text=True, timeout=20).stdout
            v = _verzio(ki)
            d.ad("signal-cli verzió", bool(v and v >= MIN_VERZIO), (ki or "").strip() or "ismeretlen")
        except (OSError, subprocess.SubprocessError) as e:
            d.ad("signal-cli verzió", False, f"nem fut: {type(e).__name__}")
        tunnel = os.environ.get("SIGNAL_CALL_TUNNEL_BIN") or TUNNEL_ALAP
        d.ad("signal-call-tunnel", os.access(tunnel, os.X_OK) or bool(shutil.which("signal-call-tunnel")),
             tunnel if os.access(tunnel, os.X_OK) else f"nincs lefordítva ({tunnel})")
        try:
            akt = subprocess.run(["systemctl", "--user", "is-active", "signal-gep"], capture_output=True, text=True,
                                 timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            akt = "ismeretlen"
        d.ad("signal-gep szolgáltatás", akt == "active", akt)
        letezik = os.path.exists(self.ut)
        elerheto = False
        if letezik:
            try:
                r, w = await asyncio.wait_for(asyncio.open_unix_connection(self.ut, limit=SOR_MAX), timeout=3)
                w.write(b'{"jsonrpc":"2.0","id":"diag","method":"listCalls","params":{}}\n')
                await w.drain()
                sor = await asyncio.wait_for(r.readline(), timeout=10)
                elerheto = bool(sor) and "result" in json.loads(sor)
                w.close()
            except (OSError, ValueError, asyncio.TimeoutError):
                elerheto = False
        d.ad("hívásrelé", elerheto, self.ut if elerheto else (
            f"a socket nincs meg ({self.ut}) — a reléhez a signal-gep \"hivas\": true beállítása kell" if not letezik
            else "a socket megvan, de nem válaszol"))
        return d

    # ── műveletek ──
    async def felold(self, kontakt: str) -> str:
        """Szám (+<országkód>…) vagy UUID: változatlanul. Név: a helyi névjegyekből, pontosan egy találattal."""
        k = str(kontakt or "").strip()
        if re.fullmatch(r"\+\d{6,15}", k) or re.fullmatch(r"[0-9a-fA-F-]{36}", k):
            return k
        kontaktok = await self._kerdez("listContacts", {}) or []
        talalat = [c for c in kontaktok if _normal(k) in kontakt_nevek(c)]
        if not talalat:
            # 12-10: a Kommandant rövidebben mondja a névjegy nevét („Teszt Elek” ↔ „Teszt Elek Saját”): pontos
            # egyezés híján az a névjegy, amelynek valamelyik neve a kimondott név MINDEN szavát tartalmazza — és csak
            # ha egyetlen ilyen van (több találatnál nem tippel)
            szavak = set(_normal(k).split())
            talalat = [c for c in kontaktok if szavak and any(szavak <= set(n.split()) for n in kontakt_nevek(c))]
        if len(talalat) != 1:
            raise SzolgaltatoHiba(f"a(z) „{k}” név {len(talalat)} névjegyre illik (pontosan egy kell)")
        c = talalat[0]
        cim = c.get("number") or c.get("uuid")
        if not cim:
            raise SzolgaltatoHiba(f"a(z) „{k}” névjegynek nincs címe")
        return cim

    async def hiv(self, cim: str) -> SzolgaltatoEsemeny:
        r = await self._kerdez("startCall", {P_CIMZETT: cim}) or {}
        e = esemenybol({**r, "isOutgoing": True, "state": r.get("state") or "RINGING_OUTGOING"})
        if e is None:
            raise SzolgaltatoHiba(f"startCall: értelmezhetetlen válasz ({sorted(r)})")
        return e

    async def fogad(self, szolgaltato_id: str) -> SzolgaltatoEsemeny:
        r = await self._kerdez("acceptCall", {P_HIVAS: int(szolgaltato_id)}) or {}
        e = esemenybol({**r, "callId": r.get("callId", szolgaltato_id), "state": r.get("state") or "CONNECTING",
                        "isOutgoing": False})
        if e is None:
            raise SzolgaltatoHiba("acceptCall: értelmezhetetlen válasz")
        return e

    async def elutasit(self, szolgaltato_id: str) -> None:
        await self._kerdez("rejectCall", {P_HIVAS: int(szolgaltato_id)})

    async def letesz(self, szolgaltato_id: str) -> None:
        await self._kerdez("hangupCall", {P_HIVAS: int(szolgaltato_id)})

    async def allapot(self, szolgaltato_id: str) -> Allapot:
        for c in await self._kerdez("listCalls", {}) or []:
            if str(c.get("callId")) == str(szolgaltato_id):
                e = esemenybol(c)
                return e.allapot if e else Allapot.IDLE
        return Allapot.ENDED

    async def esemenyek(self):
        while True:
            e = await self._esem.get()
            if e is None:
                return
            yield e
