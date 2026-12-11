"""Parancssor és helyi szolgáltatás — `python -m hanghivas <parancs>` (a Bridge venv-jével, a repó gyökeréből).

  providers   (szolgaltatok)  a szolgáltatók képessége és a gép diagnózisa (Signal, mock, Viber, WhatsApp)
  devices     (eszkozok)      a PipeWire hang-csomópontjai (diagnózis; a hívás hangja csövön megy, nem ezeken)
  test-audio  (hangproba)     hangpróba a hamis tunnelen: körút-késés, közbevágás, alulfutás (`--pipewire`: a gépen is)
  start       (hiv)           kimenő hívás: --szolgaltato signal --kontakt "Név" --cel "…" | --cel-fajl F
                              --megbizo "Név" --engedely "ki, mikor" [--tegezo --megszolitas Becenév] [--nyelv en]
                              [--veglegesithet] [--atirat megoriz] [--szaraz: hamis beszédszerver, kulcs nélkül]
                              A hívás a parancs futása alatt él; Ctrl+C: leteszi. A végén: átirat és mérés.
  serve       (szolgalat)     helyi szolgáltatás (systemd --user): bejövő hívások + vezérlő-socket
  status / answer / end       a futó szolgáltatáson át (`serve`)

BEÁLLÍTÁS: `~/.config/claus-hang/hanghivas.env` (600; minta: `hanghivas/env.example`), és a környezet. Az engedélyezett
partnerek listája (`HANGHIVAS_ENGEDELYEZETT`) CSAK innen jön, parancssori kapcsolóval nem bővíthető: a hívás kérése és a
felhatalmazás köre külön kézben van.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import sys
from pathlib import Path

KONF = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "claus-hang" / "hanghivas.env"


def vezerlo_ut() -> str:
    return os.environ.get("HANGHIVAS_SOCKET") or str(
        Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "claus-hang" / "hanghivas.sock")


def konf_betolt(ut: Path = KONF) -> None:
    """KULCS=ÉRTÉK sorok a környezetbe (ami már ott van, az marad). A fájl legyen 600-as."""
    if not ut.exists():
        return
    if ut.stat().st_mode & 0o077:
        print(f"⚠ {ut} mások által is olvasható — chmod 600", file=sys.stderr)
    for sor in ut.read_text(encoding="utf-8").splitlines():
        sor = sor.strip()
        if not sor or sor.startswith("#") or "=" not in sor:
            continue
        k, v = sor.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def szolgaltatok(nevek=None, *, mock_forgatokonyv=None) -> dict:
    from hanghivas.szolgaltatok.mock import MockSzolgaltato
    from hanghivas.szolgaltatok.signal import SignalSzolgaltato
    sz = {"signal": SignalSzolgaltato, "mock": lambda: MockSzolgaltato(mock_forgatokonyv)}
    try:
        from hanghivas.szolgaltatok.viber import ViberSzolgaltato
        sz["viber"] = ViberSzolgaltato
    except ImportError:
        pass
    try:
        from hanghivas.szolgaltatok.whatsapp import WhatsAppSzolgaltato
        sz["whatsapp"] = WhatsAppSzolgaltato
    except ImportError:
        pass
    return {n: f() for n, f in sz.items() if nevek is None or n in nevek}


def ki(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


# ── parancsok ──
async def p_providers(a) -> int:
    from hanghivas.kezelo import Kezelo
    ki(await Kezelo(szolgaltatok()).providers())
    return 0


async def p_devices(a) -> int:
    from hanghivas import hang
    ki(hang.eszkozok())
    return 0


async def p_test_audio(a) -> int:
    from hanghivas import hang
    ered = {"cso": await hang.hangproba()}
    if a.pipewire:
        ered["pipewire"] = await hang.pipewire_proba()
    ki(ered)
    return 0


def helyi_hang_gyar(mod: str, naplo=print):
    """A laptop mikrofonja és hangszórója a Signal-vonal helyett (próba a Kommandanttal, 12-03). Ugyanaz az ügynök,
    ugyanaz a cél; hangszórónál ideiglenes webrtc visszhangszűrő (`Visszhangszuro`), hogy közbe lehessen vágni."""
    async def gyar(hang, ora, b):
        import tempfile
        from probak import elo_hivas_realtime as er
        from probak import helyi_hivas as hh
        szuro, felvevo, lejatszo, felduplex = None, None, None, False
        if mod == "hangszoro":
            szuro = er.Visszhangszuro(Path(tempfile.mkdtemp(prefix="claus-hang-")))
            if await asyncio.to_thread(szuro.indit):
                felvevo, lejatszo = szuro.felvevo, szuro.lejatszo
                naplo("[hanghivas] visszhangszűrő kész: közbe lehet vágni")
            else:
                szuro, felduplex = None, True
                naplo("[hanghivas] !! a visszhangszűrő nem indult: félduplex (amíg az ügynök beszél, a mikrofon néma)")
        naplo("[hanghivas] ☎ csörög… vedd fel: szólj bele („Halló?”)")
        await asyncio.to_thread(hh.csenges, 2)
        forras = er.MikrofonForras(b, felvevo, felduplex)
        kimenet = er.Hangszoro(ora, b, lejatszo)

        def lezaro():
            if szuro is not None:
                szuro.leallit()
        return forras, kimenet, (lambda: {"helyi": mod}), lezaro
    return gyar


def cel_a(a):
    from hanghivas.ugynok import Cel
    feladat = Path(a.cel_fajl).read_text(encoding="utf-8").strip() if a.cel_fajl else (a.cel or "")
    return Cel(feladat=feladat, megbizo=a.megbizo or os.environ.get("HANGHIVAS_MEGBIZO", ""), engedely=a.engedely or "",
               partner=a.partner or a.kontakt, nyelv=a.nyelv, veglegesithet=a.veglegesithet,
               atirat_megorzes=a.atirat == "megoriz", tegezo=a.tegezo, megszolitas=a.megszolitas or "")


async def p_start(a) -> int:
    from hanghivas.allapot import HanghivasHiba
    from hanghivas.kezelo import Kezelo, KezeloBeallitas
    from hanghivas.szolgaltatok.mock import Forgatokonyv
    if a.helyi:
        a.szolgaltato = "mock"                          # nincs Signal: a mock „veszi fel”, a hang a laptopé
    b = KezeloBeallitas.kornyezetbol()
    if a.max_perc:
        b.ugynok.max_hivas_s = a.max_perc * 60
    gyar = None
    if a.szaraz:
        from probak import elo_hivas_realtime as er

        async def gyar(modell):                       # hamis beszédszerver: kulcs és költség nélkül
            return er.HamisKapcsolat(er.Ora(), valaszok=["Szia, itt vagyok. [letesz]"])
    mock = Forgatokonyv(felvesz_s=0.5, kontaktok={a.kontakt: "+99000000000"})       # csak a mock: kitalált szám
    k = Kezelo(szolgaltatok([a.szolgaltato], mock_forgatokonyv=mock), b,
               naplo=lambda s: print(s, flush=True))
    if a.helyi:
        k.hang_gyar = helyi_hang_gyar(a.helyi, naplo=lambda s: print(s, flush=True))
    if gyar is not None:
        from hanghivas.ugynok import Ugynok
        k.ugynok_gyar = lambda cel: Ugynok(cel, b.ugynok, kapcsolat_gyar=gyar, naplo=k._ugynok_naplo)
    if a.helyi:
        b.ugynok.zajszuro = "far_field" if a.helyi == "hangszoro" else "near_field"
        b.hang_nyitas_s = 30.0                          # a csengés és a visszhangszűrő indulása belefér
    if a.szolgaltato != "mock" and not a.halozat_mindegy:
        from hanghivas import halozat
        for proba in range(3):                          # a wifi kiugrásai múlók: 10 s-onként újramér
            jo, mondat, _ = halozat.ellenoriz()
            print(f"[hanghivas] hálózat: {mondat}", flush=True)
            if jo or proba == 2:
                break
            await asyncio.sleep(10)
        if not jo:
            print(f"✗ nem hívok: {mondat} (felülbírálás: --halozat-mindegy)", file=sys.stderr)
            return 3
    indult = await k.indit()
    if indult.get(a.szolgaltato) != "fut":
        print(f"✗ {a.szolgaltato}: {indult.get(a.szolgaltato)}", file=sys.stderr)
        return 2
    loop = asyncio.get_running_loop()
    h = None
    try:
        h = await k.start(a.szolgaltato, a.kontakt, cel_a(a))
        letesz = lambda: asyncio.ensure_future(k.end(h.id, "Ctrl+C: a Kommandant letette"))
        loop.add_signal_handler(signal.SIGINT, letesz)
        loop.add_signal_handler(signal.SIGTERM, letesz)
        await k.var(h.id)
    except HanghivasHiba as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    finally:
        await k.zar()
    ki(k.status(h.id))
    return 0 if h.allapot.value == "ENDED" else 1


# ── helyi szolgáltatás ──
async def p_serve(a) -> int:
    from hanghivas.allapot import HanghivasHiba
    from hanghivas.kezelo import Kezelo, KezeloBeallitas
    b = KezeloBeallitas.kornyezetbol()
    k = Kezelo(szolgaltatok(a.szolgaltatok.split(",") if a.szolgaltatok else ["signal"]), b,
               naplo=lambda s: print(s, flush=True))
    print(json.dumps({"indult": await k.indit()}, ensure_ascii=False), flush=True)
    ut = Path(vezerlo_ut())
    ut.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ut.parent, 0o700)
    if ut.exists():
        ut.unlink()

    async def ugyfel(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while sor := await r.readline():
                try:
                    q = json.loads(sor)
                    m = q.get("muvelet")
                    if m == "status":
                        v = {"ok": True, "eredmeny": k.status(q.get("id"))}
                    elif m == "providers":
                        v = {"ok": True, "eredmeny": await k.providers()}
                    elif m == "start":
                        from hanghivas.ugynok import Cel
                        h = await k.start(q["szolgaltato"], q["kontakt"], Cel(**q["cel"]))
                        v = {"ok": True, "eredmeny": h.jelentes()}
                    elif m == "answer":
                        from hanghivas.ugynok import Cel
                        cel = Cel(**q["cel"]) if q.get("cel") else b.bejovo_cel
                        if cel is None:
                            raise HanghivasHiba("a fogadáshoz cél kell (vagy HANGHIVAS_BEJOVO_CEL)")
                        v = {"ok": True, "eredmeny": (await k.answer(q["id"], cel)).jelentes()}
                    elif m == "end":
                        v = {"ok": True, "eredmeny": (await k.end(q["id"], q.get("ok") or "kérésre letéve")).jelentes()}
                    elif m == "reject":
                        v = {"ok": True, "eredmeny": (await k.reject(q["id"])).jelentes()}
                    else:
                        v = {"ok": False, "hiba": f"ismeretlen művelet: {m}"}
                except (HanghivasHiba, KeyError, TypeError, ValueError) as e:
                    v = {"ok": False, "hiba": f"{type(e).__name__}: {e}"}
                w.write((json.dumps(v, ensure_ascii=False, default=str) + "\n").encode())
                await w.drain()
        finally:
            w.close()

    szerver = await asyncio.start_unix_server(ugyfel, path=str(ut))
    os.chmod(ut, 0o600)
    print(f"vezérlő: {ut}", flush=True)
    vege = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, vege.set)
    await vege.wait()
    szerver.close()
    await k.zar()
    ut.unlink(missing_ok=True)
    return 0


async def kliens(keres: dict) -> int:
    try:
        r, w = await asyncio.open_unix_connection(vezerlo_ut())
    except OSError:
        print(f"✗ a hanghívás-szolgáltatás nem fut ({vezerlo_ut()}): `python -m hanghivas serve`", file=sys.stderr)
        return 2
    w.write((json.dumps(keres, ensure_ascii=False) + "\n").encode())
    await w.drain()
    v = json.loads(await r.readline())
    w.close()
    ki(v)
    return 0 if v.get("ok") else 1


def main(argv=None) -> int:
    konf_betolt()
    p = argparse.ArgumentParser(prog="python -m hanghivas", description="Hanghívás: Signal-hívás a hangügynökkel")
    al = p.add_subparsers(dest="parancs", required=True)
    al.add_parser("providers", aliases=["szolgaltatok"])
    al.add_parser("devices", aliases=["eszkozok"])
    t = al.add_parser("test-audio", aliases=["hangproba"])
    t.add_argument("--pipewire", action="store_true", help="a gép PipeWire-jén is (ideiglenes, néma csomóponttal)")
    s = al.add_parser("start", aliases=["hiv"])
    s.add_argument("--szolgaltato", default="signal")
    s.add_argument("--kontakt", required=True, help="név (a névjegyek szerint) vagy szám")
    s.add_argument("--partner", help="megjelenítendő név (alapból a kontakt)")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--cel", help="a hívás feladata")
    g.add_argument("--cel-fajl", help="a feladat fájlból")
    s.add_argument("--megbizo", help="kinek a nevében (alapból HANGHIVAS_MEGBIZO)")
    s.add_argument("--engedely", required=True, help="a felhatalmazás: ki, mikor, milyen csatornán")
    s.add_argument("--nyelv", default="hu", choices=["hu", "en"])
    s.add_argument("--tegezo", action="store_true")
    s.add_argument("--megszolitas")
    s.add_argument("--veglegesithet", action="store_true")
    s.add_argument("--atirat", default="nem", choices=["nem", "megoriz"])
    s.add_argument("--max-perc", type=float)
    s.add_argument("--szaraz", action="store_true", help="hamis beszédszerver (kulcs és költség nélkül)")
    s.add_argument("--helyi", choices=["hangszoro", "fejhallgato"],
                   help="próba a laptop mikrofonján és hangszóróján, Signal nélkül (a Kommandant játssza a hívott felet)")
    s.add_argument("--halozat-mindegy", action="store_true", help="rossz hálózaton is hív (alapból 300 ms fölött nem)")
    sv = al.add_parser("serve", aliases=["szolgalat"])
    sv.add_argument("--szolgaltatok", default="signal")
    st = al.add_parser("status")
    st.add_argument("id", nargs="?")
    for nev in ("answer", "end", "reject"):
        x = al.add_parser(nev)
        x.add_argument("id")
    a = p.parse_args(argv)
    c = a.parancs
    if c in ("providers", "szolgaltatok"):
        return asyncio.run(p_providers(a))
    if c in ("devices", "eszkozok"):
        return asyncio.run(p_devices(a))
    if c in ("test-audio", "hangproba"):
        return asyncio.run(p_test_audio(a))
    if c in ("start", "hiv"):
        return asyncio.run(p_start(a))
    if c in ("serve", "szolgalat"):
        return asyncio.run(p_serve(a))
    if c == "status":
        return asyncio.run(kliens({"muvelet": "status", "id": a.id}))
    return asyncio.run(kliens({"muvelet": c, "id": a.id}))


if __name__ == "__main__":
    sys.exit(main())
