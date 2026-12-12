"""ÁTTEKINTÉS (2026-12-12) — a kabin egy nézete: mi fut most, mi van ütemezve, mi vár a Kommandant döntésére.

MIÉRT
-----
A Kommandant (12-12) az OpenAI ChatGPT „dots” felületével vetette össze a kabint: ott külön „Activity” és „Scheduled”
nézet van, megállítás és egyértelmű jóváhagyás. A legfontosabb kérése ebből: EGY helyen, asztalon és telefonon, lássa,
mi fut, mi van ütemezve és mi vár rá — működő gombokkal. Eddig ez szét volt szórva (munkapad, Faber-ablak, feladat-
ügynökök, viták; a hívásokról csak a Telegram tudott, a receptek ütemezéséről csak a régi műszerfal).

HOGYAN
------
Új tár NINCS (házi szabály: Postgres, és nincs párhuzamos állapot). A három lista:
  * „Rád vár” — a `fuggo_tetelek.gyujt()`: az EGYETLEN forrás arra, mi vár a Kommandantra (számozva: „R12”);
  * „Most fut” és „Ütemezve” — ez a modul: forrásonként egy TISZTA illesztő (`*_tetelek`) a meglévő modul adatából,
    és egy burok (`_forras_*`), ami olvassa. Egy forrás bukása (kivétel, időtúllépés) nem viszi el a nézetet: a forrás
    „ez a forrás most nem elérhető” jelzést kap, a többi lista él.

A FORRÁSOK („Most fut” / „Ütemezve”)
  * feladat-főkönyv és a Coordinator ügyei (`feladat_fokonyv.kabin_lista`) — dolgozik → fut; a feladat-ügynök futás-
    sora (`ugynok_futas`) itt kimarad: az ügynök-forrás mutatja (egy tétel egyszer);
  * időzített hívások (`hivas_utemezo.tar()`) — jóváhagyva → ütemezve, kiadva / fut → fut;
  * a Faber-sor (`faber_sor`) dolgozó / sorban álló kérelmei → fut;
  * feladat-ügynökök (`feladat_ugynok.lista`) — dolgozik → fut, aktív és ütemezett → ütemezve;
  * receptek ütemezése (`pyramid_recipes`, a cron-szál feltétele szerint; az `ugynok_` receptek az ügynök-forrásé);
  * Nachtschicht (`nachtschicht`) — a következő indulás, és ha most fut;
  * Pyramid-viták (`pyramid.vita`) — fut / végrehajtás → fut;
  * közös feladatok (`ui_kabin.kozos_feladatok`) — ami most dolgozik → fut.

A GOMBOK — csak meglévő út, csak meglévő függvény (a „Rád vár” gombjait a `fuggo_tetelek` leírói adják):
  * feladat: `/api/ui/fokonyv/leallit`; feladat-ügynök: `/api/ui/ugynok/muvelet` (leallit); Pyramid-vita:
    `/api/ui/vita/{id}/muvelet` (leallit);
  * két új, vékony út, mindkettő MEGLÉVŐ függvényt hív, saját logika nélkül:
      POST /api/ui/attekintes/hivas/torol {id}       → a `hivas` eszköz `torol` művelete (`fuggo_tetelek.hivas_torol`):
                                                       a még nem futó hívás törölve, a futónál újrapróba nincs (Faber
                                                       #43), a függő kapu-javaslat elvetve;
      POST /api/ui/attekintes/recept/kikapcsol {nev} → `plugins.recipes.apply_schedule(…, "off")` — az EGYETLEN
                                                       ütemező író (plugins/AGENTS.md); a recept megmarad.
  Leállítás csak ott, ahol valódi leállító út van. Ahol nincs (Faber-futás, Nachtschicht, közös feladat, a Pyramid-vita
  végrehajtása), ott nincs gomb, és a tétel kimondja (`leallitas_nincs`).

A jóváhagyási szemantikához (bizalom.py kapu, faber_relay, a Telegram-út) ez a modul NEM nyúl: a gomb ugyanazt az utat
hívja, mint a munkapad kártyája.

MIT AD
------
* `attekintes(deps)` [async] → {"most", "fut", "utemezve", "rad_var", "szamok", "forrasok", "szamozas"}
* a tiszta illesztők (`fokonyv_tetelek`, `hivas_tetelek`, `faber_sor_tetelek`, `ugynok_tetelek`, `recept_tetelek`,
  `nachtschicht_tetelek`, `vita_tetelek`, `kozos_tetelek`) és `fuggo_tetel(ft)` (a „Rád vár” tétel a nézetnek)
* `utak(vedett, torzs, deps)` — a kabin útjai (`ui_kabin.API_UTAK` egy sorral köti be); a kliens: `static/app/attekintes.js`
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from starlette.requests import Request
from starlette.responses import JSONResponse

import fuggo_tetelek as FT
from fuggo_tetelek import iso, muvelet

logger = logging.getLogger("kabin_attekintes")

LISTAK = ("fut", "utemezve", "rad_var")
FORRAS_IDOKORLAT_S = FT.FORRAS_IDOKORLAT_S
CIM_MAX, RESZLET_MAX = FT.CIM_MAX, FT.RESZLET_MAX
NEM_ELERHETO = FT.NEM_ELERHETO
LEALLITO = ("leallit", "torol", "kikapcsol")

UT_FK_LEALLIT = FT.UT_FK_LEALLIT
UT_UGYNOK = "/api/ui/ugynok/muvelet"
UT_HIVAS_TOROL = FT.UT_HIVAS_TOROL
UT_RECEPT_KI = "/api/ui/attekintes/recept/kikapcsol"

#: a recept futtatója (`cron_model`)
MODELL_NEV = {"kimi": "Kimi", "deepseek": "DeepSeek", "glm5": "Ergo", "leutnant": "Leutnant",
              "all": "Kimi, DeepSeek, Ergo"}

try:
    from zoneinfo import ZoneInfo
    BP = ZoneInfo("Europe/Budapest")
except Exception:  # noqa: BLE001 — tzdata nélkül téli idő (a cron ugyanígy esik vissza)
    BP = timezone(timedelta(hours=1))


def tetel(azon: str, fajta: str, fajta_nev: str, cim: str, *, reszlet: str = "", mikor=None, mikor_cimke: str = "",
          allapot: str = "", allapot_fajta: str = "semleges", gazda: str = "", muveletek: list | None = None,
          **tobb) -> dict:
    """Egy sor a nézetben. `allapot_fajta`: fut | var | utemezett | kesz | hiba | semleges (a kliens színe)."""
    t = {"azon": azon, "fajta": fajta, "fajta_nev": fajta_nev, "cim": FT._rovid(cim, CIM_MAX) or fajta_nev,
         "reszlet": FT._rovid(reszlet, RESZLET_MAX), "mikor": iso(mikor), "mikor_cimke": mikor_cimke,
         "allapot": allapot, "allapot_fajta": allapot_fajta, "gazda": gazda, "muveletek": list(muveletek or [])}
    t.update({k: v for k, v in tobb.items() if v not in (None, "", [], {})})
    return t


def _ures() -> dict:
    return {k: [] for k in ("fut", "utemezve")}


# ══ 1. „RÁD VÁR”: a függő tétel a nézetnek ═══════════════════════════════════════════════════════════════════════

def fuggo_tetel(ft: "FT.FuggoTetel") -> dict:
    """Egy `fuggo_tetelek.FuggoTetel` a nézetnek: a gombok sorrendje jóváhagyás (vagy a jelöltek), elutasítás, a többi.
    A szám („R12”) a kártyán látszik: erre hivatkozhat a Kommandant."""
    gombok = ([ft.jovahagy] if ft.jovahagy else []) + list(ft.valasztasok) + ([ft.elutasit] if ft.elutasit else [])
    gombok += list(ft.egyeb)
    return tetel(f"{ft.forras}:{ft.forras_id}", ft.fajta, ft.fajta_nev, ft.cim, reszlet=ft.reszlet, mikor=ft.mikor,
                 mikor_cimke=ft.mikor_cimke, allapot=ft.allapot, allapot_fajta="var", gazda=ft.gazda,
                 muveletek=[{k: v for k, v in g.items() if k not in ("fv", "args")} for g in gombok],
                 jel=ft.jel, egy_szoval=ft.egy_szoval or None, **ft.extra)


# ══ 2. „MOST FUT” ÉS „ÜTEMEZVE”: a tiszta illesztők ═════════════════════════════════════════════════════════════

def fokonyv_tetelek(fk: dict) -> dict:
    """A feladat-főkönyv dolgozó feladatai és a Coordinator ügyei (a kérdésük a `fuggo_tetelek`-é)."""
    out = _ures()
    for f in (fk or {}).get("feladatok") or []:
        if f.get("allapot") != "dolgozik" or f.get("tipus") == "ugynok_futas":
            continue            # a feladat-ügynök futását az ügynök-forrás mutatja: egy tétel egyszer
        fid = int(f["id"])
        jel = f.get("jel") or f"#F{fid}"
        ugy = f.get("tipus") == "ugy"
        w = f.get("varakozas") or None
        out["fut"].append(tetel(
            f"feladat:{fid}", "ugy" if ugy else "feladat", "ügy" if ugy else (f.get("tipus_nev") or "feladat"),
            f"{jel} · {f.get('cim') or ''}", reszlet=f.get("cel") or "",
            mikor=(w or {}).get("kovetkezo") or f.get("letrehozva"),
            mikor_cimke="következő ellenőrzés" if w and w.get("kovetkezo") else "indult",
            allapot=f"vár: {w['szoveg']}" if w and w.get("szoveg") else (f.get("allapot_nev") or "dolgozik"),
            allapot_fajta="fut",
            gazda="Coordinator" if ugy else FT.SZEREP_NEV.get((f.get("forras") or {}).get("szerep") or "", "Claus"),
            muveletek=[muvelet("leallit", "Leállítás", ut=UT_FK_LEALLIT, body={"id": fid}, vesz=True,
                               megerosit=f"Leállítsam a {jel} feladatot? A már elindult kifelé ható lépés "
                                         "befejeződik, új nem indul.", siker="Leállítva."),
                       muvelet("megnyit", "Részletek", nezet={"tipus": "fokonyv", "id": fid})]))
    return out


def hivas_tetelek(sorok: list, most: float | None = None) -> dict:
    """Az időzített hívások (`hivas_utemezo.tar().lista()`): jóváhagyva → ütemezve, kiadva / fut → fut. A leállítás a
    `hivas` eszköz `torol` művelete (a futó hívást a gép nem teszi le, de újra nem próbálja — kimondva)."""
    import hivas_utemezo as H
    most = time.time() if most is None else most
    out = _ures()
    for s in sorok or []:
        a = s.get("allapot")
        kid = int(s["id"])
        nev = H.nev_sor(s)
        cim = f"Hívás #{kid} · {nev}"
        tema = f"Téma: {FT._egysor(s.get('cel'))}" if s.get("cel") else ""
        ido_szo = H.ido_cimke(float(s["ido"]), most) if s.get("ido") else ""
        gazda = "Claus · hangügynök"
        if a == "jovahagyva":
            out["utemezve"].append(tetel(
                f"hivas:{kid}", "hivas", "hívás", cim, reszlet=tema, mikor=s.get("kovetkezo") or s.get("ido"),
                mikor_cimke="hívás", allapot="újrapróba" if int(s.get("proba") or 0) > 0 else "jóváhagyva",
                allapot_fajta="utemezett", gazda=gazda,
                muveletek=[FT.hivas_torol_muvelet(kid, nev, ido_szo, cimke="Leállítás", ige="Leállítsam")]))
        elif a in ("kiadva", "fut"):
            leallitva = bool((s.get("jovahagyas") or {}).get("leallitva"))
            muv = []
            if not leallitva:
                m = FT.hivas_torol_muvelet(kid, nev, "", cimke="Leállítás", ige="Leállítsam")
                if a == "fut":
                    m["megerosit"] = f"Leállítsam a #{kid} hívást ({nev})? {H.FUT_JEGYZET}"
                muv.append(m)
            out["fut"].append(tetel(
                f"hivas:{kid}", "hivas", "hívás", cim, reszlet=tema, mikor=s.get("kiadva") or s.get("ido"),
                mikor_cimke="indult",
                allapot="leállítva, újra nem hív" if leallitva else "hív most" if a == "fut" else "a gép indítja",
                allapot_fajta="fut", gazda=gazda, muveletek=muv))
    return out


FABER_FUT = {"uj": "sorban", "dolgozik": "dolgozik"}


def faber_sor_tetelek(nyitott: list) -> dict:
    """A Faber-sor (`faber_sor`) dolgozó és sorban álló kérelmei. A futást a Bridge nem tudja megállítani: gomb nincs."""
    out = _ures()
    for x in nyitott or []:
        a = x.get("allapot")
        if a not in FABER_FUT:
            continue
        kid = int(x["id"])
        out["fut"].append(tetel(f"faber:{kid}", "faber", "Faber-kérelem", f"Faber #{kid} · {x.get('kivansag') or ''}",
                                mikor=x.get("letrehozva"), mikor_cimke="kérte", allapot=FABER_FUT[a],
                                allapot_fajta="fut" if a == "dolgozik" else "semleges", gazda="Faber",
                                repo=x.get("repo") or None,
                                muveletek=[muvelet("megnyit", "Faber ablaka", nezet={"tipus": "ugynok", "id": "faber"})]))
    return out


def ugynok_tetelek(lista: list) -> dict:
    """A feladat-ügynökök (`feladat_ugynok.lista`): a leállítás a kabin meglévő útja (az ütemezés szünetel, a futó munka
    megáll; az ablakában újraindítható)."""
    out = _ures()
    for f in lista or []:
        uid, nev = f["id"], f.get("nev") or "feladat-ügynök"
        ablak = muvelet("megnyit", "Az ügynök ablaka", nezet={"tipus": "ugynok", "id": uid})
        if f.get("fut"):
            out["fut"].append(tetel(
                f"ugynok:{uid}", "ugynok", "feladat-ügynök", nev, reszlet=f.get("feladat") or "", allapot="dolgozik",
                allapot_fajta="fut", gazda=f.get("modell_nev") or nev,
                muveletek=[muvelet("leallit", "Leállítás", ut=UT_UGYNOK, body={"id": uid, "muvelet": "leallit"},
                                   vesz=True, siker=f"Leállítva: {nev}.",
                                   megerosit=f"Leállítsam: „{nev}”? A futás megáll, az ütemezés szünetel; az "
                                             "ablakában újraindíthatod."), ablak]))
        elif f.get("allapot") == "aktiv" and f.get("kovetkezo"):
            out["utemezve"].append(tetel(
                f"ugynok:{uid}", "ugynok", "feladat-ügynök", nev, reszlet=f.get("feladat") or "",
                mikor=f["kovetkezo"], mikor_cimke="következő futás", allapot=f.get("utemezes_szoveg") or "ütemezve",
                allapot_fajta="utemezett", gazda=f.get("modell_nev") or nev,
                muveletek=[muvelet("leallit", "Szüneteltetem", ut=UT_UGYNOK, body={"id": uid, "muvelet": "leallit"},
                                   vesz=True, siker=f"Szünetel: {nev}.",
                                   megerosit=f"Szüneteltessem: „{nev}”? Az ütemezése megmarad; az ablakában "
                                             "újraindíthatod."), ablak]))
    return out


def _recept_kovetkezo(nev: str, cron: str, most: datetime) -> datetime | None:
    """A következő futás a `cron_rend` szerint (a recept saját időzónájával, ha van; különben Budapest)."""
    import cron_rend
    try:
        z = cron_rend.zona((cron_rend.beallitas(nev) or {}).get("idozona"))
    except Exception:  # noqa: BLE001 — a beállítás nem olvasható: Budapest-idő (mint a cron-szál)
        z = BP
    return cron_rend.kovetkezo_slot(cron, most, z)


def recept_tetelek(sorok: list, most: datetime | None = None, kovetkezo=None) -> dict:
    """A receptek ütemezése (`pyramid_recipes`, a cron-szál feltétele: `enabled`, `cron_enabled`, van menetrend).
    A feladat-ügynök receptje (`ugynok_…`) az ügynök-forrásé. A kikapcsolás az egyetlen ütemező íróval megy
    (`apply_schedule(…, "off")`): a recept megmarad, kézzel futtatható."""
    import feladat_ugynok
    most = most or datetime.now(timezone.utc)
    kovetkezo = kovetkezo or _recept_kovetkezo
    out = _ures()
    for r in sorok or []:
        nev, cron = str(r.get("name") or ""), str(r.get("cron_schedule") or "").strip()
        if not nev or not cron or nev.startswith(feladat_ugynok.ELOTAG):
            continue
        try:
            kov = kovetkezo(nev, cron, most)
        except Exception:  # noqa: BLE001 — érvénytelen menetrend: a tétel idő nélkül, de látszik
            kov = None
        utem = feladat_ugynok.utemezes_szoveg(cron)
        leiras = str(r.get("description") or "")
        if leiras.lstrip().startswith(("{", "[")):
            leiras = ""                  # gépi meta (JSON), nem a Kommandantnak szól
        modell = str(r.get("cron_model") or "")
        gazda = "Agora" if nev.startswith("agora_") else MODELL_NEV.get(modell, modell or "Claus")
        out["utemezve"].append(tetel(
            f"recept:{nev}", "recept", "recept", nev.replace("_", " "), reszlet=leiras, mikor=kov,
            mikor_cimke="következő futás", allapot=utem, allapot_fajta="utemezett", gazda=gazda, cron=cron,
            muveletek=[muvelet("kikapcsol", "Kikapcsolom", ut=UT_RECEPT_KI, body={"nev": nev}, vesz=True,
                               siker=f"Kikapcsolva: {nev} ütemezése.",
                               megerosit=f"Kikapcsolod a(z) „{nev}” ütemezését ({utem})? A recept megmarad, kézzel "
                                         f"futtatható; a menetrend ({cron}) törlődik, újra be kell állítani.")]))
    return out


def nachtschicht_tetelek(*, bekapcsolva: bool, indulas: tuple, ablak_vege: tuple, futas: dict | None,
                         eletjel: dict | None, fut_most: bool, csend_s: float, most: datetime,
                         ido: float | None = None) -> dict:
    """A Nachtschicht: a következő indulás (naponta egyszer, az ablakban), és ha most fut. Gomb nincs: a kikapcsolás
    környezeti kapcsoló (`NACHTSCHICHT`), futás közbeni megállító út nincs."""
    out = _ures()
    bp = most.astimezone(BP)
    nap = bp.date().isoformat()
    jel = eletjel or {}
    ido = time.time() if ido is None else ido
    fut = fut_most or (jel.get("datum") == nap and jel.get("allapot") == "fut"
                       and ido - float(jel.get("ido") or 0) < csend_s)
    cim = "Nachtschicht · éjszakai előkészítés"
    if fut:
        out["fut"].append(tetel("nachtschicht:fut", "nachtschicht", "éjszakai műszak", cim,
                                reszlet="Átnézi a napodat, és előre megcsinálja, amit kérni fogsz.",
                                mikor=(futas or {}).get("ido"), mikor_cimke="indult", allapot="dolgozik",
                                allapot_fajta="fut", gazda="Nachtschicht"))
    if bekapcsolva:
        ma_indul = bp.replace(hour=indulas[0], minute=indulas[1], second=0, microsecond=0)
        if (futas or {}).get("datum") == nap or (bp.hour, bp.minute) >= tuple(ablak_vege):
            kov = ma_indul + timedelta(days=1)
        else:
            kov = max(ma_indul, bp)
        out["utemezve"].append(tetel(
            "nachtschicht:kovetkezo", "nachtschicht", "éjszakai műszak", cim,
            reszlet="Átnézi a napodat, és reggelre előkészíti, amit kérni fogsz. Kifelé semmit nem küld.",
            mikor=kov, mikor_cimke="indulás", allapot=f"naponta {indulas[0]}:{indulas[1]:02d}",
            allapot_fajta="utemezett", gazda="Nachtschicht"))
    return out


PYRAMID_FUT = {"fut": "fut", "vegrehajtas": "végrehajtás"}


def vita_tetelek(vitak: list) -> dict:
    """A futó Pyramid-viták (a döntésre várók a `fuggo_tetelek`-éi). Leállítás a vita meglévő útja
    (`/api/ui/vita/{id}/muvelet` leallit) — csak a futó vitánál; végrehajtás közben megállító gomb nincs."""
    out = _ures()
    for v in vitak or []:
        a = (v.get("st") or {}).get("allapot")
        if a not in PYRAMID_FUT:
            continue
        vid = int(v["id"])
        muv = ([muvelet("leallit", "Leállítás", ut=f"/api/ui/vita/{vid}/muvelet", body={"muvelet": "leallit"},
                        vesz=True, siker="Leállítva — a Tovább gomb onnan folytatja.",
                        megerosit=f"Leállítsam a #{vid} vitát? A Tovább gomb onnan folytatja.")] if a == "fut" else [])
        out["fut"].append(tetel(f"vita:{vid}", "vita", "Pyramid-vita", f"Vita #{vid} · {v.get('cim') or ''}",
                                mikor=v.get("ido"), mikor_cimke="indult", allapot=PYRAMID_FUT[a], allapot_fajta="fut",
                                gazda="Pyramid",
                                muveletek=muv + [muvelet("megnyit", "Megnyitom", nezet={"tipus": "vita", "id": vid})]))
    return out


def kozos_tetelek(lista: list) -> dict:
    """A közös feladatok (`ui_kabin.kozos_feladatok`), amelyek most dolgoznak. Leállító út nincs (magától lezárul)."""
    out = _ures()
    for f in lista or []:
        if f.get("fajta") != "fut":
            continue
        fid = int(f["id"])
        out["fut"].append(tetel(f"kozos:{fid}", "kozos", "közös feladat", f"#{fid} · {f.get('cim') or ''}",
                                reszlet=f.get("reszlet") or "", mikor=f.get("ido"), mikor_cimke="indult",
                                allapot=f.get("allapot_szoveg") or "dolgozik", allapot_fajta="fut",
                                gazda="Kimi, DeepSeek, Ergo",
                                muveletek=[muvelet("megnyit", "Hol tart", nezet={"tipus": "kozos", "id": fid})]))
    return out


# ══ 3. A FORRÁSOK OLVASÁSA ════════════════════════════════════════════════════════════════════════════════════════

def _forras_fokonyv(k: dict) -> dict:
    import feladat_fokonyv
    fk = feladat_fokonyv.kabin_lista()
    if fk.get("hiba"):
        raise RuntimeError(fk["hiba"])
    return fokonyv_tetelek(fk)


def _forras_hivas(k: dict) -> dict:
    import hivas_utemezo
    return hivas_tetelek(hivas_utemezo.tar().lista(100), k["most"].timestamp())


def _forras_faber_sor(k: dict) -> dict:
    import faber_sor
    return faber_sor_tetelek(faber_sor.sor().lista(60, allapotok=faber_sor.NYITOTT))


def _forras_ugynokok(k: dict) -> dict:
    import feladat_ugynok
    conn = k["get_db"]()
    try:
        return ugynok_tetelek(feladat_ugynok.lista(conn))
    finally:
        conn.close()


def _forras_receptek(k: dict) -> dict:
    conn = k["get_db"]()
    try:
        sorok = conn.execute("SELECT name, description, cron_schedule, cron_model FROM pyramid_recipes "
                             "WHERE cron_enabled = 1 AND cron_schedule IS NOT NULL AND enabled = 1 "
                             "ORDER BY name").fetchall()
    finally:
        conn.close()
    return recept_tetelek([dict(r) for r in sorok], k["most"])


def _forras_nachtschicht(k: dict) -> dict:
    import nachtschicht as N
    return nachtschicht_tetelek(bekapcsolva=N.bekapcsolva(), indulas=N.indulas(), ablak_vege=N.ABLAK_VEGE,
                                futas=N._sm_olvas(k["get_db"], N.KULCS_FUTAS),
                                eletjel=N._sm_olvas(k["get_db"], N.KULCS_ELETJEL),
                                fut_most=bool(N._FUTO), csend_s=N.UJRA_CSEND_S, most=k["most"])


def _forras_vitak(k: dict) -> dict:
    from pyramid import vita as pv
    conn = k["get_db"]()
    try:
        sorok = conn.execute("SELECT id, topic, created_at, resolution FROM discussions WHERE status = 'open' "
                             "ORDER BY created_at DESC LIMIT 30").fetchall()
    finally:
        conn.close()
    return vita_tetelek([{"id": r["id"], "cim": r["topic"], "ido": r["created_at"],
                          "st": pv.allapot_ertelmez(r["resolution"])} for r in sorok])


def _forras_kozos(k: dict) -> dict:
    import ui_kabin
    conn = k["get_db"]()
    try:
        return kozos_tetelek(ui_kabin.kozos_feladatok(conn))
    finally:
        conn.close()


#: (kulcs, a Kommandantnak szóló név, olvasó) — a név ugyanaz, mint a `fuggo_tetelek` azonos táráé: a kliens a bukott
#: forrásokat név szerint egyszer mondja ki
FORRASOK = (
    ("fokonyv", "Feladatok és ügyek", _forras_fokonyv),
    ("hivas", "Hívások", _forras_hivas),
    ("faber_sor", "Faber-sor", _forras_faber_sor),
    ("ugynokok", "Feladat-ügynökök", _forras_ugynokok),
    ("receptek", "Receptek ütemezése", _forras_receptek),
    ("nachtschicht", "Nachtschicht", _forras_nachtschicht),
    ("vitak", "Pyramid-viták", _forras_vitak),
    ("kozos", "Közös feladatok", _forras_kozos),
)


def _rendez(out: dict) -> dict:
    """Fut: a legfrissebb elöl; ütemezve: a legközelebbi elöl (a „Rád vár” sorrendje a `fuggo_tetelek`-é: a legrégebben
    váró elöl). A leállító gomb nélküli futó / ütemezett tétel kimondja: innen nem állítható le."""
    out["fut"].sort(key=lambda t: t.get("mikor") or "", reverse=True)
    out["utemezve"].sort(key=lambda t: t.get("mikor") or "9999")
    for lista in ("fut", "utemezve"):
        for t in out[lista]:
            if not any(m["fajta"] in LEALLITO for m in t["muveletek"]):
                t["leallitas_nincs"] = True
    return out


async def attekintes(deps: dict, *, most: datetime | None = None, forrasok=FORRASOK, fuggo_forrasok=None,
                     idokorlat: float = FORRAS_IDOKORLAT_S, szamtar=None) -> dict:
    """A nézet adata. Minden forrás külön szálon, időkorláttal; a bukott forrás kimondva (`forrasok[].ok = False`), a
    többi lista él. A „Rád vár” a `fuggo_tetelek.gyujt()` — vele párhuzamosan."""
    most = most or datetime.now(timezone.utc)
    k = {"get_db": deps["get_db"], "most": most}
    eredmeny: dict[str, dict | Exception] = {}

    async def egy(kulcs, fv):
        try:
            eredmeny[kulcs] = await asyncio.wait_for(asyncio.to_thread(fv, k), idokorlat)
        except Exception as e:  # noqa: BLE001 — a forrás bukása nem viszi el a nézetet
            logger.warning("kabin_attekintes: a(z) %s forrás nem olvasható (%s: %s)", kulcs, type(e).__name__,
                           str(e)[:200])
            eredmeny[kulcs] = e

    fuggo_kw = {"forrasok": fuggo_forrasok} if fuggo_forrasok is not None else {}
    gy_feladat = asyncio.ensure_future(FT.gyujt(deps, most=most.timestamp(), idokorlat=idokorlat, tar=szamtar,
                                                **fuggo_kw))
    await asyncio.gather(*(egy(kl, fv) for kl, _, fv in forrasok))
    gy = await gy_feladat
    out = _ures()
    allapot = []
    for kulcs, nev, _ in forrasok:
        r = eredmeny.get(kulcs)
        if isinstance(r, dict):
            for lista in out:
                out[lista].extend(r.get(lista) or [])
            allapot.append({"kulcs": kulcs, "nev": nev, "ok": True})
        else:
            allapot.append({"kulcs": kulcs, "nev": nev, "ok": False, "hiba": NEM_ELERHETO,
                            "ok_nev": type(r).__name__ if r is not None else "nincs adat"})
    _rendez(out)
    rad_var = [fuggo_tetel(t) for t in gy]
    forras_allapot = [{**f, "kulcs": f"fuggo:{f['kulcs']}"} for f in gy.forrasok] + allapot
    return {"most": most.isoformat(), "fut": out["fut"], "utemezve": out["utemezve"], "rad_var": rad_var,
            "szamok": {"fut": len(out["fut"]), "utemezve": len(out["utemezve"]), "rad_var": len(rad_var)},
            "forrasok": forras_allapot, "szamozas": gy.szamozas,
            "nem_elerheto": sorted({f["nev"] for f in forras_allapot if not f["ok"]})}


# ══ 4. A RECEPT KIKAPCSOLÁSA (meglévő függvény: az egyetlen ütemező író) ════════════════════════════════════════════

def recept_kikapcsol(nev: str, get_db) -> tuple[dict, int]:
    """Egy recept ütemezése ki — az egyetlen ütemező íróval (`plugins.recipes.apply_schedule(…, "off")`). A feladat-
    ügynök receptje nem ide tartozik (annak a leállítása az ügynök útja: az ütemezése megmarad). → (válasz, HTTP-kód)."""
    import feladat_ugynok
    from plugins import recipes
    nev = str(nev or "").strip()
    if not nev:
        return {"hiba": "melyik recept?"}, 400
    if nev.startswith(feladat_ugynok.ELOTAG):
        return {"hiba": "ez egy feladat-ügynök: az ablakában állítsd le (az ütemezése megmarad)"}, 400
    conn = get_db()
    try:
        sor = conn.execute("SELECT cron_schedule, cron_enabled FROM pyramid_recipes WHERE name = ?", (nev,)).fetchone()
        if sor is None:
            return {"hiba": f"nincs ilyen recept: {nev}"}, 404
        if not sor["cron_schedule"] or not sor["cron_enabled"]:
            return {"hiba": f"a(z) {nev} nincs ütemezve"}, 409
        regi = sor["cron_schedule"]
        out = recipes.apply_schedule(conn, nev, "off")
        if out.get("error"):
            return {"hiba": out["error"]}, 409
        conn.commit()
    finally:
        conn.close()
    logger.warning("kabin_attekintes: a(z) %s ütemezése a kabinból kikapcsolva (volt: %s)", nev, regi)
    return {"ok": True, "uzenet": f"Kikapcsolva: {nev} ütemezése (volt: {regi}). A recept megmaradt, kézzel futtatható.",
            "volt": regi}, 200


# ══ 5. A KABIN ÚTJAI ══════════════════════════════════════════════════════════════════════════════════════════════

def utak(vedett, torzs, deps) -> list[tuple]:
    """Az Áttekintés útjai a kabin kapujával (`vedett`), törzs-olvasójával (`torzs`); `deps`: () → a kabin függőségei
    (`ui_kabin._DEPS`: get_db, bot_token)."""

    @vedett
    async def api_attekintes(request: Request):
        return JSONResponse(await attekintes(deps()))

    @vedett
    async def api_hivas_torol(request: Request):
        b = await torzs(request)
        try:
            kid = int(str(b.get("id")).lstrip("#"))
        except (TypeError, ValueError):
            return JSONResponse({"hiba": "melyik hívás? (id)"}, status_code=400)
        out, kod = await FT.hivas_torol(kid, deps()["get_db"])
        return JSONResponse(out, status_code=kod)

    @vedett
    async def api_recept_kikapcsol(request: Request):
        b = await torzs(request)
        out, kod = await asyncio.to_thread(recept_kikapcsol, str(b.get("nev") or ""), deps()["get_db"])
        return JSONResponse(out, status_code=kod)

    return [
        ("/api/ui/attekintes", ["GET"], api_attekintes),
        (UT_HIVAS_TOROL, ["POST"], api_hivas_torol),
        (UT_RECEPT_KI, ["POST"], api_recept_kikapcsol),
    ]
