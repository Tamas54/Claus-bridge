"""FORRÁSKÓD-KERESŐ (2026-11-30) — a Bridge SAJÁT telepített forrásában keres, csak olvasásra.

AZ ESET (11-30, Telegram): a Kommandant a hétfői „Piac-eltérés — heti fitnesz” jelentésre: „FITNESZ? / mi az a heti
fitnesz?” A Feldwebel (Opus) a memóriában, a vitákban, a tudásbázisban, a receptek közt és a Gmailben keresett — a
kódban nem. A végén azt írta: „Ehhez két dolog kell tőled: 1. Másold be az üzenetet…”. A szó a Bridge saját szava volt
(`piac_elteres.py`): egy hívásból megvan, ha a gép a saját forrásában is keres.

MIT AD
------
`keres(kifejezes)` — a `*.py` és `*.md` fájlokban (kisbetűre és ékezet nélkülre hozva) a kifejezés előfordulásai:
`fájl:sor` és pár sor környezet. A kimenet korlátos (találat, fájlonkénti találat, sorhossz, teljes hossz), a titok
alakú szöveg és az e-mail-cím kitakarva (`hopsz.kitakar`, `EMAIL`). Előbb a modulok, aztán a dokumentáció.

MIT NEM LÁT
-----------
`.env*`, titok-, kulcs- és tanúsítványfájl, `.git`, `.venv`, `.claude`, gyorstár, a feltöltések és adatok, az átvett
idegen kód (`atvett/`), a mentések, és a tesztek (`tests/`: a próbaadatokban valódi címek és nevek is vannak). Csak
olvas: semmit nem ír, nem futtat, hálózatot nem használ.

ADATVÉDELEM: a forrásban a Kommandant adatai (név, kapcsolatok) is előfordulnak, ezért a találatos eredmény után a kör
csak Claude-dal megy (`tartalom`, mint a `sajat_adat`) — SiliconFlow-modell nem kapja meg.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

GYOKER = Path(__file__).resolve().parent

KITERJESZTESEK = (".py", ".md")
#: ezekbe a könyvtárakba nem lép be (bárhol a fában)
KIZART_KONYVTAR = frozenset({".git", ".venv", "venv", "env", ".claude", "__pycache__", "node_modules", ".pytest_cache",
                             "backups", "data", "uploads", "recon", "atvett", ".mypy_cache", ".ruff_cache", "tests"})
#: a könyvtárnév eleje (a backteszt-adatok: orakel_backteszt, orakel_backteszt_cz …)
KIZART_KONYVTAR_ELEJE = ("orakel_backteszt", ".")
#: fájlnév-minták, amelyek titkot hordozhatnak — a kiterjesztéstől függetlenül kimaradnak
KIZART_FAJL = re.compile(r"(^\.env)|secret|credential|password|jelszo|token|private|\.pem$|\.key$|id_rsa", re.I)

#: a kimenet korlátai
TALALAT_MAX = 12
FAJLONKENT_MAX = 3
KORNYEZET = 2
SOR_KAR = 180
KIMENET_KAR = 6000
KIFEJEZES_MIN = 2
KIFEJEZES_MAX = 120
FAJL_MAX_BAJT = 2_000_000


#: az e-mail-cím a kimenetben kitakarva (a forrásban a Kommandant kapcsolatainak címe is áll)
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _takar(s: str) -> str:
    import hopsz
    return EMAIL.sub("***@***", hopsz.kitakar(s))


def ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _kizart_konyvtar(nev: str) -> bool:
    return nev in KIZART_KONYVTAR or nev.startswith(KIZART_KONYVTAR_ELEJE)


def fajlok(gyoker: Path | None = None) -> list[Path]:
    """A kereshető fájlok (relatív sorrendben): előbb a modulok, aztán a dokumentáció, a tesztek a végén."""
    g = Path(gyoker or GYOKER)
    ki: list[Path] = []
    for ut, konyvtarak, nevek in os.walk(g):
        konyvtarak[:] = sorted(k for k in konyvtarak if not _kizart_konyvtar(k))
        for n in sorted(nevek):
            if n.endswith(KITERJESZTESEK) and not KIZART_FAJL.search(n):
                ki.append(Path(ut) / n)

    def rang(p: Path) -> tuple:
        rel = p.relative_to(g).as_posix()
        teszt = p.name.startswith("test_")
        return (2 if teszt else 1 if p.suffix == ".md" else 0, rel.count("/"), rel)
    return sorted(ki, key=rang)


def keres(kifejezes: str, *, gyoker: Path | None = None, max_talalat: int = TALALAT_MAX) -> dict:
    """A kifejezés előfordulásai a Bridge forrásában. → {"kifejezes", "talalatok": [{"hely", "reszlet"}], "osszes",
    "fajlok", "szoveg"} vagy {"error": …}. Sosem dob."""
    k = " ".join(str(kifejezes or "").split())
    if len(k) < KIFEJEZES_MIN:
        return {"error": f"a keresett szó legalább {KIFEJEZES_MIN} karakter legyen"}
    k = k[:KIFEJEZES_MAX]
    tu = ekezet_nelkul(k)
    g = Path(gyoker or GYOKER)
    max_talalat = max(1, min(int(max_talalat or TALALAT_MAX), 30))
    talalatok, osszes, erintett = [], 0, 0
    try:
        lista = fajlok(g)
    except OSError as e:
        return {"error": f"a forrás nem olvasható: {e}"}
    for p in lista:
        try:
            if p.stat().st_size > FAJL_MAX_BAJT:
                continue
            sorok = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        helyek = [i for i, s in enumerate(sorok) if tu in ekezet_nelkul(s)]
        if not helyek:
            continue
        osszes += len(helyek)
        erintett += 1
        rel = p.relative_to(g).as_posix()
        for i in helyek[:FAJLONKENT_MAX]:
            if len(talalatok) >= max_talalat:
                break
            tol, ig = max(0, i - KORNYEZET), min(len(sorok), i + KORNYEZET + 1)
            reszlet = "\n".join(f"{'>' if j == i else ' '} {j + 1}: {sorok[j].rstrip()[:SOR_KAR]}" for j in range(tol, ig))
            talalatok.append({"hely": f"{rel}:{i + 1}", "reszlet": reszlet})
    reszek = [f"# {t['hely']}\n{t['reszlet']}" for t in talalatok]
    szoveg = _takar("\n\n".join(reszek))
    if len(szoveg) > KIMENET_KAR:
        szoveg = szoveg[:KIMENET_KAR].rsplit("\n", 1)[0] + "\n… (a kimenet rövidítve)"
    for t in talalatok:
        t["reszlet"] = _takar(t["reszlet"])
    fej = (f"„{k}”: {osszes} előfordulás {erintett} fájlban (a Bridge forrása, *.py és *.md); itt az első "
           f"{len(talalatok)}." if osszes else f"„{k}”: nincs találat a Bridge forrásában (*.py, *.md).")
    return {"kifejezes": k, "osszes": osszes, "fajlok": erintett, "talalatok": talalatok,
            "szoveg": fej + ("\n\n" + szoveg if szoveg else "")}


ESZKOZ = "forraskod"

FORRASKOD_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": ("A Bridge SAJÁT forráskódjában keres, csak olvasásra (*.py, *.md): egy szó vagy kifejezés → fájl:sor, "
                    "pár sor környezettel. A Bridge saját szavára (amit egy jelentése, jelzése vagy ügynöke használ, pl. "
                    "„heti elszámolás”, „Δlog”, „árnyék-PnL”, „HOPSZ”) ELŐSZÖR ezt hívd — a memória és a tudásbázis "
                    "ezeket nem ismeri. A Bridge magától küldött üzeneteinek naplóját is nézi: mikor, ki küldte. "
                    "Titkot, .env-et nem lát."),
    "parameters": {"type": "object", "properties": {
        "kifejezes": {"type": "string", "description": "a keresett szó vagy kifejezés (kis- és nagybetű, ékezet nem "
                                                       "számít)"},
        "max_talalat": {"type": "integer", "description": f"legfeljebb ennyi részlet (alap {TALALAT_MAX}, max 30)"},
    }, "required": ["kifejezes"]}}}


def tartalom(nev: str, eredmeny) -> bool:
    """A kör a Bridge forrásából vagy a kimenő naplójából kapott szöveget (találatot): onnantól csak Claude-dal megy
    (mint a `sajat_adat`)."""
    if nev != ESZKOZ:
        return False
    try:
        import json
        e = json.loads(eredmeny)
        return int(e.get("osszes") or 0) > 0 or int(e.get("kimeno_talalat") or 0) > 0
    except (ValueError, TypeError, AttributeError):
        return False


async def eszkoz(args: dict, *, naplo=None) -> str:
    """A Feldwebel eszköze: a keresés szálon (fájlolvasás), JSON-szöveg.

    `naplo` (12-01, Faber #16): `kifejezes → {"talalat", "szoveg"}` — a Bridge kimenő (magától küldött) üzeneteinek
    naplója (`forras_cimke.naplo_keres`): mikor és ki küldte. A találat a `kimeno` mezőbe kerül; a hibája a forrás-
    keresést nem állítja meg."""
    import asyncio
    import json
    a = args if isinstance(args, dict) else {}
    r = await asyncio.to_thread(keres, str(a.get("kifejezes") or a.get("query") or ""),
                                max_talalat=a.get("max_talalat") or TALALAT_MAX)
    if "error" in r:
        return json.dumps(r, ensure_ascii=False)
    ki = {"kifejezes": r["kifejezes"], "osszes": r["osszes"], "fajlok": r["fajlok"], "eredmeny": r["szoveg"]}
    if naplo is not None:
        try:
            n = await asyncio.to_thread(naplo, r["kifejezes"])
        except Exception as e:  # noqa: BLE001
            n = {"talalat": 0, "hiba": f"a kimenő napló nem olvasható: {str(e)[:200]}"}
        if (n or {}).get("talalat"):
            ki["kimeno_talalat"] = int(n["talalat"])
            ki["kimeno"] = _takar(str(n.get("szoveg") or ""))
    return json.dumps(ki, ensure_ascii=False)
