# Forrás: hermes-agent website/docs/developer-guide/contributing.md („The Footprint Ladder”) + AGENTS.md @ 90f5ed2 (MIT) — a létra a mi négy fokunkra szűkítve, magyarul; a modul többi része saját (két kapu, források, keret, mérce, skill-beépítés).
"""FABER ÖNFEJLESZTŐ (2026-12-02, web-Claus #3383–3384) — a Faber nem csak önjavító, hanem önfejlesztő ügynök.

A Kommandant (12-02, 12:53): „a fabrica koncepciónk a FABER-koncepciónk javított változatává váljon: tehát ő nem csak
önjavító, hanem önfejlesztő agentté is váljon”. És (12:55): „igen, kapjon, ha megkérdez, és jóváhagyom, mehessen
vele előre - de beépítés előtt kérdezzen meg.”

HÁROM MUNKAMÓD, EGY MOTOR (`MODOK`, `mod()`)
  * JAVÍT — hibából (HOPSZ, önjavítás, a Kommandant javítás-kérése): a mai Faber, VÁLTOZATLANUL.
  * FEJLESZT — hiányból, tanulságból, használatból, ötletből (`FEJLESZT_FORRASOK`), és a Kommandant „csináld meg /
    állítsd be magadnak az X eszközt” kéréséből (`magadnak`). Két kapuval.
  * ÉPÍT — kívánságra önálló termék (a volt Fabrica). MOST CSAK A MÓD JELE: a terve külön jön (#3383: „külön terv
    kell rá, ne most”); addig a FEJLESZT két kapuján megy.

A KÉT KAPU (#3384) — a gépi Faber (`~/faber/faber.py`) futtatja, a kártyák a meglévő úton mennek (Telegram-gomb a
Bridge `faber_relay`-én át, `faber:kapu` a kabinba, tájékoztató másolat web-Claus postájába):
  (a) INDULÁS — rövid kártya: mi a hiány, mit építene, melyik LÉTRAFOKON, becsült költség (pénz + idő), mérce. A gépi
      forrás ötlete csak a gombra indul; jóváhagyás után ÁRNYÉKBAN (saját `faber/<szám>` ág, a futó rendszer
      érintetlen) szabadon dolgozik, lépésenként nem kérdez. A Kommandant saját kérése maga az indulás jóváhagyása
      („nincs második papír”), a terv csak tájékoztatásul megy ki (`FABER_FEJLESZT_KERDEZ_MINDIG=1`: akkor is kártya).
  (b) BEÉPÍTÉS — a [Mehet]-kártya mintájára: mit tanult, mit épített, hogyan próbálta ki, kockázat, diffstat, létrafok.
      Jóváhagyás nélkül nincs beépítés — skillnél és saját felületű eszköznél sem. Gomb nélküli élesítés NINCS.

LÉTRA (`LETRAFOKOK`) — a legolcsóbb fok, ami megoldja (a Hermes „Footprint Ladder”-e, `HERMES_LETRA`):
  skill → eszközkészlet / külső eszköz → új szolgáltatás → a Bridge magja. Előbb skillt ír; kódot csak ha a skill
  nem elég. A beépítés fokonként más utat jár: skill → az eljárás-tárba (`skill_beepit`, napló, egylépéses
  visszavonás); minden más → a mai PR/[Mehet]/merge út.

BEMENET MÁS MODULOKNAK — `jelez()` (a tanulókör, az insights, az incidens, az Ötletvadász ezt hívja; SOHA nem dob):
    faber_fejleszt.jelez(forras="tanulsag", hiany="…", epit="…", letrafok="skill", repo="bridge",
                         koltseg_usd=None, ido_perc=None, merce="…", alairas="", bizonyitek="…")
  → {"ok", "relay", "kihagyva", "alairas"}. Az EGY kapun megy (`hopsz.jelez`: `HOPSZ_AUTO`, ugyanaz az aláírás 7
  napig egyszer, közös napi plafon `HOPSZ_NAPI_MAX`; a Bridge-sorban ugyanez a `faber_sor` gépi szabálya). A szövegbe
  ÖSSZESÍTÉS kerüljön, ne a Kommandant nyers beszélgetése (a `hopsz.kitakar` a titkot még kitakarja).

KERET (`keret_allapot`) — éjszakai keret pénzben és futásidőben (`FABER_EJJELI_KERET_USD`, `FABER_EJJELI_KERET_PERC`;
az „éjszaka” délben fordul, Budapest). A keret elfogyása MEGÁLLÁS, nem hiba: „keret elfogyott”, a következő
keretből folytatja.

MÉRCE (`merce_alap`) — minden önfejlesztés mellé: mi a hiány, és miből látszik majd, hogy megoldotta. A kurátor és
az insights később ebből mér (a kérelem `fejleszt.merce` mezője, a beépítési napló `merce` mezője).

A SIABOT ALAPELVEI A KÁRTYÁN (a Kommandant, 12-02: „ez a mi rendszerünk … ez a SIABOT”; ahol a Hermes-minta ütközik,
a miénk nyer):
  * AJÁNLÁSI SZABÁLY az (a) kártyán: cél mérőszámmal (`cel`), az etalon a „marad, ahogy van” (a bizonyíték szerint),
    TELJES költség (pénz + idő + a Kommandant két gombnyomása), NETTÓ haszon (`haszon`), a döntő kockázat
    (`kockazat`). ADAT NÉLKÜL NINCS JAVASLAT: gépi forrásból bizonyíték (`bizonyitek`: szám, aláírás, nyom) nélkül a
    kérelem nem megy ki („adat hiányzik, nem javaslom”).
  * MUNKA-MÉRCE a (b) kártyán: ellenőrizhető bizonyíték (a tesztparancs és az eredménye, a commit), az átadható termék
    pontos neve (a skill neve / az ág és a commit), a hiány igazolva.
  * A szöveg magyar, kijelentő, rövid; minden gomb visz valahova (a döntés) és vissza (egy mondat a Kommandantnak, mi
    lett) — a gépi Faber kártyái.

ÁTKÖTÉSI PONTOK (a párhuzamos csomagoknak):
  * H1-SKILL (BEKÖTVE, egyesítés 12-02): `skill_beepit` a skill-tárba ír (`Eljarastar` → `skill_kezelo`), a szkenner
    után; a verzió és az egylépéses visszavonás a skill-naplóé (`skill_visszavon` → `Konyvtar.visszavon`).
  * H2-MUNKASOR: a gépi Faber `fejleszt_indit()`-ja ma EGY műhelyfutást indít; a többváltozatos építés a munkasorra
    ott kötődik be (a kérelemből feladatgráf, változatok, ellenőr).
  * H2-KAPU: a gépi Faber `fut()`-jában a (b) kártya ELŐTT dől el, „kész”-e (ma: zöld tesztsor, alkotmány, létrafok);
    ott jön majd a megállási kapu és a bizonyítéknapló.
  * H3-JAVASLAT: az (a) kártya ma a Faber saját kártyája; a javaslat-felület később ugyanezt a kérelmet mutatja
    (egy koppintás = a gomb; az elvetett nem tér vissza — a gépi Faber ezt már most is őrzi).
"""
from __future__ import annotations

import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import faber_alkotmany
import pgtar

logger = logging.getLogger("faber_fejleszt")

MODOK = ("javit", "fejleszt", "epit")
FEJLESZT_FORRASOK = faber_alkotmany.FEJLESZT_FORRASOK
LETRAFOKOK = ("skill", "eszkoz", "szolgaltatas", "mag")
LETRA = {
    "skill": "skill (útmutató az eljárás-tárban — nincs új kód)",
    "eszkoz": "eszközkészlet / külső eszköz (új eszköz egy készletben vagy a kulso_eszkoz mintájára, egy bejárattal)",
    "szolgaltatas": "új szolgáltatás (külön futó folyamat)",
    "mag": "a Bridge magja (server, Feldwebel, LLM-kapu, kabin…)",
}
#: A becslés, ha a kérelem nem mond: (dollár, perc) fokonként — szándékosan szerény; a keret úgyis fog.
BECSLES = {"skill": (0.5, 15), "eszkoz": (2.0, 45), "szolgaltatas": (4.0, 90), "mag": (4.0, 90)}

#: A forrás szó szerint (website/docs/developer-guide/contributing.md, „The Footprint Ladder”; AGENTS.md ugyanígy).
HERMES_LETRA = """Choose the highest (least-footprint) rung that correctly solves the problem:

1. **Extend existing code** — a variation of something that exists. Zero new surface.
2. **CLI command + skill** — config/state/infra expressible as shell commands; the agent runs
   `hermes <subcommand>` guided by a skill. Default for subscriptions, scheduled tasks,
   service setup (`hermes webhook`, `hermes cron`, `hermes tools`).
3. **Service-gated tool (`check_fn`)** — needs structured params/returns AND only appears when
   a prerequisite is configured (Home Assistant tools, memory-provider tools). This rung gates
   reachability/opt-in process-wide; a capability that varies per SESSION (who is watching) is
   a named toolset folded in by the toolset resolver, not a `check_fn` — see `tools/AGENTS.md` § "Surface
   capability is a property of the SESSION".
4. **Plugin** — third-party/niche/user-specific; lives in `~/.hermes/plugins/` or a pip
   package, discovered at runtime.
5. **MCP server (in the catalog)** — genuinely a tool but not core-fundamental. Zero permanent
   core-schema footprint, reusable by any MCP host, reached via the built-in MCP client.
6. **New core tool** — only when fundamental, broadly useful to nearly every user, and
   unreachable via terminal + file or an MCP server (terminal, read_file, web_search,
   browser_exec)."""

#: A mi létránk szövege a műhelynek (a gépi Faber FEJLESZT_UTASITAS-a ugyanezt mondja).
LETRA_UTASITAS = ("A LÉTRA (a legolcsóbb fok, ami MEGOLDJA): 1. skill — útmutató az eljárás-tárba, kód nélkül; "
                  "2. eszközkészlet / külső eszköz; 3. új szolgáltatás; 4. a Bridge magja. Előbb skillt írj; kódot csak "
                  "akkor, ha a skill nem elég — és ezt a jelentésben mondd ki.")

_SZAM_MAX = 1000.0


def _env_szam(nev: str, alap: float) -> float:
    try:
        return max(0.0, float(os.environ.get(nev, "").strip() or alap))
    except ValueError:
        return alap


# ══ MÓD ÉS LÉTRAFOK ══════════════════════════════════════════════════════

def mod(forras: str | None, kert: str | None = None) -> str:
    """A munkamód: a FEJLESZT-forrás mindig FEJLESZT (az (a) kártyával indul, nem a JAVÍT útján); kimondott `kert`
    (fejleszt / epit) érvényes; minden más JAVÍT."""
    if str(forras or "").strip().lower() in FEJLESZT_FORRASOK:
        return "epit" if kert == "epit" else "fejleszt"
    return kert if kert in ("fejleszt", "epit") else "javit"


def letrafok(x: str | None) -> str:
    """A létrafok normalizálva (ismeretlen → skill: a legolcsóbbal kezd)."""
    s = _ekezet_nelkul(str(x or "")).strip()
    for fok, szavak in (("mag", ("mag", "core", "bridge-mag")), ("szolgaltatas", ("szolgaltatas", "service")),
                        ("eszkoz", ("eszkoz", "tool", "keszlet", "kulso", "mcp")), ("skill", ("skill", "utmutato"))):
        if any(s.startswith(w) for w in szavak):
            return fok
    return "skill"


def fok_szama(fok: str) -> int:
    return LETRAFOKOK.index(letrafok(fok))


def koltseg_becsles(fok: str, koltseg_usd=None, ido_perc=None) -> tuple[float, int]:
    """(dollár, perc): a kért érték, ha van és értelmes; különben a fok becslése."""
    alap_usd, alap_perc = BECSLES[letrafok(fok)]
    try:
        usd = float(koltseg_usd) if koltseg_usd is not None else alap_usd
    except (TypeError, ValueError):
        usd = alap_usd
    try:
        perc = int(float(ido_perc)) if ido_perc is not None else alap_perc
    except (TypeError, ValueError):
        perc = alap_perc
    return round(min(max(usd, 0.0), _SZAM_MAX), 2), int(min(max(perc, 1), 24 * 60))


def kockazat_alap(fok: str) -> str:
    """A döntő kockázat fokonként (ajánlási szabály 6.), ha a kérelem nem mond."""
    return {
        "skill": "a skill rossz útmutatást ad egy körben — egy lépésben visszavonható, kód nem változik",
        "eszkoz": "az új eszköz hibázik egy körben — a füstteszt bukásánál a merge visszaáll",
        "szolgaltatas": "új futó folyamat: üzemeltetés és havi költség — a beépítés külön deploy",
        "mag": "a Bridge magja változik, minden kört érint — füstteszt, bukásnál visszaállás",
    }[letrafok(fok)]


def cel_alap(hiany: str, epit: str) -> str:
    """A cél egy mondatban (ajánlási szabály 1.), ha a kérelem nem mond."""
    return f"{_vag(epit, 200)} — hogy ez a hiány megszűnjön: {_vag(hiany, 200)}"


def merce_alap(forras: str, hiany: str, epit: str) -> str:
    """A mérce, ha a kérelem nem mond: mi a hiány, és miből látszik majd, hogy megoldotta."""
    f = str(forras or "").lower()
    jel = {
        "hiany": "ugyanez a hiány (ugyanaz az aláírás) 30 napig nem jelez újra, és az új képességet legalább egy kör "
                 "használja",
        "tanulsag": "a tanulókör ugyanezt a tanulságot 30 napig nem hozza újra, és az érintett osztály sikeraránya nem "
                    "romlik",
        "hasznalat": "az érintett lépés költsége vagy ideje a következő heti használati jelentésben (hasznalat.py) csökken",
        "otlet": "az új képességet 30 napon belül legalább egy kör használja (különben a kurátor archiválja)",
    }.get(f, "a Kommandant legközelebb ugyanezt kéri, és a Bridge az új képességgel megoldja (HOPSZ nem jelez rá); "
             "30 nap használat nélkül a kurátor archiválja")
    return f"Hiány: {_vag(hiany, 300)} — Megoldottnak számít, ha: {jel}."


# ══ „CSINÁLD MEG / ÁLLÍTSD BE MAGADNAK” (a Kommandant videója, 12-02) ══

_REFL = r"(?:sajat\s+)?(?:magadnak|maganak|magatoknak|maguknak)"
_IGE = (r"(?:allitsd|allitsa|allits|allitson|allitod|csinald|csinalja|csinalj|csinaljon|epitsd|epitse|epits|epitsen|"
        r"keszitsd|keszitse|keszits|keszitsen|szerezd|szerezze|szerezz|telepitsd|telepitse|telepits|ird|irja|irj|"
        r"irjon|kosd|kosse|tanitsd|rakd|rakja|hozd\s+letre|hozza\s+letre)")
#: képesség-főnév: ezek nélkül a „csináld meg magadnak” lehet egyszeri feladat vagy emlékeztető, nem önfejlesztés
_KEPESSEG = (r"(?:eszkoz|tool|kepesseg|skill|integraci|bekotes|hozzaferes|funkci|mcp|plugin|szkript|script|"
             r"kapcsolat|csatlakoz|eljaras|utmutato|keszseg|modul|api\b|konnektor|connector)")
_MAGADNAK = re.compile(rf"(?<![a-z])(?P<ne>(?:ne|nem)\s+)?(?P<ige>{_IGE})\b(?:\s+\S+){{0,3}}?\s+{_REFL}\b"
                       rf"|(?<![a-z]){_REFL}\s+(?:\S+\s+){{0,2}}?(?P<ige2>{_IGE})\b")


def _ekezet_nelkul(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def magadnak(szoveg: str) -> dict | None:
    """A „csináld meg magadnak / állítsd be magadnak az X eszközt” kérés felismerése, determinisztikusan.
    Kell: felszólító ige + „magadnak/magának” (≤3 szóra) + ugyanabban a mondatban képesség-főnév (eszköz, tool,
    skill, integráció…). Tagadás („ne állítsd be magadnak”) nem kérés. → {"mod": "fejleszt", "epit", "hiany"} vagy None."""
    t = str(szoveg or "").strip()
    if not t:
        return None
    for mondat in re.split(r"(?<=[.!?\n])\s+", t):
        s = _ekezet_nelkul(mondat)
        m = _MAGADNAK.search(s)
        if not m or m.group("ne") or not re.search(_KEPESSEG, s):
            continue
        epit = _vag(mondat.strip(), 300)
        return {"mod": "fejleszt", "epit": epit,
                "hiany": f"a Kommandant kérte, hogy a rendszer maga építse meg / állítsa be magának: „{epit}”"}
    return None


def relay_mod(adat: dict, d: dict) -> dict:
    """A relay-adat (`faber_relay.szandek_adat`) önfejlesztő jele: a kimondott `mod`/`fejleszt` mező átmegy; a
    kívánság, amelyben a Kommandant SAJÁT szava „…magadnak az X eszközt”, FEJLESZT lesz (a Feldwebel `faber`
    eszközének útja is). Sosem dob."""
    try:
        if adat.get("szandek") != "kivansag":
            return adat
        m = d.get("mod")
        if m in ("fejleszt", "epit"):
            adat["mod"] = m
        elif str(d.get("forras") or "").lower() in FEJLESZT_FORRASOK:
            adat["mod"] = "fejleszt"
        else:
            fm = magadnak(str(d.get("kommandant_szava") or ""))
            if fm:
                adat["mod"] = "fejleszt"
                adat["fejleszt"] = {"epit": fm["epit"], "hiany": fm["hiany"]}
        if isinstance(d.get("fejleszt"), dict):
            adat["fejleszt"] = {k: v for k, v in d["fejleszt"].items()
                                if k in KARTYA_MEZOK and isinstance(v, (str, int, float))}
    except Exception as e:  # noqa: BLE001 — a jel hibája sosem állíthatja meg a relayt
        logger.warning("faber_fejleszt: a relay-mód nem állítható (%s)", type(e).__name__)
    return adat


# ══ A KÁRTYA MEZŐI ÉS A KÍVÁNSÁG ═════════════════════════════════════════

KARTYA_MEZOK = ("hiany", "epit", "letrafok", "koltseg_usd", "ido_perc", "merce", "bizonyitek", "cel", "haszon",
                "kockazat")


def _vag(s, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def kartya_mezok(forras: str, hiany: str, epit: str, *, letrafok_: str = "skill", koltseg_usd=None, ido_perc=None,
                 merce: str = "", bizonyitek: str = "", cel: str = "", haszon: str = "", kockazat: str = "") -> dict:
    """Az (a) kártya mezői normalizálva, vágva, a titok kitakarva (`hopsz.kitakar`). A hiányzó cél, mérce és kockázat
    a fokból/a hiányból áll elő; a nettó haszon NEM található ki — ha nincs, a kártya kimondja, hogy a mérce méri."""
    import hopsz
    fok = letrafok(letrafok_)
    usd, perc = koltseg_becsles(fok, koltseg_usd, ido_perc)
    hiany_t, epit_t = hopsz.kitakar(_vag(hiany, 600)), hopsz.kitakar(_vag(epit, 600))
    return {"hiany": hiany_t, "epit": epit_t, "letrafok": fok, "koltseg_usd": usd, "ido_perc": perc,
            "merce": hopsz.kitakar(_vag(merce, 600)) or merce_alap(forras, hiany_t, epit_t),
            "bizonyitek": hopsz.kitakar(_vag(bizonyitek, 600)),
            "cel": hopsz.kitakar(_vag(cel, 300)) or cel_alap(hiany_t, epit_t),
            "haszon": hopsz.kitakar(_vag(haszon, 300)),
            "kockazat": hopsz.kitakar(_vag(kockazat, 300)) or kockazat_alap(fok)}


def kivansag_szoveg(forras: str, mezok: dict) -> str:
    return (f"FEJLESZT (automatikus, {forras}): Cél: {mezok['cel']} Hiány: {mezok['hiany']} Mit építene: "
            f"{mezok['epit']} Létrafok: {mezok['letrafok']}. Becsült költség: ~${mezok['koltseg_usd']:.2f}, "
            f"~{mezok['ido_perc']} perc. Mérce: {mezok['merce']}"
            + (f" Bizonyíték: {mezok['bizonyitek']}" if mezok.get("bizonyitek") else "")
            + (f" Nettó haszon: {mezok['haszon']}" if mezok.get("haszon") else ""))


# ══ A BEMENET: jelez() ═══════════════════════════════════════════════════

def _kihagyas_oka(lelet, most: float) -> str:
    import hopsz
    if not hopsz.aktiv():
        return "HOPSZ_AUTO=0 — a Faber gépi kérelmei kikapcsolva"
    get_db = hopsz._DEPS.get("get_db")
    if not (get_db and hopsz._DEPS.get("memoria_ir")):
        return "a HOPSZ-kapu nincs bekötve (hopsz.beallit)"
    try:
        d = hopsz._allapot_olvas(get_db)
        ido = d.get("alairasok", {}).get(lelet.alairas)
        if ido is not None and most - float(ido) < hopsz.DUPLA_TILTAS_S:
            return "ugyanez az ötlet 7 napon belül már ment"
        if d.get("nap") == hopsz._bp_nap(most) and int(d.get("db") or 0) >= hopsz.napi_max():
            return f"a közös napi plafon ({hopsz.napi_max()}) betelt"
    except Exception as e:  # noqa: BLE001
        logger.warning("faber_fejleszt: a kapu állapota nem olvasható (%s)", type(e).__name__)
    return "a kapu nem engedte (nincs Telegram-token, vagy a relay nem írt)"


def jelez(forras: str, hiany: str, epit: str, *, bizonyitek: str = "", letrafok: str = "skill", repo: str = "bridge",
          koltseg_usd=None, ido_perc=None, merce: str = "", cel: str = "", haszon: str = "", kockazat: str = "",
          alairas: str = "", most: float | None = None) -> dict:
    """FEJLESZT-kérelem a Fabernek (tanulókör, insights, incidens, Ötletvadász). SOHA nem dob.
    `forras`: hiany | tanulsag | hasznalat | otlet. `hiany`: mi hiányzik (összesítés, nem nyers beszélgetés). `epit`: mit
    építene. `bizonyitek`: az ADAT, amiből a hiány látszik (darabszám, aláírás, nyom-összesítés) — KÖTELEZŐ: adat
    nélkül nincs javaslat (ajánlási szabály 4.). `letrafok`: skill | eszkoz | szolgaltatas | mag (alapból skill — a
    legolcsóbb). `cel` (mérőszámmal), `haszon` (nettó, a teljes költség után), `kockazat` (a döntő): ha nincs, a cél és a
    kockázat a fokból áll elő, a haszonnál a kártya kimondja, hogy a mérce méri. `alairas`: az ismétlés-tiltás kulcsa
    (alapból forrás + repó + a normalizált hiány). → {"ok", "relay", "kihagyva", "alairas"}."""
    most = time.time() if most is None else most
    try:
        f = str(forras or "").strip().lower()
        if f not in FEJLESZT_FORRASOK:
            return {"ok": False, "relay": None, "kihagyva": f"ismeretlen FEJLESZT-forrás: {f or '—'}", "alairas": None}
        if not str(hiany or "").strip() or not str(epit or "").strip():
            return {"ok": False, "relay": None, "kihagyva": "a hiány és az építendő kötelező", "alairas": None}
        if not str(bizonyitek or "").strip():
            return {"ok": False, "relay": None, "alairas": None,
                    "kihagyva": "adat hiányzik, nem javaslom (ajánlási szabály: bizonyíték nélkül nincs javaslat)"}
        mezok = kartya_mezok(f, hiany, epit, letrafok_=letrafok, koltseg_usd=koltseg_usd, ido_perc=ido_perc,
                             merce=merce, bizonyitek=bizonyitek, cel=cel, haszon=haszon, kockazat=kockazat)
        szoveg = kivansag_szoveg(f, mezok)
        alk = faber_alkotmany.kapu(f, szoveg)
        if alk["tiltva"]:
            logger.warning("faber_fejleszt: %s", alk["ok"])
            return {"ok": False, "relay": None, "kihagyva": alk["ok"], "alairas": None}
        import hopsz
        lelet = hopsz.Lelet(tipus="hiany", eszkoz=f"fejleszt · {f}", hibatipus="fejlesztes",
                            hiba=hopsz._vag(mezok["hiany"], hopsz.HIBA_MAX), ok=f"FEJLESZT ({f})",
                            kulcs=str(alairas or "") or f"fejleszt|{f}|{repo}|{hopsz._norm(mezok['hiany'])}")
        mid = hopsz.jelez(lelet, feladat=f"önfejlesztés ({f})", probalt="—", most=most, forras=f, szoveg=szoveg,
                          repo=repo or "bridge", extra={"mod": "fejleszt", "fejleszt": mezok})
        return {"ok": bool(mid), "relay": mid, "kihagyva": None if mid else _kihagyas_oka(lelet, most),
                "alairas": lelet.alairas}
    except Exception as e:  # noqa: BLE001
        logger.warning("faber_fejleszt.jelez: %s: %s", type(e).__name__, str(e)[:200])
        return {"ok": False, "relay": None, "kihagyva": f"hiba: {type(e).__name__}", "alairas": None}


# ══ ÉJSZAKAI KERET ═══════════════════════════════════════════════════════

KERET_MIN_USD = 0.25
KERET_MIN_PERC = 5.0


def keret_usd() -> float:
    return _env_szam("FABER_EJJELI_KERET_USD", 5.0)


def keret_perc() -> float:
    return _env_szam("FABER_EJJELI_KERET_PERC", 120.0)


def _bp():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Budapest")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=1))


def ej_kulcs(most: float | None = None) -> str:
    """Az „éjszaka” kulcsa: a budapesti dátum dél előtt az előző napé (22:00 és 03:00 ugyanaz az éjszaka)."""
    t = datetime.fromtimestamp(time.time() if most is None else most, timezone.utc).astimezone(_bp())
    return (t - timedelta(hours=12)).strftime("%Y-%m-%d")


def keret_allapot(hasznalt_usd: float, hasznalt_perc: float) -> dict:
    """A keret állapota (tiszta függvény; a gépi Faber ugyanezt számolja a saját futásaiból).
    → {"marad_usd", "marad_perc", "elfogyott", "ok"}; `elfogyott` → MEGÁLLÁS, a jelentésben „keret elfogyott”."""
    marad_usd = round(max(0.0, keret_usd() - float(hasznalt_usd or 0)), 2)
    marad_perc = round(max(0.0, keret_perc() - float(hasznalt_perc or 0)), 1)
    elfogyott = marad_usd < KERET_MIN_USD or marad_perc < KERET_MIN_PERC
    ok = (f"keret elfogyott (éjszakai keret ${keret_usd():.2f} / {keret_perc():.0f} perc; maradt ${marad_usd:.2f} / "
          f"{marad_perc:.0f} perc) — megállok, a következő keretből folytatom" if elfogyott else "")
    return {"marad_usd": marad_usd, "marad_perc": marad_perc, "elfogyott": elfogyott, "ok": ok}


# ══ BEÉPÍTÉS: SKILL → AZ ELJÁRÁS-TÁRBA + NAPLÓ ═══════════════════════════

NAPLO_KULCS = "faber_beepites_naplo"
NAPLO_MAX = 300


def kartya_ellenoriz(get_db, kerelem: int, kod: str) -> bool:
    """Volt-e (b) kártya erre a kérelemre ezzel a kóddal, skill fokon (a gépi Faber `faber:kapu` üzenete). A gombot
    a gépi Faber ellenőrzi (egyszer használatos kód); itt az a határ, hogy kártya NÉLKÜL nincs beépítés."""
    if not (get_db and kod):
        return False
    import json
    conn = get_db()
    try:
        sorok = conn.execute("SELECT message FROM messages WHERE sender = 'faber' AND recipient = 'kommandant' AND "
                             "subject = 'faber:kapu' ORDER BY id DESC LIMIT 400").fetchall()
    finally:
        conn.close()
    for r in sorok:
        try:
            d = json.loads(r[0] or "{}")
        except (TypeError, ValueError):
            continue
        if (str(d.get("id")) == str(int(kerelem)) and d.get("kod") == kod and d.get("kapu") == "beepites"
                and d.get("letrafok") == "skill"):
            return True
    return False


def naplo(n: int = 30, *, kv=None) -> list[dict]:
    """A beépítési napló (legfrissebb elöl) — a kabin és a kurátor olvassa (mérce, használat)."""
    return list(reversed((kv or pgtar.kv()).olvas(NAPLO_KULCS) or []))[:n]


def skill_beepit(kerelem: int, nev: str, leiras: str, torzs: str, *, kod: str = "", merce: str = "", tar=None,
                 kv=None, most: float | None = None) -> dict:
    """A jóváhagyott (b) skill a Bridge skill-tárába (`eljaras.Eljarastar` → `skill_kezelo`), a SKILL-NAPLÓBA írva
    (író: „faber”). Ugyanaz a (kérelem, kód) egyszer épül be.

    A tár szabályai érvényesek (tisztítás, név, hossz, a Kommandant szerkesztette eljárás zárja): sértésnél
    `eljaras.EljarasElutasit`. A skill-szkenner (Hermes `skills_guard`, csak az ÚJ lelet állít meg) itt is kötelező —
    a jóváhagyott Faber-skill sem kerülheti meg a mi kapunkat. Egyesítés (12-02, H1-SKILL): a verzió és a visszavonás a
    skill-naplóé (`skill_kezelo`); a Faber saját bejegyzése csak a (kérelem → napló-azonosító) index és a mérce."""
    import eljaras
    import skill_kezelo as SK
    kv = kv or pgtar.kv()
    most = time.time() if most is None else most
    bejegyzesek = kv.olvas(NAPLO_KULCS) or []
    for b in bejegyzesek:
        if b.get("kerelem") == int(kerelem) and b.get("kod") == kod and b.get("allapot") == "beepitve":
            return {"ok": True, "ismetles": True, "nev": b["nev"], "uj": b["uj"], "naplo": b["id"]}
    et = eljaras.Eljarastar(tar)
    elozo = et.reszlet(nev)
    leiras_t, torzs_t = et.elokeszit(nev, leiras, torzs)        # név, zár, tisztítás, hossz — a szkenner előtt
    elotte = {"SKILL.md": eljaras.skill_md(nev, elozo["leiras"], elozo["torzs"])} if elozo else {}
    blokk = et.konyvtar._szkenner(SK.IrasKor(forras="faber", irhat=True), nev, elotte,
                                  {"SKILL.md": eljaras.skill_md(nev, leiras_t, torzs_t)}, {"SKILL.md"})
    if blokk:
        raise eljaras.EljarasElutasit(blokk)
    et.ment(nev, leiras, torzs, irhat=True, forras=f"Faber #{int(kerelem)} (FEJLESZT, skill)", most=most, iro="faber")
    bej = et.konyvtar.utolso_bejegyzes(nev, et.hatokor, tartalmi=False)
    azon = max((int(b.get("id") or 0) for b in bejegyzesek), default=0) + 1
    bejegyzesek.append({"id": azon, "ido": most, "kerelem": int(kerelem), "kod": kod, "letrafok": "skill", "nev": nev,
                        "uj": elozo is None, "allapot": "beepitve", "merce": _vag(merce, 600),
                        "skill_naplo": (bej or {}).get("id")})
    kv.ir(NAPLO_KULCS, bejegyzesek[-NAPLO_MAX:])
    logger.warning("Faber #%s: a(z) „%s” skill beépítve a skill-tárba (Faber-napló #%s, skill-napló %s)", kerelem, nev,
                   azon, (bej or {}).get("id"))
    return {"ok": True, "ismetles": False, "nev": nev, "uj": elozo is None, "naplo": azon}


def skill_visszavon(kerelem: int, *, tar=None, kv=None, most: float | None = None) -> dict:
    """Egy lépéses visszavonás a SKILL-NAPLÓ bejegyzésén át (Hermes `rollback_entry`): az új skill eltűnik, a frissített
    az előző változatára áll vissza; a visszavonás maga is naplózva (és visszavonható). A skill-napló azonosítója nélküli
    régi bejegyzésnél a régi út (`torol` / `visszaallit`)."""
    import eljaras
    import skill_kezelo as SK
    kv = kv or pgtar.kv()
    bejegyzesek = kv.olvas(NAPLO_KULCS) or []
    b = next((x for x in reversed(bejegyzesek) if x.get("kerelem") == int(kerelem) and x.get("allapot") == "beepitve"),
             None)
    if b is None:
        return {"ok": False, "hiba": f"a #{kerelem} kérelemnek nincs beépített skillje"}
    et = eljaras.Eljarastar(tar)
    if b.get("skill_naplo"):
        ok, uzenet = et.konyvtar.visszavon(b["skill_naplo"], k=SK.IrasKor(forras="faber", hatokor=et.hatokor,
                                                                           irhat=True))
        if not ok:
            return {"ok": False, "hiba": f"a visszavonás nem ment: {uzenet}"}
    elif b["uj"]:
        et.torol(b["nev"])
    else:
        et.visszaallit(b["nev"], most=most)
    b["allapot"], b["visszavonva"] = "visszavonva", time.time() if most is None else most
    kv.ir(NAPLO_KULCS, bejegyzesek)
    return {"ok": True, "nev": b["nev"], "torolve": bool(b["uj"])}
