"""BÖNGÉSZŐMOTOR-MÉRÉS (Opus-prompt 03, 2026-11-29) — a brave-mcp `brave_page` négy képessége a helyi próbaportálon.

(a) tartós munkamenet feladatonként, egymástól elzárva; (b) a mező keretének eredete; (c) beírás naplózás és
képernyőkép nélkül; (d) élő kép és bevitel (képkocka- és bevitel-késleltetés).

Futtatás (a brave-mcp helyben, teszt-módban; a 03-as ága: ~/bravemcpprojekt/.claude/worktrees/bongeszo-03):
    cd <brave-mcp> && NODE_ENV=test BRAVE_EGRESS_ALLOW_TEST_LOOPBACK=1 HEADLESS=true BRAVE_WATCHDOG_DISABLED=true \\
        BRAVE_PATH=/usr/bin/google-chrome PORT=8774 node src/dual-server.js --http-only > /tmp/…/brave-mcp.log 2>&1 &
    $V probak/bongeszo_meres.py --motor https://127.0.0.1:8774/mcp --naplo /tmp/…/brave-mcp.log --kep /tmp/…/kep.jpg
Valódi oldalra nem megy: csak a 127.0.0.1-es próbaportálra.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import pathlib
import statistics
import sys
import time

GYOKER = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GYOKER))

from bongeszo_illeszto import BravePage, Munkamenet  # noqa: E402
from probak.belepo_oldal import szerver  # noqa: E402

FELH, JELSZO = "proba.elek", "Titok-9876-proba"


async def _ido(coro):
    t = time.perf_counter()
    r = await coro
    return r, (time.perf_counter() - t) * 1000


async def meres(motor_url: str, naplo: str | None, kep_ut: str | None) -> dict:
    motor = BravePage(motor_url, tls_ellenoriz=False)
    p = szerver.indit(FELH, JELSZO)
    ki: dict = {}
    try:
        # (a) munkamenet: belépve marad a következő hívásban, a másik munkamenet nem látja
        m = Munkamenet(motor, kulcs="meres:a")
        await m.megnyit(p.alap_url + "/belepes")
        await m.kitolt("#felhasznalo", FELH)
        for v in ("#jelszo",):
            await m.mezo_eredet(v)
            await m.beir(v, JELSZO)
        await m.kattint("#belep")
        pk = await m.pillanatkep()
        masik = Munkamenet(motor, kulcs="meres:b")
        await masik.megnyit(p.alap_url + "/fiok")
        pk2 = await masik.pillanatkep()
        await masik.zar()
        ki["a_tartos_munkamenet"] = "Egyenleg" in pk.get("szoveg", "")
        ki["a_masik_munkamenet_elzart"] = "Egyenleg" not in pk2.get("szoveg", "")
        # (b) mező-eredet: a fő keret mezője a saját eredetét, a beágyazott keret a sajátját adja
        await m.megnyit(p.alap_url + "/idegen-keret")
        fo = await m.vizsgal(valaszto="#felhasznalo")
        keret = await m.vizsgal(valaszto="#keret")
        jelszo_keretben = await m.vizsgal(valaszto="#jelszo")
        ki["b_fo_keret_eredete"] = fo.get("frame_origin")
        ki["b_idegen_keret_eredete"] = keret.get("frame_origin")
        ki["b_idegen_eredet_jo"] = keret.get("frame_origin") == p.idegen_url and keret.get("in_main_frame") is False
        ki["b_jelszomezo_a_keretben_szelektorral_elerheto"] = bool(jelszo_keretben.get("found"))
        # titkos gépelés rossz eredetre: semmit nem ír
        rossz = await m._hiv(actions=[{"type": "write", "selector": "#felhasznalo", "text": JELSZO, "secret": True,
                                       "expect_origin": p.idegen_url}])
        ki["b_titkos_iras_rossz_eredetre"] = (rossz.get("action_results") or [{}])[0].get("error")
        # (c) titkos gépelés: a válaszban se érték, se hossz; a motor naplójában sincs; a kép kitakart
        await m.megnyit(p.alap_url + "/belepes")
        await m.mezo_eredet("#jelszo")
        t = await m._hiv(actions=[{"type": "write", "selector": "#jelszo", "text": JELSZO, "secret": True,
                                   "expect_origin": p.alap_url}])
        w = (t.get("action_results") or [{}])[0]
        ki["c_valaszban_jelszo"] = JELSZO in json.dumps(t)
        ki["c_valaszban_hossz"] = any(k in w for k in ("typed_len", "kept_len"))
        k = await m.kep()
        if kep_ut and k.get("kep"):
            pathlib.Path(kep_ut).write_bytes(base64.b64decode(k["kep"].split(",", 1)[1]))
            ki["c_kep_mentve"] = kep_ut
        # (d) élő kép és bevitel
        kepek = [(await _ido(m.kep()))[1] for _ in range(8)]
        kattok = [(await _ido(m.kattint_xy(5, 5)))[1] for _ in range(5)]
        gepel = [(await _ido(m._hiv(actions=[{"type": "write", "selector": "#felhasznalo", "text": "abc"}])))[1]
                 for _ in range(3)]
        ki["d_kepkocka_ms_median"] = round(statistics.median(kepek))
        ki["d_kattintas_xy_ms_median"] = round(statistics.median(kattok))
        ki["d_gepeles_ms_median"] = round(statistics.median(gepel))
        await m.zar()
    finally:
        p.leallit()
    if naplo:
        sz = pathlib.Path(naplo).read_text(encoding="utf-8", errors="replace")
        ki["c_motor_naplojaban_jelszo"] = JELSZO in sz
    return ki


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--motor", required=True, help="a helyi brave-mcp /mcp címe")
    ap.add_argument("--naplo", help="a brave-mcp naplófájlja (ebben keresi a jelszót)")
    ap.add_argument("--kep", help="ide menti a titok utáni (kitakart) képernyőképet")
    a = ap.parse_args()
    print(json.dumps(asyncio.run(meres(a.motor, a.naplo, a.kep)), ensure_ascii=False, indent=1))
