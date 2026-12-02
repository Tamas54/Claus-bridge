"""SIABOT-BEKÖTÉS (2026-12-02, a Hermes-átvétel egyesítése) — a csomagok egymás közti horgai EGY helyen.

MIÉRT
-----
A Kommandant (12-02): „amiket átvettünk, utána simítsuk bele a mi SIA bridge-rendszerünkbe” — „ez a SIABOT”. A Hermes-
átvétel kilenc csomagban, párhuzamosan készült (skill, memória, megállási kapu, munkasor, kezdeményezés, biztonság,
Faber, csatornák). Mindegyik hagyott egy-egy horgot a másiknak („a bekötés egy sor: …”). Ha ezek a sorok szétszórva a
csomagok moduljaiba kerülnek, senki nem látja egyben, mi mivel van összekötve, és egy teszt sem védi az egészet. Ezért
itt van mind: egy függvény köti be őket (`bekot`), egy cron-lépés hajtja a kettőt, amelyiknek ütem kell (`cron_lepes`).

HOGYAN
------
* MINDEN HOROG SOSEM DOB: egy bekötés hibája naplózva, a többi megy tovább (a Bridge mintája). A `bekot` többször is
  hívható (a regisztrációk név szerint cserélnek, nem halmozódnak).
* AMI ITT NINCS, MERT A HELYE MÁSHOL VAN: a munkasor bizalmi osztálya a `bizalom._ARG_FUGGO`-ban (a kapu táblája az
  egyetlen forrás); a munkasor → feladat-főkönyv jelzése a `munkasor_bekotes`-ben (a saját csomagja); a Faber skill-
  beépítése a `faber_fejleszt.skill_beepit`-ben (a skill-tárba és a skill-naplóba ír).

A BEKÖTÉSEK (mi → mivel)
------------------------
1. MUNKASOR ↔ MEGÁLLÁSI KAPU: a kártya „kész”-e a bizonyítéknaplón megy át (`bizonyiteknaplo.kesz_kapu`). A kapu
   módja a `MEGALLASI_KAPU` (alap `arnyek`): árnyékban az ítélet csak naplóba megy, a kártya lezárul (mint ma); `be`:
   bizonyíték nélkül nincs kész; `ki`: a kapu nyitva.
2. MUNKASOR ↔ INCIDENS: a zárolt, elakadt, hurokba futott kártya incidens (csoportosítva, nyugtázható a kabinban). A
   keret elfogyása és a tábla vége nem hiba: nem incidens; a tábla vége a tábla incidenseit megoldottnak jelöli. Riasztás
   NEM megy innen: a munkasor a tábla gazdájának (a főkönyvi feladatnak) már jelzett — egy ügy, egy gazda.
3. FABER ↔ JAVASLAT (az első kapu): a gépi Faber indulás előtti kártyája (`faber:kapu`, `kapu = indulas`) a kabin
   Javaslatok kártyáján is megjelenik (`javaslat`, forrás `faber`). A kabin „Kérem”-je ugyanaz, mint a Telegram „Kezdd
   el”-je (a Faber egyszer használatos kódjával, a relayen); a „Nem kell” ugyanaz, mint a „Nem kell”. Ha a Kommandant a
   Telegram-gombot nyomta, a javaslat magától lezárul (a Faber eseménye alapján) — nincs két nyitott kártya ugyanarról.
   Telegram-kártya a javaslatból NEM megy (a Faber a sajátját már elküldte: nincs második papír).
   H2-KAPU: a Faber a (b) kártya előtt a `POST /api/faber/sor/bizonyitek` úton kérdezi meg, igazolt-e a „kész” (a
   bizonyítéknapló, `faber:<kérelem>` kulcson). H2-MUNKASOR: a munkasor Faber-útjai (`/api/faber/sor/munkasor/…`)
   élnek; a Faber sávja a bontó névsorába csak `MUNKASOR_FABER=be`-vel kerül (alap KI, amíg a gépi Faber nem húz).
4. KEZDEMÉNYEZÉS ↔ SKILL: a skill-tervrajzok forrása a skill-tár (mindkét útmutató-gyökér és a megtanult skillek), a
   használat a skill-tár számlálója (`use_count`).
5. A REGGELI BLOKK: a Nachtschicht reggeli jelentésében EGY blokk — mit tanult a rendszer (a tanulókör és a kurátor
   sora, `tanulokor.napi_sor`) és a napi javaslat-magvetés (`kezdemenyezes.reggeli_magvetes`). Ha a jelentés
   elmaradt (Nachtschicht ki), a 10 órás út viszi: a napi sor az első javaslat-kártyán. Naponta egyszer.
6. HASZNÁLAT → FABER (hetente, hétfőn 07:30 után): a `hasznalat.faber_hasznalat(napok=7)` mérten lassú, drága, hibás
   tételei FEJLESZT-ötletként a Fabernek (`faber_fejleszt.jelez(forras="hasznalat")`, a mércével és a mért számmal);
   a Faber első kapuja megkérdezi a Kommandantot. A „sosem használt” NEM megy: a skillek életciklusát a kurátor viszi a
   saját számlálójából (nincs második jel). Kapcsoló: `HASZNALAT_FABER` (alap `be`), `HASZNALAT_FABER_MAX` (3 / hét).
7. CSATORNÁK ↔ FENYEGETÉS-JELÖLÉS: a bejövő csatornaszöveg (e-mail, Signal …) a modell előtt a h4 jelölőjén megy át
   (`fenyegetes.vizsgal`): gyanús tartalomnál egy figyelmeztető sor kerül elé; eldobás nincs.
8. ÉLESÍTÉS → KÉPESSÉGLAP (12-02): induláskor a futó commit (`RAILWAY_GIT_COMMIT_SHA`) a képességlap élesítés-
   naplójába (`kepessegek.elesites_rogzit`, háttérszálon; Railway-változó nélkül semmit nem ír).

MIT AD
------
`bekot(get_db=…, bot_token=…)` (a server egyszer hívja), `cron_lepes(most_bp, get_db=…)` (a cron percenként),
`allapot()` (mi van bekötve — teszt és kabin), és a bekötött függvények külön is (teszthez).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

logger = logging.getLogger("siabot_bekotes")
_BP = ZoneInfo("Europe/Budapest")

_DEPS: dict[str, Any] = {}
_ALLAPOT: dict[str, str] = {}
KI_ERTEKEK = ("0", "ki", "off", "nem", "false", "no")


def _hivas(nev: str, fv: Callable[[], Any]) -> None:
    try:
        fv()
        _ALLAPOT[nev] = "ok"
    except Exception as e:  # noqa: BLE001 — egy bekötés hibája nem viheti el a többit
        _ALLAPOT[nev] = f"hiba: {type(e).__name__}: {str(e)[:160]}"
        logger.error("siabot: a(z) %s bekötése bukott (a Bridge megy tovább): %s", nev, e)


def allapot() -> dict[str, str]:
    """Bekötésenként: „ok” vagy a hiba szövege."""
    return dict(_ALLAPOT)


# ══ 1. MUNKASOR ↔ MEGÁLLÁSI KAPU ══════════════════════════════════════════════════════════════════════════════

def munkasor_bizonyitek_kapu(kartya: dict, bizonyitek: list) -> tuple[bool, str]:
    """A munkasor kész-kapuja a bizonyítéknaplón, a megállási kapu módja szerint. Sosem dob (a hibája zárt: a munkasor
    a kapu hibáját elutasításnak veszi)."""
    import bizonyiteknaplo
    import megallasi_kapu
    m = megallasi_kapu.mod()
    if m == "ki":
        return True, "a megállási kapu ki"
    ok, indok = bizonyiteknaplo.kesz_kapu(kartya, bizonyitek)
    if ok or m == "be":
        return ok, indok
    logger.info("munkasor (árnyék): a kész-kapu visszatolta volna a(z) %s kártyát: %s", kartya.get("munka"), indok)
    return True, f"árnyék — élesben visszatolná: {indok}"


# ══ 2. MUNKASOR ↔ INCIDENS ════════════════════════════════════════════════════════════════════════════════════

INCIDENS_FAJTAK = ("zarolva", "elakadt", "hurok")


def munkasor_incidens(fajta: str, adat: dict) -> None:
    """A munkasor jelzése incidensbe (csak nyilvántartás; a riasztás a tábla gazdájáé). Sosem dob."""
    try:
        import incidens
        feladat = f"munkasor:{adat.get('tabla_id') or '?'}"
        if fajta in INCIDENS_FAJTAK:
            hiba = str(adat.get("hiba") or adat.get("ok") or fajta)
            incidens.felvesz(feladat, f"{fajta}: {hiba}", forras="munkasor")
        elif fajta == "tabla_kesz":
            incidens.megoldva(feladat)
    except Exception as e:  # noqa: BLE001
        logger.warning("siabot: a munkasor-incidens horga hibás: %s", e)


# ══ 3. FABER ↔ JAVASLAT (az első kapu) ════════════════════════════════════════════════════════════════════════

FABER_KAPU_KULCS = "siabot_faber_kapu_latott"
_SOR = re.compile(r"^(Cél|Hiány|Adat|Mit építek|Nettó haszon|Etalon|Mérce):\s*(.+)$", re.MULTILINE)
#: a Faber eseményei, amelyek az első kapu döntését jelentik (a Telegram-gombról)
FABER_INDULT = ("uj", "dolgozik", "jovahagyasra_var", "elesitve", "nincs_valtozas", "bukott", "nem_tudta",
                "keret_elfogyott")


def _faber_mezok(jelentes: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip() for m in _SOR.finditer(str(jelentes or ""))}


def faber_javaslat_terv(d: dict) -> tuple[str, str, dict]:
    """A gépi Faber `faber:kapu` (indulás) adata → (cím, leírás, terv) a javaslat-felületnek, az ajánlási szabály
    mezőivel (a Faber kártyájából: cél, adat, nettó haszon + teljes költség, etalon)."""
    kid = int(d.get("id") or 0)
    f = _faber_mezok(d.get("jelentes"))
    koltseg = d.get("koltseg_usd")
    ido = d.get("ido_perc")
    teljes = (f"teljes költség ~${float(koltseg):.2f}" if koltseg is not None else "teljes költség: a Faber kártyáján")
    if ido is not None:
        teljes += f" és ~{ido} perc gépidő, tőled két gombnyomás"
    mit = f.get("Mit építek") or str(d.get("kivansag") or "")[:200]
    terv = {"tipus": "faber", "kid": kid, "repo": d.get("repo") or "bridge", "hiany": f.get("Hiány") or "",
            "mit_epit": mit, "letrafok": d.get("letrafok") or "", "koltseg_usd": koltseg,
            "meres": {"cel": f.get("Cél") or mit, "adat": f.get("Adat") or f"a Faber #{kid} kérelme (a te kérésed)",
                      "netto": f"{f.get('Nettó haszon') or 'a mérce 30 nap után méri'}; {teljes}",
                      "etalon": f.get("Etalon") or "ha nem építi meg, marad, ahogy van",
                      "felteves": f.get("Mérce") or str(d.get("merce") or "")}}
    return f"Faber #{kid}: {mit}"[:200], str(d.get("kivansag") or "")[:1000], terv


def _faber_kod(get_db, kid: int) -> str | None:
    """A kérelem LEGUTÓBBI első-kapu kódja (a Faber minden újraküldéskor újat ad)."""
    conn = get_db()
    try:
        sorok = conn.execute("SELECT message FROM messages WHERE sender = 'faber' AND subject = 'faber:kapu' "
                             "ORDER BY id DESC LIMIT 400").fetchall()
    finally:
        conn.close()
    for r in sorok:
        try:
            d = json.loads(r["message"] if not isinstance(r, tuple) else r[0])
        except (ValueError, TypeError):
            continue
        if int(d.get("id") or 0) == int(kid) and d.get("kapu") == "indulas" and d.get("kod"):
            return str(d["kod"])
    return None


def _faber_gomb(rekord: dict, dontes: str) -> dict:
    """A Faber egyszer használatos gombja a relayen (`mehet|megse:<szám>:<kód>`) — pontosan az, amit a Telegram-gomb
    küldene. → {ok, uzenet} vagy {error}."""
    import faber_relay
    t = rekord.get("terv") or {}
    kid = int(t.get("kid") or 0)
    get_db = _DEPS.get("get_db")
    tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
    if not (kid and get_db):
        return {"error": "a Faber-kérelem száma vagy a Bridge adatbázisa hiányzik"}
    kod = _faber_kod(get_db, kid)
    if not kod:
        return {"error": f"a Faber #{kid} első kapujának kódja nem található (a kártya elavult?)"}
    adat = f"{dontes}:{kid}:{kod}"
    if not faber_relay.gomb_e(adat):
        return {"error": "érvénytelen Faber-gomb"}
    conn = get_db()
    try:
        mid = faber_relay.tovabbit(conn, tok, "gomb", adat, datetime.now(timezone.utc).isoformat())
    finally:
        conn.close()
    if not mid:
        return {"error": "a Faber-relay nem érhető el (nincs bot-token)"}
    if dontes == "mehet":
        return {"ok": True, "mid": mid, "uzenet": f"Rendben, a Faber #{kid} nekiáll árnyékban (saját ágon, a futó "
                                                  "rendszer érintetlen), és beépítés előtt újra megkérdez."}
    return {"ok": True, "mid": mid, "uzenet": f"A Faber #{kid} ötlete elvetve; nem jön újra."}


def faber_elfogad(rekord: dict, *, ki: str = "kommandant") -> dict:
    """A javaslat „Kérem”-je a Faber-kártyán. A Faber saját kártyájából jött javaslatnál a Faber gombja; ha a javaslat
    nem a Faber kártyájából jött (régi út), a `javaslat` tartaléka (aláírt kívánság a relayen)."""
    if (rekord.get("terv") or {}).get("kid"):
        return _faber_gomb(rekord, "mehet")
    import javaslat
    return javaslat._faber_elfogad(rekord, ki=ki)


def faber_elvet(rekord: dict, *, ki: str = "kommandant") -> None:
    if (rekord.get("terv") or {}).get("kid"):
        out = _faber_gomb(rekord, "megse")
        if out.get("error"):
            logger.warning("siabot: a Faber „Nem kell” nem ment át: %s", out["error"])


def faber_kapu_javaslatba(get_db, *, kv=None) -> dict:
    """A Faber új első-kapu kártyái → javaslat; a Faber eseményei → a függő javaslat lezárása. Az első futás csak
    megjegyzi, hol tart (a régi kártyákat nem hozza vissza). → {uj, lezart}. Sosem dob."""
    import javaslat
    import pgtar
    kv = kv or pgtar.kv()
    ki = {"uj": 0, "lezart": 0}
    try:
        latott = kv.olvas(FABER_KAPU_KULCS)
        conn = get_db()
        try:
            if latott is None:
                r = conn.execute("SELECT MAX(id) AS m FROM messages").fetchone()
                kv.ir(FABER_KAPU_KULCS, int((r["m"] if not isinstance(r, tuple) else r[0]) or 0) if r else 0)
                return ki
            sorok = [dict(r) for r in conn.execute(
                "SELECT id, subject, message FROM messages WHERE sender = 'faber' AND id > ? "
                "AND subject IN ('faber:kapu', 'faber:esemeny') ORDER BY id LIMIT 200", (int(latott),)).fetchall()]
        finally:
            conn.close()
        for r in sorok:
            try:
                d = json.loads(r["message"])
            except (ValueError, TypeError):
                continue
            kid = int(d.get("id") or 0)
            if not kid:
                continue
            if r["subject"] == "faber:kapu" and d.get("kapu") == "indulas":
                cim, leiras, terv = faber_javaslat_terv(d)
                try:
                    if javaslat.javaslat_felvesz(forras="faber", cim=cim, leiras=leiras, terv=terv,
                                                 dedup_kulcs=f"faber:{kid}"):
                        ki["uj"] += 1
                except ValueError as e:
                    logger.warning("siabot: a Faber #%s kártyája nem lett javaslat: %s", kid, e)
            elif r["subject"] == "faber:esemeny":
                a = str(d.get("allapot") or "")
                if a == "elvetve" or a in FABER_INDULT:
                    if javaslat.kulso_dontes(f"faber:{kid}", elfogadva=a != "elvetve",
                                             ok=f"a Faber-kártya gombján dőlt el ({a})"):
                        ki["lezart"] += 1
        if sorok:
            kv.ir(FABER_KAPU_KULCS, max(int(r["id"]) for r in sorok))
    except Exception as e:  # noqa: BLE001
        logger.warning("siabot: a Faber-kártyák átvétele hibás: %s", e)
    return ki


# ══ 4. KEZDEMÉNYEZÉS ↔ SKILL ══════════════════════════════════════════════════════════════════════════════════

def skill_forras():
    """(név, SKILL.md) párok a skill-tárból (a Kommandant hatóköre: mindkét útmutató-gyökér + a megtanult skillek);
    a kimaradt (alvó) skill nem."""
    import skill_kezelo as SK
    kv = SK.konyvtar()
    for nev, b in kv.bejegyzesek(SK.KOMMANDANT).items():
        if b.kimaradt:
            continue
        try:
            if b.pg:
                szoveg = kv.fajlok(b).get("SKILL.md")
            else:
                szoveg = (b.mappa / "SKILL.md").read_text(encoding="utf-8-sig")
        except Exception:  # noqa: BLE001
            continue
        if szoveg:
            yield nev, szoveg


def skill_hasznalat(nev: str) -> int:
    """A skill-tár használati számlálója (`use_count`; a Hermes skill_usage-é)."""
    import skill_kezelo as SK
    b = SK.konyvtar().keres(nev, SK.KOMMANDANT)
    return int(((b.rekord if b else None) or {}).get("use_count") or 0)


# ══ 5. A REGGELI BLOKK: mit tanult a rendszer + a napi javaslatok, EGY üzenetben ══════════════════════════════

NAPI_SOR_KULCS = "siabot_napi_sor_kozolve"


def napi_sor(*, kv=None, nap: str | None = None) -> str:
    """A napi „mit tanult” sor (a tanulókör és a kurátor sora, `tanulokor.napi_sor`), naponta EGYSZER — bármelyik út
    viszi ki (a reggeli jelentés vagy a 10 órás javaslat-kártya), a másik már nem ismétli. Sosem dob."""
    try:
        import pgtar
        kv = kv or pgtar.kv()
        nap = nap or datetime.now(timezone.utc).astimezone(_BP).date().isoformat()
        if kv.olvas(NAPI_SOR_KULCS) == nap:
            return ""
        try:
            import tanulokor
            sor = tanulokor.napi_sor()
        except ImportError:                                    # tanulókör nélkül a kurátor sora
            import skill_kurator
            sor = skill_kurator.utolso_sor()
        sor = str(sor or "").strip()
        if sor:
            kv.ir(NAPI_SOR_KULCS, nap)
        return sor
    except Exception as e:  # noqa: BLE001
        logger.warning("siabot: a napi sor nem készült el: %s", e)
        return ""


def reggeli_blokk(most_bp: datetime | None = None, *, kv=None) -> str:
    """A Nachtschicht reggeli jelentésének EGY blokkja: a napi sor (tanulókör + kurátor) és a napi javaslat-magvetés
    (a javaslatok szóban vagy a kabinban dönthetők; külön Telegram-kártya nem megy róluk — a 10 órás út már nem vet,
    mert a nap le van zárva). `JAVASLAT_TELEGRAM=ki` mellett a javaslat csak a kabinba kerül. Sosem dob."""
    sorok = []
    try:
        most_bp = most_bp or datetime.now(timezone.utc).astimezone(_BP)
        s = napi_sor(kv=kv, nap=most_bp.date().isoformat())
        if s:
            sorok.append(s)
        import javaslat
        import kezdemenyezes
        ujak = kezdemenyezes.reggeli_magvetes(most_bp, kv=kv)
        if ujak and kezdemenyezes.telegram_kartya():
            sorok.append("Új javaslat: " + "; ".join(f"{javaslat.JEL}{r['szam']} {r['cim']}" for r in ujak)
                         + f". Szóban: „{javaslat.JEL}<szám> kérem” / „… nem kell”; a kabinban: {javaslat.kabin_link()}")
    except Exception as e:  # noqa: BLE001
        logger.warning("siabot: a reggeli blokk hibás: %s", e)
    return "\n".join(sorok)


# ══ 6. HASZNÁLAT → FABER (hetente) ════════════════════════════════════════════════════════════════════════════

HASZNALAT_HET_KULCS = "siabot_hasznalat_faber_het"
HASZNALAT_ORA = (7, 30)


def hasznalat_mod() -> str:
    m = (os.environ.get("HASZNALAT_FABER") or "be").strip().lower()
    return "ki" if m in KI_ERTEKEK else ("arnyek" if m == "arnyek" else "be")


def hasznalat_max() -> int:
    try:
        return max(0, int((os.environ.get("HASZNALAT_FABER_MAX") or "3").strip()))
    except ValueError:
        return 3


def hasznalat_otletek(fh: dict) -> list[dict]:
    """A `faber_hasznalat` mért tételei FEJLESZT-ötletként (lassú, drága, hibás — a „sosem használt” nem)."""
    m = fh.get("merce") or {}
    forras = (fh.get("idoszak") or {}).get("forras") or "nyom"
    napok = (fh.get("idoszak") or {}).get("napok") or 7
    ki = []
    for x in fh.get("hibas") or []:
        ki.append({"kulcs": f"hibas|{x['nev']}", "letrafok": "eszkoz",
                   "hiany": f"A(z) `{x['nev']}` eszköz hívásainak {round(100 * float(x['hiba_arany']))}%-a hibás "
                            f"({x['hiba']}/{x['hivas']} hívás, {napok} nap).",
                   "epit": f"a(z) `{x['nev']}` eszköz hibájának javítása (az ok megkeresése a nyomban, teszt a hibára)",
                   "bizonyitek": f"{x['hiba']}/{x['hivas']} hibás hívás {napok} nap alatt ({forras})",
                   "merce": f"a következő {napok} napban a hibaarány {round(100 * float(m.get('hiba_arany', 0.3)))}% "
                            f"alatt"})
    for x in fh.get("lassu") or []:
        ido = float(x.get("kor_atlag_ido_s") or 0)
        db = x.get("hivas") or x.get("korok")
        ki.append({"kulcs": f"lassu|{x['mi']}|{x['nev']}", "letrafok": "eszkoz",
                   "hiany": f"A(z) `{x['nev']}` ({'eszköz' if x['mi'] == 'eszkoz' else 'kör-osztály'}) köre lassú: "
                            f"átlag {ido:.0f} mp ({db} alkalom, {napok} nap; a mérce {m.get('lassu_kor_s', 60):.0f} mp).",
                   "epit": f"a(z) `{x['nev']}` útjának gyorsítása (gyorsítótár, modell nélküli lépés, kisebb kérés), a "
                           f"minőség változatlan",
                   "bizonyitek": f"átlag {ido:.0f} mp / kör, {db} alkalom, {napok} nap ({forras})",
                   "merce": f"a következő {napok} napban az átlag {m.get('lassu_kor_s', 60):.0f} mp alatt"})
    for x in fh.get("draga") or []:
        usd = float(x.get("atlag_usd") or x.get("kor_atlag_usd") or 0)
        db = x.get("korok") or x.get("hivas")
        ki.append({"kulcs": f"draga|{x['mi']}|{x['nev']}", "letrafok": "eszkoz",
                   "hiany": f"A(z) `{x['nev']}` köre drága: átlag ${usd:.3f} ({db} alkalom, {napok} nap; a mérce "
                            f"${m.get('draga_kor_usd', 0.05):.2f}).",
                   "epit": f"a(z) `{x['nev']}` költségének csökkentése (gyorsítótár, rövidebb kontextus, modell nélküli "
                           f"lépés) — gyengébb modell NEM (a minőségből nem adunk lejjebb)",
                   "bizonyitek": f"átlag ${usd:.3f} / kör, {db} alkalom, {napok} nap ({forras})",
                   "merce": f"a következő {napok} napban az átlag ${m.get('draga_kor_usd', 0.05):.2f} alatt, ugyanazzal "
                            f"a minősítéssel"})
    return ki


def heti_hasznalat_faber(most_bp: datetime, *, kv=None, fh: dict | None = None, jelez=None) -> dict:
    """Hetente egyszer (hétfőn 07:30 után): a mért lassú/drága/hibás tételekből legfeljebb `HASZNALAT_FABER_MAX`
    FEJLESZT-ötlet a Fabernek. Árnyékban csak napló. → {het, kuldve, kihagyva}. Sosem dob."""
    ki: dict[str, Any] = {"het": None, "kuldve": [], "kihagyva": []}
    try:
        m = hasznalat_mod()
        if m == "ki" or most_bp.weekday() != 0 or (most_bp.hour, most_bp.minute) < HASZNALAT_ORA:
            return ki
        import pgtar
        kv = kv or pgtar.kv()
        ev, het, _ = most_bp.isocalendar()
        ki["het"] = f"{ev}-W{het:02d}"
        if kv.olvas(HASZNALAT_HET_KULCS) == ki["het"]:
            return ki
        kv.ir(HASZNALAT_HET_KULCS, ki["het"])
        if fh is None:
            import hasznalat
            fh = hasznalat.faber_hasznalat(napok=7)
        if jelez is None:
            import faber_fejleszt
            jelez = faber_fejleszt.jelez
        for o in hasznalat_otletek(fh)[: hasznalat_max()]:
            if m == "arnyek":
                logger.info("siabot (árnyék): a használat FEJLESZT-ötlete: %s", o["hiany"])
                ki["kihagyva"].append({"kulcs": o["kulcs"], "ok": "árnyék"})
                continue
            r = jelez("hasznalat", o["hiany"], o["epit"], bizonyitek=o["bizonyitek"], letrafok=o["letrafok"],
                      merce=o["merce"], alairas=f"hasznalat|{o['kulcs']}")
            (ki["kuldve"] if r.get("ok") else ki["kihagyva"]).append({"kulcs": o["kulcs"], "ok": r.get("kihagyva")})
    except Exception as e:  # noqa: BLE001
        logger.warning("siabot: a heti használat → Faber lépés hibás: %s", e)
    return ki


# ══ 7. CSATORNÁK ↔ FENYEGETÉS-JELÖLÉS ═════════════════════════════════════════════════════════════════════════

def csatorna_jelolo(szoveg: str, *, csatorna: str = "", felado: str = "", metadata: dict | None = None) -> str:
    """A bejövő csatornaszöveg a modell előtt: gyanús tartalomnál a h4 figyelmeztető sora elé (eldobás nincs)."""
    import fenyegetes
    fej = fenyegetes.fejlec(szoveg, f"csatorna:{csatorna or '?'}")
    return f"{fej.strip()}\n\n{szoveg}" if fej.strip() else szoveg


# ══ A BEKÖTÉS ═════════════════════════════════════════════════════════════════════════════════════════════════

def bekot(*, get_db: Callable | None = None, bot_token: Callable[[], str] | None = None) -> dict[str, str]:
    """Minden horog bekötése (a server egyszer hívja; többször is hívható). → `allapot()`."""
    if get_db is not None:
        _DEPS["get_db"] = get_db
    if bot_token is not None:
        _DEPS["bot_token"] = bot_token

    def _munkasor():
        import munkasor
        munkasor.kesz_kapu_bizonyitekkal("bizonyitek", munkasor_bizonyitek_kapu)
        munkasor.jelzes_horog_hozzaad("incidens", munkasor_incidens)
        if (os.environ.get("MUNKASOR_FABER") or "ki").strip().lower() not in KI_ERTEKEK:
            # a Faber sávja a bontó névsorába (alap KI: amíg a gépi Faber nem húz a munkasorból, a neki bontott
            # kártyát senki nem vinné — a Faber-ág `fejleszt_indit`-ja a `/api/faber/sor/munkasor/felvesz` úton húz)
            import munkasor_bekotes
            f = munkasor_bekotes.SZEREPEK["faber"]
            munkasor_bekotes.szerep_regisztral("faber", f["leiras"], futtato="kulso", bontasban=True)

    def _faber():
        import javaslat
        javaslat.elfogado_beallit("faber", faber_elfogad)
        javaslat.elveto_beallit("faber", faber_elvet)

    def _skill():
        import javaslat
        import tervrajz
        tervrajz.skill_forras_beallit(skill_forras)
        javaslat.skill_hasznalat_beallit(skill_hasznalat)

    def _napi_sor():
        import kezdemenyezes
        kezdemenyezes.napi_sor_forras("napi_sor", napi_sor)

    def _csatorna():
        import csatornak
        csatornak.bejovo_jelolo(csatorna_jelolo)

    def _elesites():
        # 12-02 (kepessegek.py): a futó commit (RAILWAY_GIT_COMMIT_SHA) a képességlap élesítés-naplójába — háttérszálon,
        # hogy a Postgres lassúsága az indulást ne tartsa fel; a hívás maga sosem dob
        import threading
        import kepessegek
        threading.Thread(target=kepessegek.elesites_rogzit, daemon=True, name="kepessegek-elesites").start()

    for nev, fv in (("munkasor", _munkasor), ("faber_javaslat", _faber), ("skill_tervrajz", _skill),
                    ("napi_sor", _napi_sor), ("csatorna_jelolo", _csatorna), ("elesites_naplo", _elesites)):
        _hivas(nev, fv)
    return allapot()


async def cron_lepes(most_bp: datetime, *, get_db: Callable | None = None) -> None:
    """A cron percenként: a Faber új kártyái a javaslatok közé; hétfőn egyszer a használat → Faber. Háttérszálon (a DB-
    olvasás nem tarthatja fel a percre pontos cront). Sosem dob."""
    try:
        gdb = get_db or _DEPS.get("get_db")
        if gdb is not None:
            await asyncio.to_thread(faber_kapu_javaslatba, gdb)
        await asyncio.to_thread(heti_hasznalat_faber, most_bp)
    except Exception as e:  # noqa: BLE001
        logger.warning("siabot: a cron-lépés hibás: %s", e)
