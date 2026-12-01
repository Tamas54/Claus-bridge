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

Szándékosan NEM javít magától élesben: a kód a Faber munkafájában készül, és a Kommandant [Mehet]-je nélkül nem
kerül ki. „Javaslat követett változásként, az ember felel.”
"""
from __future__ import annotations

import asyncio
import json
import logging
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
    kivansag = (
        f"A Bridge önvizsgálata (self_diagnose) szerint a(z) `{komponens}` szerv "
        f"{'TARTÓSAN hibás' if lelet.get('verdict') == 'persistent' else 'RÉSZBEN hibás'}: "
        f"{lelet.get('summary', '')[:400]}"
        + (f" Bukott próbák: {bizonyitek}." if bizonyitek else "")
        + (f" Tartós HÁLÓZATI hiba: az első mérés után {' és '.join(f'{p:g}' for p in percek)} perccel újramérve is "
           "bukott (a szerv nem válaszolt, nem rosszat válaszolt) — a kódon túl a hálózati utat is nézd (a 10-18-i "
           "GCP-kimenő IP-tiltás mintája: él-e a szerv máshonnan, hol akad el a kapcsolat)." if percek else "")
        + " Derítsd ki az okát: ha a PRÓBA mér rosszul (pl. hiányzó hitelesítés, csak konfigurációt néz), a próbát "
          "javítsd (a selfdiag-próbák a server.py-ban vannak); ha a kód vagy a konfiguráció hibás, azt. "
          "Teszttel, a meglévő tesztek zöldek maradjanak."
    )
    return "kod", kivansag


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
                                kihagyva: list[str]) -> list[tuple[str, dict]]:
    """A csak hálózati leletű szerveket a szünetek után újraméri. Ami közben magához tér, az kimarad (`kihagyva`);
    ami hálózatin kívüli hibára vált (a szerv már válaszol, de rosszat), az a friss lelettel megy tovább; ami végig
    hálózati hibás, az `ujramerve_perc`-cel (hány perccel az első mérés után bukott újra). → a szólandó leletek."""
    allas = dict(jeloltek)
    figyelt = [k for k, lelet in jeloltek if halozati_lelet(lelet)]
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


async def kor(diagnozis: dict, *, get_db, memoria_ir: Callable, faber_kerelem: Callable, telegram: Callable,
              most: float | None = None, ujramer: Callable[[str], Awaitable[dict]] | None = None,
              szunetek: tuple[float, ...] = UJRAMERES_S,
              alszik: Callable[[float], Awaitable] = asyncio.sleep) -> dict:
    """Egy önjavító kör egy kész `diagnose_all()` eredményen. → {faber: [...], ember: [...], kihagyva: [...]}.

    `ujramer(komp)` → a szerv friss lelete (`selfdiag.diagnose(komp).as_dict()`). Ha megvan, a csak hálózati leletet a
    `szunetek` után újraméri, mielőtt szólna (4. pont); nélküle az első mérés dönt."""
    most = time.time() if most is None else most
    out = {"faber": [], "ember": [], "kihagyva": []}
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
        if _mar_jelezve(get_db, f"{komp}_{osztalyoz(komp, lelet)[0]}", most):
            out["kihagyva"].append(komp)       # már szóltunk: újramérni sem kell
            continue
        jeloltek.append((komp, lelet))
    if ujramer is not None:
        jeloltek = await _ujramer_halozatiakat(jeloltek, ujramer, szunetek, alszik, out["kihagyva"])
    for komp, lelet in jeloltek:
        tipus, szoveg = osztalyoz(komp, lelet)
        kulcs = f"{komp}_{tipus}"
        if _mar_jelezve(get_db, kulcs, most):   # az újramérés más fajta hibát (más kulcsot) mutathat
            out["kihagyva"].append(komp)
            continue
        if tipus == "ember":
            await telegram(f"🩺 <b>Bridge-önvizsgálat</b>\n\n{szoveg}")
            out["ember"].append(komp)
        else:
            mid = faber_kerelem(szoveg)
            if not mid:
                logger.warning("onjavitas: a Faber-kérelem nem ment ki (%s)", komp)
                continue
            await telegram(f"🩺 <b>Bridge-önvizsgálat</b>\n\nA(z) <code>{komp}</code> hibás; átadtam a Fabernek, "
                           f"kijavítja és jóváhagyást kér.")
            out["faber"].append(komp)
        _megjegyez(get_db, memoria_ir, kulcs, most, lelet.get("summary", ""))
    if out["faber"] or out["ember"]:
        logger.info("onjavitas kör: Faber=%s, ember=%s, kihagyva=%s", out["faber"], out["ember"], out["kihagyva"])
    return out
