"""Hálózatmérés hívás előtt (12-03): az első élő Signal-hívás alatt a gép pingje 860–1525 ms volt (egy torrentkliens
dugította el a vonalat). Ilyenkor a hang 70%-a elveszett a hangügynök felé, és a válaszok másodperceket késtek. A hívás
ezért nem indul, ha a vonal rossz — a hiba oka kimondva, hívás nélkül."""
from __future__ import annotations

import re
import subprocess

CEL = "1.1.1.1"
KUSZOB_MS = 300.0


def ping(cel: str = CEL, db: int = 5, ido_s: float = 10.0) -> dict:
    """→ {"atlag_ms", "max_ms", "veszteseg_pct"}; mérési hibánál {"hiba": …}. Sosem dob."""
    try:
        ki = subprocess.run(["ping", "-n", "-q", "-c", str(db), "-i", "0.2", "-W", "2", cel],
                            capture_output=True, text=True, timeout=ido_s).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return {"hiba": f"a ping nem futott: {type(e).__name__}"}
    m = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/", ki)
    v = re.search(r"([\d.]+)% packet loss", ki)
    if not m:
        return {"hiba": "nincs válasz", "veszteseg_pct": float(v.group(1)) if v else 100.0}
    return {"atlag_ms": float(m.group(2)), "max_ms": float(m.group(3)), "veszteseg_pct": float(v.group(1)) if v else 0.0}


def ellenoriz(kuszob_ms: float = KUSZOB_MS, meres=None) -> tuple[bool, str, dict]:
    """→ (mehet-e, mondat a Kommandantnak, a mérés)."""
    m = meres if meres is not None else ping()
    if "atlag_ms" not in m:
        return False, f"a hálózat nem mérhető ({m.get('hiba')})", m
    if m["veszteseg_pct"] >= 20:
        return False, f"a vonal veszít: a csomagok {m['veszteseg_pct']:.0f}%-a elveszett", m
    if m["atlag_ms"] > kuszob_ms:
        return False, (f"a vonal lassú: ping átlag {m['atlag_ms']:.0f} ms (határ {kuszob_ms:.0f} ms) — valami "
                       f"eldugítja (feltöltés, torrent?); így a hang elveszne és késne"), m
    return True, f"a vonal jó: ping átlag {m['atlag_ms']:.0f} ms", m
