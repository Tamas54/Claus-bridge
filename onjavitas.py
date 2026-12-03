"""ÖNJAVÍTÁS (2026-11-22) — az önvizsgálat leleteiből Faber-kérelem; ami emberi kéz, abból egyetlen Telegram-mondat.

A Kommandant (a webes Claus átvizsgálása után): „ezeket a hibákat pl a Bridge-nek magának is meg kéne tudnia
oldania majd”. A SIA/Faber-koncepció: ha hibát talál, megjavítja magában — a Kommandant csak jóváhagy.

A KÖR (a cron-szálból, `PERIODUS_S`-enként)
-------------------------------------------
1. `selfdiag.diagnose_all()` — minden szerv próbája élesben.
2. Minden TARTÓS (`persistent`) vagy RÉSZLEGES (`degraded`) leletnél:
   * EMBERI teendő (lejárt Google-belépés, elfogyott egyenleg) → egy Telegram-mondat: mi a baj, mi az EGY lépés;
   * minden más → Faber-kérelem a `bridge` műhelynek: derítse ki az okát (rossz próba? kód? konfig?), javítsa
     teszttel, és kérjen jóváhagyást. A Faber a [Mehet] után merge-öl, füstteszt, push → a Railway deployol.
3. Ugyanarra a leletre `ISMETLES_TILTAS_S`-en belül nem szól újra (a jelzés ideje a `shared_memory`-ben, így egy
   deploy-újraindulás sem ismétli meg).
4. A CSAK HÁLÓZATI leletet (minden bukott próba `transport:` — a szerv nem válaszolt, nem rosszat válaszolt) a kör
   `UJRAMERES_S` szünetekkel újraméri, és csak akkor szól, ha akkor is hibás (Faber #18, 12-01). Ezért a kör a
   cron-szálból háttérfeladatként indul: a percekig tartó várakozás nem tarthatja fel a percre pontos cront.
5. A magától elmúló hálózati hibát szervenként számolja (24 óra, shared_memory); a küszöbnél (ONJAVITAS_MULO_KUSZOB,
   alap 3) EGY összesített Telegram-jelzés megy időpontokkal és a hiba fajtájával (web-Claus #3326/1, 12-02).
6. Szervenként legfeljebb egy függő újramérés: ha egy kör épp várakozva méri, a következő kör lelete ahhoz
   csatlakozik, nem indít másodikat (#3326/2).
7. A LASSÚ SZERV (minden bukott próba ReadTimeout: a kapcsolat felépült, a szerv nem válaszolt) nem hálózati hiba; ha a
   szervnek saját Faber-műhelye van (`SAJAT_MUHELY`, a mi appjaink), a kérelem oda megy, nem a `bridge`-nek (Faber #22,
   12-03). Kapcsoló: `ONJAVITAS_SAJAT_MUHELY` (alap: be; `ki` → minden a `bridge`-nek, mint eddig).

Szándékosan NEM javít magától élesben: a kód a Faber munkafájában készül, és a Kommandant [Mehet]-je nélkül nem
kerül ki. „Javaslat követett változásként, az ember felel.”
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import time
from typing import Awaitable, Callable

logger = logging.getLogger("onjavitas")

PERIODUS_S = 6 * 3600
ISMETLES_TILTAS_S = 24 * 3600
KULCS_ELOTAG = "onjavitas_jelzes_"

# ⚠️ EGY HÁLÓZATI ABLAK NEM TARTÓS HIBA (Faber #18, 2026-12-01). 21:34 UTC-kor az `echolot` próbája 2/2 kísérlettel
# bukott (TLS-kézfogás-időtúllépés, a TCP felépült) — „TARTÓS”, Faber-kérelem. Tíz perccel később a Bridge
# `echolot_query`-je ugyanazon az úton adatot hozott, a helyi gépről a kézfogás 0,16–0,26 s volt. A próba jól mért:
# abban a ~30 s-ban a Bridge tényleg nem érte el az Echolotot. A hiba az ítéletben volt: két, 2 s-ra lévő kísérlet nem
# bizonyítja, hogy a szerv TARTÓSAN halott (a #3 után — 11-22, egyetlen kísérlet — ez a második ilyen kérelem).
# A tartós hálózati hiba viszont valódi (10-16…19: a GCP-kimenet IP-szinten tiltotta az Echolotot, napokig): ha a hiba
# az újramérésekkor is megvan, a kérelem kimegy, és megmondja, mennyi ideig tartott.
UJRAMERES_S: tuple[float, ...] = (180.0, 600.0)   # az újramérések előtti szünetek (3 és további 10 perc)

# A MÚLÓ HÁLÓZATI HIBA IS ADAT (web-Claus #3326/1, 12-01). Ami az újraméréskor magához tér, abból nincs kérelem — de ha
# egy szervnél 24 órán belül többször megtörténik, az mintázat (pl. a TLS-kézfogás akadozása a szerver oldalán), és
# egyenként senki nem látná: „a csend és a jó egészség nem ugyanaz”. Ezért szervenként számoljuk (shared_memory, így
# újraindulás után is), és a küszöbnél EGY összesített jelzés megy, időpontokkal és a hiba fajtájával.
MULO_ABLAK_S = 24 * 3600
MULO_KULCS_ELOTAG = "onjavitas_mulo_"
MULO_KUSZOB_ALAP = 3

#: szervenként legfeljebb EGY függő újramérés (web-Claus #3326/2): ha egy kör épp várakozva méri a szervet, a következő
#: kör ugyanarra a szervre talált lelete ahhoz csatlakozik (az a kör dönt és szól), nem indít második várakozást.
_FUGGO: set[str] = set()


def mulo_kuszob() -> int:
    """Hány múló hálózati hiba 24 órán belül, amire összesített jelzés megy (ONJAVITAS_MULO_KUSZOB, alap 3)."""
    try:
        return max(1, int(os.environ.get("ONJAVITAS_MULO_KUSZOB", MULO_KUSZOB_ALAP)))
    except ValueError:
        return MULO_KUSZOB_ALAP

#: (komponens, jel a leletben, az EGY emberi lépés) — ezeket kód nem javítja meg.
EMBERI = (
    ("google", "invalid_grant",
     "A Gmail és a Naptár belépése lejárt (invalid_grant), ezért a reggeli brief kimarad. Egy lépés: szólj "
     "Clausnak a gépen („csináld meg a Google-belépést”), ő elindítja, neked csak az engedélyezésre kell kattintanod. "
     "Hogy ne járjon le hetente: Google Cloud → OAuth consent screen → Publish app (Production)."),
    ("siliconflow", "insufficient",
     "A SiliconFlow-egyenleg elfogyott (402). A Bridge az Anthropic-kapun megy tovább; a SiliconFlow-modellekhez "
     "(Agora, rizsrakéták) tölts fel, ha kell."),
    ("siliconflow", "402",
     "A SiliconFlow-egyenleg elfogyott (402). A Bridge az Anthropic-kapun megy tovább; a SiliconFlow-modellekhez "
     "(Agora, rizsrakéták) tölts fel, ha kell."),
)


# ⚠️ A LASSÚ SZERV NEM HÁLÓZATI HIBA, ÉS NEM A BRIDGE-É (Faber #22, 2026-12-03). Az `echolot` próbája (GET /health,
# 15 s) ReadTimeout-tal bukott, 3 és 13 perccel később is; a kérelem „Tartós HÁLÓZATI hiba … a 10-18-i GCP-kimenő
# IP-tiltás mintája” szöveggel a `bridge` műhelyhez ment. A mérés mást mutatott: a helyi gépről is felépült a TCP
# (0,04–0,5 s) és a TLS (0,1–1,3 s), a `/health` 13,9–20 s után 503-at adott vagy 40 s alatt sem felelt, az `/api/news`
# 30 s alatt sem, és a Bridge `echolot_query`-je is bukott. A szerv maga volt lassú, a Bridge-ben nem volt mit
# javítani. Ezért a csak ReadTimeout-os lelet LASSÚ SZERV (nem a hálózati utat kell nézni), és ha a szervnek saját
# Faber-műhelye van (a Faber `repok.json`-ja), a kérelem oda megy — ugyanazzal a kapuval ([Mehet] a Kommandanttól).
#: komponens → (a Faber-műhely neve, a Bridge próbájának leírása a kívánságba; URL és kulcs nélkül)
SAJAT_MUHELY: dict[str, tuple[str, str]] = {
    "echolot": ("echolot", "GET {ECHOLOT_URL}/health, 15 s-os várakozással, 2 kísérlettel (server.py, "
                           "`_probe_http_get`)"),
}


def sajat_muhely_be() -> bool:
    """A lassú szerv a saját műhelyének megy-e (ONJAVITAS_SAJAT_MUHELY, alap: be; `ki`/`0`/`false`/`off` → `bridge`)."""
    return os.environ.get("ONJAVITAS_SAJAT_MUHELY", "be").strip().lower() not in ("ki", "0", "false", "off", "no")


#: 11-30 (Opus-prompt 10): ezek a szervek MAGUK riasztanak a Kommandant csatornáján (a Kassza a 402-t azonnal, a
#: kifogyást 7 és 3 napnál) — az önjavítás nem ismétli meg, és Faber-kérelmet sem ír rájuk (a pénz nem kódhiba).
SAJAT_RIASZTAS = frozenset({"kassza"})


def _szoveg(lelet: dict) -> str:
    return json.dumps(lelet, ensure_ascii=False).lower()


def osztalyoz(komponens: str, lelet: dict) -> tuple[str, str]:
    """('ember', teendő) vagy ('kod', a Faber kívánsága)."""
    sz = _szoveg(lelet)
    for k, jel, teendo in EMBERI:
        if k == komponens and jel in sz:
            return "ember", teendo
    bukott = [e for e in lelet.get("evidence") or [] if e.get("ok") is False]
    bizonyitek = "; ".join(f"{e.get('probe')}: {str(e.get('detail'))[:160]}" for e in bukott[:5])
    percek = lelet.get("ujramerve_perc") or []
    ujramerve = f"az első mérés után {' és '.join(f'{p:g}' for p in percek)} perccel újramérve is" if percek else ""
    if lassu_szerv_lelet(lelet):
        hatter = (" Tartósan LASSÚ szerv, nem hálózati hiba: a kapcsolat felépült, a kérés elment, de a szerv nem "
                  f"válaszolt időben (ReadTimeout){', ' + ujramerve if ujramerve else ''}. Nem a hálózati utat kell "
                  "nézni, hanem a szerv saját oldalát (terhelés, beragadt worker, kimerült szálkészlet, DB-zár).")
    elif percek:
        hatter = (f" Tartós HÁLÓZATI hiba: {ujramerve} bukott (a szerv nem válaszolt, nem rosszat válaszolt) — a kódon "
                  "túl a hálózati utat is nézd (a 10-18-i GCP-kimenő IP-tiltás mintája: él-e a szerv máshonnan, hol "
                  "akad el a kapcsolat).")
    else:
        hatter = ""
    hova = muhely(komponens, lelet)
    if hova != "bridge":
        zaras = (f" A Bridge próbája: {SAJAT_MUHELY[komponens][1]}. Derítsd ki a szerv oldalán, miért nem válaszol "
                 "időben, és javítsd teszttel, a meglévő tesztek zöldek maradjanak. Ha az ok mégis a Bridge oldalán "
                 "van (a próba rossz útvonalat vagy túl rövid várakozást mér), azt írd a jelentésbe: a próba a Bridge "
                 "server.py-jában van, a `bridge` műhelyé.")
    else:
        zaras = (" Derítsd ki az okát: ha a PRÓBA mér rosszul (pl. hiányzó hitelesítés, csak konfigurációt néz), a "
                 "próbát javítsd (a selfdiag-próbák a server.py-ban vannak); ha a kód vagy a konfiguráció hibás, azt. "
                 "Teszttel, a meglévő tesztek zöldek maradjanak.")
    kivansag = (
        f"A Bridge önvizsgálata (self_diagnose) szerint a(z) `{komponens}` szerv "
        f"{'TARTÓSAN hibás' if lelet.get('verdict') == 'persistent' else 'RÉSZBEN hibás'}: "
        f"{lelet.get('summary', '')[:400]}"
        + (f" Bukott próbák: {bizonyitek}." if bizonyitek else "")
        + hatter + zaras
    )
    return "kod", kivansag


def lassu_szerv_lelet(lelet: dict) -> bool:
    """Csak hálózati lelet (`halozati_lelet`), ahol MINDEN bukott próba ReadTimeout: a kapcsolat felépült, a kérés
    elment, a szerv nem válaszolt időben. Ez a szerv saját baja (terhelés, beragadt worker), nem a hálózati úté."""
    if not halozati_lelet(lelet):
        return False
    bukott = [e for e in lelet.get("evidence") or [] if e.get("ok") is False]
    return all("readtimeout" in str(e.get("detail", "")).lower() for e in bukott)


def muhely(komponens: str, lelet: dict) -> str:
    """Melyik Faber-műhelyé a kódhiba-kérelem: a lassú szerv a saját műhelyéé, ha van (`SAJAT_MUHELY`, és a kapcsoló
    be); minden más — a próba, a kliens, a konfiguráció, a hálózati út — a `bridge`-é."""
    if komponens in SAJAT_MUHELY and sajat_muhely_be() and lassu_szerv_lelet(lelet):
        return SAJAT_MUHELY[komponens][0]
    return "bridge"


def _jelzes_kulcs(komponens: str, lelet: dict) -> str:
    """Az ismétlés-tiltás kulcsa: `<szerv>_<típus>`, más műhelynél `_<műhely>` utótaggal — így a `bridge` műhelynek
    már jelzett szerv lassú-szerv lelete (más gazda) egyszer a saját műhelyéhez is eljut."""
    tipus = osztalyoz(komponens, lelet)[0]
    hova = muhely(komponens, lelet) if tipus == "kod" else "bridge"
    return f"{komponens}_{tipus}" + ("" if hova == "bridge" else f"_{hova}")


_ATMENETI_JELEK = ("timeout", "timed out", "readtimeout", "connecttimeout", "rate_limit", "429", "temporarily")


def atmeneti_kulso(lelet: dict) -> bool:
    """RÉSZLEGES ítélet, ahol MINDEN bukott próba átmeneti szállítási/torlódási hiba → nem kódhiba."""
    if lelet.get("verdict") != "degraded":
        return False
    bukott = [e for e in lelet.get("evidence") or [] if e.get("ok") is False]
    return bool(bukott) and all(any(j in str(e.get("detail", "")).lower() for j in _ATMENETI_JELEK) for e in bukott)


def halozati_lelet(lelet: dict) -> bool:
    """TARTÓS/RÉSZLEGES ítélet, ahol MINDEN bukott próba hálózati hiba: a szerv nem válaszolt (a próbák `transport:`
    előtaggal írják: időtúllépés, TLS-kézfogás, kapcsolódás). Egy HTTP-státusz (403, 500) NEM ilyen: az már a szerv
    válasza, azt újramérni fölösleges."""
    if lelet.get("verdict") not in ("persistent", "degraded"):
        return False
    bukott = [e for e in lelet.get("evidence") or [] if e.get("ok") is False]
    return bool(bukott) and all(str(e.get("detail", "")).lstrip().lower().startswith("transport:") for e in bukott)


def _hibas(lelet: dict) -> bool:
    """Szól-e a lelet: TARTÓS vagy RÉSZLEGES, és nem egy szolgáltató pillanatnyi időtúllépése (`atmeneti_kulso`)."""
    return lelet.get("verdict") in ("persistent", "degraded") and not atmeneti_kulso(lelet)


async def _ujramer_halozatiakat(jeloltek: list[tuple[str, dict]], ujramer: Callable[[str], Awaitable[dict]],
                                szunetek: tuple[float, ...], alszik: Callable[[float], Awaitable],
                                kihagyva: list[str], helyreallt: list[tuple[str, dict]] | None = None,
                                csatlakozott: list[str] | None = None) -> list[tuple[str, dict]]:
    """A csak hálózati leletű szerveket a szünetek után újraméri. Ami közben magához tér, az kimarad (`kihagyva`, és
    az eredeti lelettel a `helyreallt`-ba — a múló hibák számlálójához); ami hálózatin kívüli hibára vált (a szerv már
    válaszol, de rosszat), az a friss lelettel megy tovább; ami végig hálózati hibás, az `ujramerve_perc`-cel (hány
    perccel az első mérés után bukott újra). Amit egy MÁSIK kör már épp újramér, az ahhoz csatlakozik
    (`csatlakozott`): itt nem mérjük, és nem szólunk róla. → a szólandó leletek."""
    allas = dict(jeloltek)
    eredeti = dict(jeloltek)
    figyelt = []
    for k, lelet in jeloltek:
        if not halozati_lelet(lelet):
            continue
        if k in _FUGGO:
            allas.pop(k)
            if csatlakozott is not None:
                csatlakozott.append(k)
            logger.info("onjavitas: `%s` újramérése már fut egy korábbi körben — ahhoz csatlakozik", k)
            continue
        figyelt.append(k)
    sajat = set(figyelt)
    _FUGGO.update(sajat)
    try:
        return await _ujramer_ciklus(jeloltek, allas, eredeti, figyelt, ujramer, szunetek, alszik, kihagyva,
                                     helyreallt)
    finally:
        _FUGGO.difference_update(sajat)


async def _ujramer_ciklus(jeloltek, allas, eredeti, figyelt, ujramer, szunetek, alszik, kihagyva,
                          helyreallt) -> list[tuple[str, dict]]:
    eltelt = 0.0
    for szunet in szunetek:
        if not figyelt:
            break
        await alszik(szunet)
        eltelt += szunet
        for komp in list(figyelt):
            try:
                uj = await ujramer(komp)
            except Exception as e:  # noqa: BLE001 — a mérés saját hibája nem bizonyíték: a régi lelet marad
                logger.warning("onjavitas: `%s` újramérése nem futott: %s", komp, e)
                continue
            if not _hibas(uj):
                logger.info("onjavitas: `%s` hálózati hibája %.0f perc múlva elmúlt (%s) — nem Faber-kérelem",
                            komp, eltelt / 60, str(uj.get("summary", ""))[:160])
                figyelt.remove(komp)
                allas.pop(komp)
                kihagyva.append(komp)
                if helyreallt is not None:
                    helyreallt.append((komp, eredeti[komp]))
            elif not halozati_lelet(uj):
                figyelt.remove(komp)
                allas[komp] = uj
            else:
                allas[komp] = dict(uj, ujramerve_perc=[*(allas[komp].get("ujramerve_perc") or []),
                                                       round(eltelt / 60, 1)])
    return [(k, allas[k]) for k, _ in jeloltek if k in allas]


def _mar_jelezve(get_db, kulcs: str, most: float) -> bool:
    try:
        conn = get_db()
        try:
            r = conn.execute("SELECT value FROM shared_memory WHERE key = ?", (KULCS_ELOTAG + kulcs,)).fetchone()
        finally:
            conn.close()
        if not r:
            return False
        return most - float(json.loads(r[0]).get("ido", 0)) < ISMETLES_TILTAS_S
    except Exception as e:  # noqa: BLE001 — ha nem tudjuk, inkább szóljunk egyszer többször, mint soha
        logger.warning("onjavitas: a korábbi jelzés nem olvasható (%s): %s", kulcs, e)
        return False


def _megjegyez(get_db, memoria_ir, kulcs: str, most: float, osszegzes: str) -> None:
    """A jelzés ideje a shared_memory-be — a közös írási úton (`server.memoria_ir`), nem saját SQL-lel."""
    try:
        conn = get_db()
        try:
            memoria_ir(conn, KULCS_ELOTAG + kulcs,
                       json.dumps({"ido": most, "osszegzes": osszegzes[:300]}, ensure_ascii=False),
                       category="onjavitas", tags="onjavitas", updated_by="onjavitas")
            conn.commit()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("onjavitas: a jelzés nem menthető (%s): %s", kulcs, e)


def _fajta(lelet: dict) -> str:
    """A bukott próbák hibája röviden (a múló hibák összesítőjébe)."""
    bukott = [str(e.get("detail", "")).strip()[:200] for e in lelet.get("evidence") or [] if e.get("ok") is False]
    return ("; ".join(dict.fromkeys(b for b in bukott if b)) or str(lelet.get("summary", "")))[:300]


def _mulo_feljegyez(get_db, memoria_ir, komp: str, most: float, fajta: str) -> list[dict]:
    """Egy múló hálózati hiba a szerv 24 órás listájába (shared_memory, a közös írási úton). → a 24 órán belüli esetek
    (a mostanival). Ha a tár nem írható, csak a mostani esetet adja (inkább egy jelzés kevesebb, mint egy hamis)."""
    kulcs = MULO_KULCS_ELOTAG + komp
    esetek: list[dict] = []
    try:
        conn = get_db()
        try:
            r = conn.execute("SELECT value FROM shared_memory WHERE key = ?", (kulcs,)).fetchone()
            if r:
                esetek = [e for e in (json.loads(r[0]).get("esetek") or [])
                          if most - float(e.get("ido", 0)) < MULO_ABLAK_S]
            esetek.append({"ido": most, "fajta": fajta})
            memoria_ir(conn, kulcs, json.dumps({"esetek": esetek}, ensure_ascii=False),
                       category="onjavitas", tags="onjavitas", updated_by="onjavitas")
            conn.commit()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("onjavitas: a múló hiba nem jegyezhető fel (%s): %s", komp, e)
        return [{"ido": most, "fajta": fajta}]
    return esetek


def mulo_uzenet(komp: str, esetek: list[dict]) -> str:
    sorok = "\n".join(f"• {time.strftime('%m-%d %H:%M', time.gmtime(float(e['ido'])))} UTC — "
                       f"{html.escape(str(e.get('fajta', ''))[:220])}" for e in esetek)
    return (f"🩺 <b>Bridge-önvizsgálat</b>\n\nA(z) <code>{html.escape(komp)}</code> 24 órán belül {len(esetek)}-szor "
            f"nem volt elérhető rövid időre (minden alkalommal magától helyreállt, ezért egyenként nem szóltam):\n"
            f"{sorok}\n\nEgyenként nem hiba, együtt mintázat: érdemes a szerver oldali naplót megnézni ezekre az "
            f"időpontokra (TLS, proxy, újratöltés), és ha gyakori, a hálózati utat előre venni.")


def _incidens_riaszt(komp: str, tipus: str, lelet: dict) -> bool:
    """12-02 (incidens.py): szóljon-e a Telegramon — a nyugtázott incidens nem. Sosem dob (hibánál: igen)."""
    try:
        import incidens
        return incidens.riasszon(f"onjavitas/{komp}", f"{tipus}: {lelet.get('summary') or ''}", forras="onjavitas")
    except Exception:  # noqa: BLE001
        return True


async def kor(diagnozis: dict, *, get_db, memoria_ir: Callable, faber_kerelem: Callable, telegram: Callable,
              most: float | None = None, ujramer: Callable[[str], Awaitable[dict]] | None = None,
              szunetek: tuple[float, ...] = UJRAMERES_S,
              alszik: Callable[[float], Awaitable] = asyncio.sleep) -> dict:
    """Egy önjavító kör egy kész `diagnose_all()` eredményen. → {faber: [...], ember: [...], kihagyva: [...]}.

    `ujramer(komp)` → a szerv friss lelete (`selfdiag.diagnose(komp).as_dict()`). Ha megvan, a csak hálózati leletet a
    `szunetek` után újraméri, mielőtt szólna (4. pont); nélküle az első mérés dönt."""
    most = time.time() if most is None else most
    out = {"faber": [], "ember": [], "kihagyva": [], "mulo": [], "csatlakozott": []}
    jeloltek: list[tuple[str, dict]] = []
    for komp, lelet in sorted((diagnozis.get("components") or {}).items()):
        if lelet.get("verdict") not in ("persistent", "degraded"):
            continue
        if komp in SAJAT_RIASZTAS:
            out["kihagyva"].append(komp)
            continue
        if atmeneti_kulso(lelet):
            # Egy külső szolgáltató pillanatnyi időtúllépése vagy torlódása (pl. egyetlen SiliconFlow-modell ReadTimeout-ja
            # RÉSZLEGES ítélettel) nem kódhiba — Faber-kérelmet nem ér (11-22: ebből lett egy fölösleges #4).
            out["kihagyva"].append(komp)
            continue
        if _mar_jelezve(get_db, _jelzes_kulcs(komp, lelet), most):
            out["kihagyva"].append(komp)       # már szóltunk: újramérni sem kell
            continue
        jeloltek.append((komp, lelet))
    if ujramer is not None:
        helyreallt: list[tuple[str, dict]] = []
        jeloltek = await _ujramer_halozatiakat(jeloltek, ujramer, szunetek, alszik, out["kihagyva"], helyreallt,
                                               out["csatlakozott"])
        for komp, lelet in helyreallt:
            esetek = _mulo_feljegyez(get_db, memoria_ir, komp, most, _fajta(lelet))
            if len(esetek) >= mulo_kuszob() and not _mar_jelezve(get_db, f"{komp}_mulo", most):
                await telegram(mulo_uzenet(komp, esetek))
                _megjegyez(get_db, memoria_ir, f"{komp}_mulo", most, f"{len(esetek)} múló hálózati hiba 24 órán belül")
                out["mulo"].append(komp)
    for komp, lelet in jeloltek:
        tipus, szoveg = osztalyoz(komp, lelet)
        kulcs = _jelzes_kulcs(komp, lelet)
        if _mar_jelezve(get_db, kulcs, most):   # az újramérés más fajta hibát (más kulcsot) mutathat
            out["kihagyva"].append(komp)
            continue
        # INCIDENS (12-02, incidens.py): a lelet incidensbe csoportosítva; a nyugtázott nem csörög újra. A Faber-kérelem
        # útja változatlan (az incidens nem duplikálja).
        riaszt = _incidens_riaszt(komp, tipus, lelet)
        if tipus == "ember":
            if riaszt:
                await telegram(f"🩺 <b>Bridge-önvizsgálat</b>\n\n{szoveg}")
            out["ember"].append(komp)
        else:
            hova = muhely(komp, lelet)
            # a `bridge` a régi, egyparaméteres hívás (a szerver `_faber_kerelem_onjavitasbol` alapja is `bridge`)
            mid = faber_kerelem(szoveg) if hova == "bridge" else faber_kerelem(szoveg, repo=hova)
            if not mid:
                logger.warning("onjavitas: a Faber-kérelem nem ment ki (%s)", komp)
                continue
            if riaszt:
                await telegram(f"🩺 <b>Bridge-önvizsgálat</b>\n\nA(z) <code>{komp}</code> hibás; átadtam a Fabernek, "
                               f"kijavítja és jóváhagyást kér." if hova == "bridge" else
                               f"🩺 <b>Bridge-önvizsgálat</b>\n\nA(z) <code>{komp}</code> lassú: a kapcsolat felépül, "
                               f"de a szerv nem válaszol időben. Ez a szerv baja, nem a Bridge-é; átadtam a Fabernek "
                               f"(<code>{hova}</code> műhely), kijavítja és jóváhagyást kér.")
            out["faber"].append(komp)
        _megjegyez(get_db, memoria_ir, kulcs, most, lelet.get("summary", ""))
    if out["faber"] or out["ember"]:
        logger.info("onjavitas kör: Faber=%s, ember=%s, kihagyva=%s", out["faber"], out["ember"], out["kihagyva"])
    return out
