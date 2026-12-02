"""ÜNNEP AZ UTAZÁSBAN (2026-12-02) — a hazai és a célországi ünnep, hosszú hétvége, iskolai szünet; a mért hatás.

A Kommandant (12-02, gondolatkísérlet): ha március 15. hétfőre esik, drágábbak-e a budapesti járatok csütörtöktől
keddig — és az amerikai vevőnek is? Mérve ugyanazon az éjszakán (Ryanair-naptár, 2027. márc., 6 útvonal): a
csütörtök–pénteki indulás Budapestről +4…+30% a többi hét ugyanazon napjaihoz képest, Bécsből ugyanakkor −52…+6%; a
hétfő–keddi hazaút Budapestre +10…+88%. A drágulás a JÁRATÉ (a magyarok ünnepe tölti), nem a magyar vevőé: az
amerikai ugyanarra a járatra ugyanannyit fizet. A Kommandant: „Már most mehet a beépítés és a tapasztalat.”

Ezért:
1. `szabadnap_blokkok` — a hosszú hétvégék (hétvége + munkaszüneti nap, legalább 3 nap) a `holidays` csomagból
   (MIT, offline); az iskolai szünet az OpenHolidays API-ból (36 ország; ha nincs adat, kimondjuk).
2. Az `ut` (utazas.py) a hazai hosszú hétvégébe eső útnál a szomszéd repülőtereket (BUD → VIE, BTS) is megnézi, és
   minden repülőablakra ráírja, milyen ünnep esik bele.
3. TAPASZTALAT: a hatást hetente újramérjük (különbség a különbségben: az ünnepi napok a többi hét ugyanazon
   napjaihoz, és ugyanez a kontroll-repülőtérről, ahol nincs ünnep), a sorok Postgresbe kerülnek
   (`utazas_unnep_meres`), és az `ut` a mért hatást idézi, nem feltételezést.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import statistics
import time
from functools import lru_cache

logger = logging.getLogger("unnep")

#: városkód → ország (az airportsdata csak repülőteret ismer)
VAROS_ORSZAG = {"LON": "GB", "PAR": "FR", "MIL": "IT", "ROM": "IT", "BRU": "BE", "STO": "SE", "OSL": "NO",
                "NYC": "US", "TYO": "JP", "MOW": "RU", "IST": "TR", "BER": "DE", "WAW": "PL", "BUH": "RO"}
#: a hazai repülőtér szomszédai: hazai ünnepen innen is nézzük (12-02-i mérés: Bécsből ugyanakkor nem drágult)
SZOMSZED_REPTEREK = {"BUD": ("VIE", "BTS")}
#: a hatásmérés útvonalai: ahová a Ryanair a hazai ÉS a kontroll-repülőtérről is repül
MERES_UTVONAL = {("BUD", "VIE"): ("STN", "BGY", "BCN", "MLA", "CRL", "DUB")}
MIN_BLOKK_NAP = 3
OPENHOLIDAYS = "https://openholidaysapi.org/SchoolHolidays"
ISKOLAI_TTL_S = 24 * 3600
_ISKOLAI: dict[tuple, tuple[float, list | None]] = {}


def _d(x) -> dt.date:
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x)[:10])


@lru_cache(maxsize=1)
def _reptarak() -> dict:
    import airportsdata
    return airportsdata.load("IATA")


def repter_orszag(iata: str) -> str | None:
    """Repülőtér- vagy városkód → ISO ország (BUD → HU). Ismeretlennél None."""
    k = (iata or "").strip().upper()
    if k in VAROS_ORSZAG:
        return VAROS_ORSZAG[k]
    try:
        return (_reptarak().get(k) or {}).get("country") or None
    except Exception as e:  # noqa: BLE001 — csomag nélkül is menjen tovább (csak nincs ünnep-címke)
        logger.warning("unnep: a repülőtér országa nem olvasható (%s): %s", k, e)
        return None


def unnepnapok(orszag: str, tol, ig) -> dict[dt.date, str]:
    """Munkaszüneti napok (a `holidays` csomagból, az áthelyezett pihenőnapokkal, ahol a csomag ismeri)."""
    tol, ig = _d(tol), _d(ig)
    try:
        import holidays
        h = holidays.country_holidays(orszag, years=range(tol.year, ig.year + 1))
    except Exception as e:  # noqa: BLE001 — ismeretlen ország vagy hiányzó csomag
        logger.info("unnep: %s ünnepnapjai nem elérhetők: %s", orszag, e)
        return {}
    return {d: n for d, n in sorted(h.items()) if tol <= d <= ig}


def szabadnap_blokkok(orszag: str | None, tol, ig) -> list[dict]:
    """A `tol`..`ig`-et érintő összefüggő szabad napok (hétvége + munkaszüneti nap), amelyekben ünnep van, és
    legalább MIN_BLOKK_NAP hosszúak — a hosszú hétvégék és ünnepi szünetek. → [{tol, ig, nap, unnep}]"""
    if not orszag:
        return []
    tol, ig = _d(tol), _d(ig)
    napok = unnepnapok(orszag, tol - dt.timedelta(days=10), ig + dt.timedelta(days=10))

    def szabad(d):
        return d.weekday() >= 5 or d in napok
    ki, d = [], tol - dt.timedelta(days=6)
    while d <= ig + dt.timedelta(days=6):
        if not szabad(d):
            d += dt.timedelta(days=1)
            continue
        kezd = d
        while szabad(d + dt.timedelta(days=1)):
            d += dt.timedelta(days=1)
        nevek = list(dict.fromkeys(napok[x] for x in sorted(napok) if kezd <= x <= d))
        hossz = (d - kezd).days + 1
        if nevek and hossz >= MIN_BLOKK_NAP and d >= tol and kezd <= ig:
            ki.append({"tol": kezd.isoformat(), "ig": d.isoformat(), "nap": hossz, "unnep": ", ".join(nevek)})
        d += dt.timedelta(days=1)
    return ki


async def iskolai_szunetek(orszag: str | None, tol, ig) -> list[dict] | None:
    """Iskolai szünetek az OpenHolidays API-ból (napi gyorstár). None = nincs adat (nem elérhető vagy nincs ilyen
    ország) — ezt a hívó kimondja; [] = van adat, de nincs szünet az időszakban."""
    if not orszag:
        return None
    tol, ig = _d(tol), _d(ig)
    kulcs = (orszag, tol.isoformat(), ig.isoformat())
    van = _ISKOLAI.get(kulcs)
    if van and time.time() - van[0] < ISKOLAI_TTL_S:
        return van[1]
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(OPENHOLIDAYS, params={"countryIsoCode": orszag, "validFrom": tol.isoformat(),
                                                  "validTo": ig.isoformat(), "languageIsoCode": "EN"})
        sorok = r.json() if r.status_code == 200 else None
    except Exception as e:  # noqa: BLE001
        logger.info("unnep: iskolai szünet nem elérhető (%s): %s", orszag, e)
        sorok = None
    if not isinstance(sorok, list) or not sorok:
        ki = None                                   # üres válasz = az adatforrásban nincs (még) erre az időszakra
    else:
        ki = [{"tol": s.get("startDate"), "ig": s.get("endDate"),
               "nev": next((n.get("text") for n in s.get("name") or []), ""),
               "orszagos": bool(s.get("nationwide")),
               "regiok": [x.get("code") for x in s.get("subdivisions") or []][:8]} for s in sorok]
    _ISKOLAI[kulcs] = (time.time(), ki)
    return ki


def erinti(blokkok: list[dict], tol, ig) -> list[str]:
    """Mely blokkok fedik a `tol`..`ig` napokat → a nevük („Nemzeti ünnep 03-13–03-15”)."""
    tol, ig = _d(tol), _d(ig)
    return [f"{b.get('unnep') or b.get('nev')} ({b['tol'][5:]}–{b['ig'][5:]})" for b in blokkok
            if b.get("tol") and b.get("ig") and _d(b["tol"]) <= ig and _d(b["ig"]) >= tol]


# ══ A HATÁS MÉRÉSE (különbség a különbségben) ════════════════════════════════════════════════════════════════════

def _hetek(napok: list[dt.date], kizart: list[tuple[dt.date, dt.date]]) -> list[dt.date]:
    """Ugyanazok a hét-napok ±1 és ±2 héttel, kivéve, ami ünnep-blokkba vagy annak 2 napos környezetébe esik."""
    ki = []
    for n in napok:
        for h in (-14, -7, 7, 14):
            d = n + dt.timedelta(days=h)
            if not any(a - dt.timedelta(days=2) <= d <= b + dt.timedelta(days=2) for a, b in kizart):
                ki.append(d)
    return ki


def _atlag(naptar: dict, napok: list[dt.date]) -> int | None:
    arak = [naptar[d.isoformat()]["ar_fo_huf"] for d in napok if d.isoformat() in naptar]
    return round(statistics.mean(arak)) if arak else None


def _pct(a, b) -> float | None:
    return round((a / b - 1) * 100, 1) if a and b else None


async def meres(blokk: dict, minden_blokk: list[dict], *, honnan: str = "BUD", kontroll: str = "VIE",
                celok: tuple[str, ...] | None = None, ryanair_honap=None) -> list[dict]:
    """Egy hosszú hétvége hatása a Ryanair-naptárban. ODA: a blokk előtti két nap (csütörtök–péntek egy
    szombat–hétfői blokknál); VISSZA: a blokk utolsó napja és az utána következő. Mindkettő a többi hét ugyanazon
    napjaihoz mérve, a hazai ÉS a kontroll-repülőtérről. → soronként (cél, irány): a hatás %-ban mindkét helyről."""
    if ryanair_honap is None:
        import utazas
        ryanair_honap = utazas._ryanair_honap
    celok = celok or MERES_UTVONAL.get((honnan, kontroll), ())
    kezd, veg = _d(blokk["tol"]), _d(blokk["ig"])
    kizart = [(_d(b["tol"]), _d(b["ig"])) for b in minden_blokk]
    irany_napok = {"oda": [kezd - dt.timedelta(days=2), kezd - dt.timedelta(days=1)],
                   "vissza": [veg, veg + dt.timedelta(days=1)]}
    honapok = sorted({d.strftime("%Y-%m") for n in irany_napok.values() for d in n + _hetek(n, kizart)})
    zar = asyncio.Semaphore(4)

    async def naptar(a, b):
        async def egy(h):
            async with zar:
                return await ryanair_honap(a, b, h)
        reszek = await asyncio.gather(*(egy(h) for h in honapok))
        return {k: v for r in reszek for k, v in (r or {}).items()}
    sorok = []
    for cel in celok:
        nt = dict(zip(("h_oda", "k_oda", "h_vissza", "k_vissza"), await asyncio.gather(
            naptar(honnan, cel), naptar(kontroll, cel), naptar(cel, honnan), naptar(cel, kontroll))))
        for irany, napok in irany_napok.items():
            h_nt, k_nt = nt[f"h_{irany}"], nt[f"k_{irany}"]
            normal = _hetek(napok, kizart)
            u, n = _atlag(h_nt, napok), _atlag(h_nt, normal)
            ku, kn = _atlag(k_nt, napok), _atlag(k_nt, normal)
            if not (u and n):
                continue
            sorok.append({"cel": cel, "irany": irany, "unnep_ar": u, "normal_ar": n, "hatas_pct": _pct(u, n),
                          "kontroll_unnep_ar": ku, "kontroll_normal_ar": kn, "kontroll_hatas_pct": _pct(ku, kn)})
    return sorok


# ══ TAPASZTALAT: a mérések Postgresben ═══════════════════════════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS utazas_unnep_meres (
    id                 bigserial PRIMARY KEY,
    mert               timestamptz NOT NULL DEFAULT now(),
    orszag             text NOT NULL,
    unnep              text NOT NULL,
    blokk_tol          date NOT NULL,
    blokk_ig           date NOT NULL,
    elore_nap          integer NOT NULL,
    honnan             text NOT NULL,
    kontroll           text NOT NULL,
    cel                text NOT NULL,
    irany              text NOT NULL,
    unnep_ar           integer,
    normal_ar          integer,
    hatas_pct          real,
    kontroll_unnep_ar  integer,
    kontroll_normal_ar integer,
    kontroll_hatas_pct real
)"""
_OSZLOPOK = ("orszag", "unnep", "blokk_tol", "blokk_ig", "elore_nap", "honnan", "kontroll", "cel", "irany",
             "unnep_ar", "normal_ar", "hatas_pct", "kontroll_unnep_ar", "kontroll_normal_ar", "kontroll_hatas_pct")
#: DSN nélkül (teszt, helyi futás) memóriában — és ezt a `tapasztalat` ki is mondja
_MEM: list[dict] = []


def ment(sorok: list[dict], *, orszag: str, blokk: dict, honnan: str, kontroll: str, ma: dt.date | None = None) -> int:
    """A mérés sorai a táblába (vagy DSN nélkül memóriába). → a mentett sorok száma."""
    import pgtar
    ma = ma or dt.date.today()
    teljes = [{"orszag": orszag, "unnep": blokk.get("unnep", ""), "blokk_tol": blokk["tol"], "blokk_ig": blokk["ig"],
               "elore_nap": (_d(blokk["tol"]) - ma).days, "honnan": honnan, "kontroll": kontroll, **s,
               "mert": dt.datetime.now(dt.timezone.utc).isoformat()} for s in sorok]
    if not teljes:
        return 0
    if not pgtar.van():
        _MEM.extend(teljes)
        return len(teljes)
    with pgtar.kapcsolat() as k:
        pgtar.sema(k, "utazas_unnep_meres", SEMA)
        for s in teljes:
            k.execute(f"INSERT INTO utazas_unnep_meres ({', '.join(_OSZLOPOK)}) "
                      f"VALUES ({', '.join(['%s'] * len(_OSZLOPOK))})", [s.get(o) for o in _OSZLOPOK])
    return len(teljes)


def _sorok(orszag: str, honnan: str) -> tuple[list[dict], str]:
    import pgtar
    if not pgtar.van():
        return [s for s in _MEM if s["orszag"] == orszag and s["honnan"] == honnan], "memória (újraindulásig)"
    with pgtar.kapcsolat() as k:
        pgtar.sema(k, "utazas_unnep_meres", SEMA)
        sorok = k.execute("SELECT * FROM utazas_unnep_meres WHERE orszag = %s AND honnan = %s "
                          "AND mert > now() - interval '400 days'", (orszag, honnan)).fetchall()
    return [dict(r) for r in sorok], "Postgres (utazas_unnep_meres)"


def tapasztalat(orszag: str, honnan: str) -> dict | None:
    """A mért hatás összefoglalója: hány mérés, a hazai és a kontroll-repülőtér medián hatása irányonként, és
    blokkonként a legutóbbi mérés. None, ha még nincs mérés."""
    try:
        sorok, tar = _sorok(orszag, honnan)
    except Exception as e:  # noqa: BLE001
        logger.warning("unnep: a tapasztalat nem olvasható: %s", e)
        return None
    if not sorok:
        return None

    def med(xs):
        xs = [x for x in xs if x is not None]
        return round(statistics.median(xs), 1) if xs else None
    iranyok = {}
    for irany in ("oda", "vissza"):
        r = [s for s in sorok if s["irany"] == irany]
        if r:
            iranyok[irany] = {"hazai_median_pct": med(s["hatas_pct"] for s in r),
                              "kontroll_median_pct": med(s["kontroll_hatas_pct"] for s in r),
                              "kulonbseg_median_pp": med(s["hatas_pct"] - s["kontroll_hatas_pct"] for s in r
                                                         if s["hatas_pct"] is not None
                                                         and s["kontroll_hatas_pct"] is not None),
                              "sorok": len(r)}
    blokkok = {}
    for s in sorted(sorok, key=lambda s: str(s.get("mert"))):
        blokkok[(str(s["blokk_tol"]), s["unnep"])] = s
    return {"honnan": honnan, "kontroll": sorok[0]["kontroll"], "meresek": len({str(s.get("mert"))[:10] for s in sorok}),
            "iranyok": iranyok, "tar": tar,
            "magyarazat": ("ODA = a hosszú hétvége előtti két nap indulása, VISSZA = az utolsó nap és az utána "
                           "következő; mindkettő a többi hét ugyanazon napjaihoz mérve (Ryanair-naptár). A kontroll a "
                           "szomszéd repülőtér, ahol nincs ünnep."),
            "unnepek": sorted({f"{s['unnep']} ({str(s['blokk_tol'])[5:10]})" for s in blokkok.values()})}


async def heti_meres(orszag: str = "HU", honnan: str = "BUD", kontroll: str = "VIE", *, ma: dt.date | None = None,
                     elore_tol: int = 14, elore_ig: int = 150, ryanair_honap=None) -> dict:
    """A hazai hosszú hétvégék (most + 14…150 nap) hatásának mérése és mentése. → {blokkok, sorok, tar}"""
    ma = ma or dt.date.today()
    blokkok = szabadnap_blokkok(orszag, ma + dt.timedelta(days=elore_tol), ma + dt.timedelta(days=elore_ig))
    minden = szabadnap_blokkok(orszag, ma, ma + dt.timedelta(days=elore_ig + 30))
    # KÖZÖS ÜNNEP NEM MÉRHETŐ (12-02, élő mérés): karácsonykor, újévkor, húsvétkor Ausztriában is ünnep van — a bécsi
    # „kontroll” ugyanúgy mozdul, a különbség zaj (BGY vissza +140% / +209%). Csak azt a hazai blokkot mérjük, amelynek
    # ±2 napjában a kontroll-ország nem ünnepel (márc. 15., aug. 20., okt. 23.).
    ko = repter_orszag(kontroll)
    kb = szabadnap_blokkok(ko, ma, ma + dt.timedelta(days=elore_ig + 30)) if ko else []
    kozos = [b for b in blokkok if erinti(kb, _d(b["tol"]) - dt.timedelta(days=2), _d(b["ig"]) + dt.timedelta(days=2))
             or any(_d(b["tol"]) - dt.timedelta(days=2) <= d <= _d(b["ig"]) + dt.timedelta(days=2)
                    for d in unnepnapok(ko, _d(b["tol"]) - dt.timedelta(days=2), _d(b["ig"]) + dt.timedelta(days=2)))]
    blokkok = [b for b in blokkok if b not in kozos]
    ossz = 0
    for b in blokkok:
        try:
            sorok = await meres(b, minden, honnan=honnan, kontroll=kontroll, ryanair_honap=ryanair_honap)
            ossz += await asyncio.to_thread(ment, sorok, orszag=orszag, blokk=b, honnan=honnan, kontroll=kontroll,
                                            ma=ma)
        except Exception as e:  # noqa: BLE001 — egy blokk hibája ne állítsa meg a többit
            logger.warning("unnep: a(z) %s mérése nem sikerült: %s", b.get("unnep"), e)
    logger.info("unnep: heti mérés — %d blokk, %d sor (közös ünnep, kihagyva: %d)", len(blokkok), ossz, len(kozos))
    return {"blokkok": [b["unnep"] + " " + b["tol"] for b in blokkok], "sorok": ossz,
            "kihagyva_kozos_unnep": [b["unnep"] + " " + b["tol"] for b in kozos]}


# ══ AZ ÚT-TERV ÜNNEP-RÉSZE ════════════════════════════════════════════════════════════════════════════════════════

async def ut_kep(honnan: str, hova: str, tol, ig) -> dict:
    """Az `ut` ünnep-része: a hazai és a célországi hosszú hétvégék és iskolai szünetek az időszakban, a mért
    tapasztalat, és hogy kell-e a szomszéd repülőtér."""
    haza = (honnan or "BUD").split(",")[0].strip().upper()
    ho, co = repter_orszag(haza), repter_orszag(hova)
    tol, ig = _d(tol), _d(ig)
    hb, cb = szabadnap_blokkok(ho, tol, ig), (szabadnap_blokkok(co, tol, ig) if co and co != ho else [])
    isk_h, isk_c = await asyncio.gather(iskolai_szunetek(ho, tol, ig),
                                        iskolai_szunetek(co, tol, ig) if co and co != ho else asyncio.sleep(0))
    hianyok = []
    if ho is None:
        hianyok.append(f"a(z) {haza} repülőtér országa ismeretlen — hazai ünnep nincs figyelve")
    if isk_h is None and ho:
        hianyok.append(f"{ho} iskolai szünetei erre az időszakra nincsenek az adatforrásban (OpenHolidays)")
    if co and co != ho and isk_c is None:
        hianyok.append(f"{co} iskolai szünetei erre az időszakra nincsenek az adatforrásban (OpenHolidays)")
    tap = await asyncio.to_thread(tapasztalat, ho, haza) if ho else None
    return {"hazai_orszag": ho, "celorszag": co, "hazai_hosszu_hetvegek": hb, "celorszag_hosszu_hetvegek": cb,
            "iskolai_szunet": {k: v for k, v in ((ho, isk_h), (co, isk_c if co != ho else None)) if k and v},
            "szomszed_repterek": list(SZOMSZED_REPTEREK.get(haza, ())) if hb else [],
            "tapasztalat": tap, "hianyok": hianyok}
