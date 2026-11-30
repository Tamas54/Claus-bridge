"""A felhős Faber és a Bridge kérelem-sora (`faber_api.py`) között: HTTP, a saját kulccsal (`FABER_FELHO_KULCS`).

A felhős Faber SEM adatbázis-, SEM Railway-hozzáférést nem kap (09: „a visszamérés a Bridge dolga, Faber az eredményt
kapja”): mindent ezen az egy, szűk úton kér. A szállító cserélhető (a teszt a Bridge útjait hívja közvetlenül)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable


class BridgeHiba(RuntimeError):
    def __init__(self, statusz: int, uzenet: str):
        super().__init__(f"Bridge {statusz}: {uzenet}")
        self.statusz = statusz


def http_kuld(alap: str, kulcs: str) -> Callable:
    def kuld(modszer: str, ut: str, torzs: dict | None, ido: float = 30) -> tuple[int, object]:
        req = urllib.request.Request(alap.rstrip("/") + ut, method=modszer,
                                     data=json.dumps(torzs).encode() if torzs is not None else None,
                                     headers={"Content-Type": "application/json", "X-Bridge-Key": kulcs,
                                              "User-Agent": "faber-felho"})
        try:
            with urllib.request.urlopen(req, timeout=ido) as v:
                return v.status, json.loads(v.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"null")
            except ValueError:
                return e.code, {"hiba": f"HTTP {e.code}"}
    return kuld


class BridgeKliens:
    """`FABER_BRIDGE_API`: a Bridge API-címe `/api`-val, ugyanúgy, mint a gépi Fabernél
    (pl. `https://web-production-d194b.up.railway.app/api`)."""

    def __init__(self, kuld: Callable):
        self.kuld = kuld

    @classmethod
    def kornyezetbol(cls, env=None) -> "BridgeKliens":
        env = os.environ if env is None else env
        alap = env.get("FABER_BRIDGE_API", "").strip()
        kulcs = env.get("FABER_FELHO_KULCS", "").strip()
        if not alap or len(kulcs) < 24:
            raise BridgeHiba(0, "FABER_BRIDGE_API és FABER_FELHO_KULCS (legalább 24 jel) kell")
        return cls(http_kuld(alap, kulcs))

    def _h(self, modszer, ut, torzs=None, ido: float = 30):
        st, v = self.kuld(modszer, "/faber/sor/" + ut, torzs, ido)
        if st != 200:
            raise BridgeHiba(st, (v or {}).get("hiba", "") if isinstance(v, dict) else str(v))
        return v

    def felvesz(self, muhelyek: list[str], *, arnyek: bool) -> dict:
        return self._h("POST", "felvesz", {"muhelyek": list(muhelyek), "arnyek": bool(arnyek)})

    def kerelem(self, kid: int) -> dict:
        return self._h("GET", f"kerelem/{int(kid)}")

    def allit(self, kid: int, **mezok) -> dict:
        return self._h("POST", f"kerelem/{int(kid)}/allit", {"mezok": mezok})

    def kartya(self, kid: int, **adat) -> dict:
        return self._h("POST", f"kerelem/{int(kid)}/kartya", adat)

    def futas_zar(self, fid: int, **adat) -> dict:
        return self._h("POST", f"futas/{int(fid)}/zar", adat)

    def eletjel(self, info: dict) -> None:
        self._h("POST", "eletjel", {"info": info})

    def tudas(self, kerdes: str) -> dict:
        """A tudásbázis a futáron át (a gépen). Hibánál is szótár: `{"elerheto": False, "ok": …}` — nem dob."""
        try:
            return self._h("GET", "tudas?q=" + urllib.parse.quote(kerdes[:900]), ido=150)
        except Exception as e:  # noqa: BLE001
            return {"elerheto": False, "ok": str(e)[:300]}
