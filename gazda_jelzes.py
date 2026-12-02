"""GAZDA-JELZÉS (2026-12-02) — a bizalmi kapu SZŰK kivétele: tartalom nélküli jelzés a Kommandant SAJÁT telefonjára.

MIÉRT
-----
A Kommandant, 11-29: „A bizalmi kaput még nem élesítjük.” — és 12-02: „A csatornák közül valamit ki kéne próbálni.”
A bizalmi kapu (`bizalom.py`) célja, hogy kifelé, MÁSNAK semmi ne menjen a Kommandant jóváhagyása nélkül. A Kommandant
saját telefonjára menő, TARTALOM NÉLKÜLI jelzés („Kész a válasz a kabinban · Claus”, link a kabinra) nem ilyen
cselekvés: ugyanaz, mint ma a Telegram-értesítés neki. A kapu saját osztályai között ez a `tervezet` helye: „belső
munkatermék: a Kommandant elé kerül (kabin, saját Telegram, saját Studio), kifelé nem hat” (`bizalom.ESZKOZ_OSZTALY`).
Ezért EZ AZ EGY fajta küldés `BIZALOM_MOD=el` nélkül is mehet. Minden más küldés (más címzett, más csatorna, a modell
szövege, a közös értesítő `ERTESITES_CSATORNA`-n át) változatlanul a kapura vár: `csatorna_bekotes.kuldhet`.

A SZABÁLY (kódban: `szabad()` — MIND a három kell, különben a kapu dönt, és ma az zárva van)
--------------------------------------------------------------------------------------------
1. A CSATORNA a Kommandant saját jelzőcsatornája: ma CSAK az `ntfy` (`JELZO_CSATORNAK`), és a csatorna saját
   kapcsolója be van kapcsolva: `CSATORNA_NTFY_KULDES=1`.
2. A CÍMZETT a gazda: a `NTFY_TOPIC` téma (amire a Kommandant feliratkozott). Ha `NTFY_PUBLISH_TOPIC` meg van adva,
   annak is ugyanennek kell lennie (az illesztő oda ír), és az élő illesztő kiadási témája is ez.
3. A SZÖVEG a gépi jelzés-sablonból jön (`SABLONOK`), NEM a modell szövegéből. A hívó csak `Jelzes`-t adhat: a sablon
   kulcsát és egy fehérlistás nézet-azonosítót (kis betű és szám, legfeljebb 24 jel). A szöveget, a címet és a linket a
   kód rakja össze (a link alapja a `BRIDGE_PUBLIC_URL`, nem a kérés). Szabad szöveg nem fér bele.
A 3. pont oka: az ntfy.sh NYILVÁNOS szerver. A téma titkos (32 véletlen jel: `uj_tema()`), de a tartalom a szerveren
átmegy, és aki a témát ismeri, olvashatja. Ezért SZEMÉLYES TARTALOM NEM MEHET KI: se a válasz, se a kérdés, se név.

BEJÖVŐ IRÁNY NINCS
------------------
Az ntfy-témán bárki írhat, aki ismeri. Az onnan jövő üzenet ezért NEM lehet a Kommandant parancsa: a bejövő figyelő
nem indul (`csatorna_hermes` ntfy-alosztálya), és ha mégis jönne valami, a `csatornak.Kozpont` eldobja
(`csatornak.CSAK_KIMENO`).

A MÁSODIK KIVÉTEL: A GAZDA-VÁLASZ (12-02, a Signal a gépről — `csatorna_signal_gep.py`)
------------------------------------------------------------------------------------------
A Kommandant, 12-02: „nekem van signalom. de hogyan tudom a saját signalomat erre kötni?” — és a választott útra
(signal-cli összekapcsolt eszközként a laptopon, csak a „Megjegyzés magamnak” megy fel, a válasz oda jön vissza)
„mehet”. Itt a szöveg TARTALOM (a kör válasza), mert a Signal végponttól végpontig titkosít, és a címzett maga a
Kommandant: a gép kódja CSAK a „Megjegyzés magamnak” beszélgetésbe küld (a címzett ott rögzített, nem a Bridge adja).
A bizalmi kapu élesítése nélkül ennyi mehet. `valasz_szabad()` — MIND a négy kell, különben a kapu dönt:
1. a CSATORNA a `VALASZ_CSATORNAK` egyike: ma CSAK a `signal-gep`;
2. a csatorna kapcsolója be: `CSATORNA_SIGNALGEP_KULDES=1`;
3. a CÍMZETT a gazda: a csatorna engedélylistáján van (`CSATORNA_SIGNALGEP_ENGEDETT`; üres lista = nincs gazda);
4. a szöveg a KÖR VÁLASZA a gazda üzenetére (a `csatornak.Kozpont` a `kuld_naplozva`-ban és a napló újraküldésében
   jelzi így; a közvetlen `kuld` — értesítés, jelentés, a modell saját küldése — NEM).
Minden más (más csatorna, más címzett, értesítés ezen a csatornán is, kikapcsolt kapcsoló) változatlanul a kapura vár.

MIT AD
------
* `valasz_szabad(csatorna, cimzett, *, kor_valasz)` → (bool, ok): a gazda-válasz kivétele áll-e.
* `Jelzes(sablon, nezet="")` — a jelzés (megváltoztathatatlan); `szoveg()`, `cim()`, `link()`, `fejlecek()`.
* `szabad(csatorna, cimzett, jelzes, illeszto=None)` → (bool, ok): a kivétel áll-e.
* `cim()` — a gazda címe az ntfy-n (`NTFY_TOPIC`).
* `kuld(jelzes)` → (bool, ok): a futó `Kozpont`-on át (`csatorna_bekotes.kozpont()`), soha nem dob.
* `uj_tema()` — egy 32 jeles véletlen témanév (a Railway `NTFY_TOPIC`-jához; a témát NEM a kód választja ki).
* Parancssor: `python gazda_jelzes.py tema` (új témanév) · `python gazda_jelzes.py proba` (egy valódi próbapush egy
  EGYSZER HASZNÁLATOS, véletlen témára, „próba” tartalommal — a teljes úton: Kozpont → Hermes ntfy-illesztő; kiírja a
  HTTP-kódot).
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import string
from dataclasses import dataclass

logger = logging.getLogger("gazda_jelzes")

#: A Kommandant saját jelzőcsatornái. Ma csak az ntfy: push a telefonra, fiók és webhook nélkül.
JELZO_CSATORNAK = frozenset({"ntfy"})
#: GAZDA-VÁLASZ: ahol a kör válasza (tartalommal) a gazdának kapu nélkül is mehet. Ma csak a Kommandant saját Signalja,
#: a gépen át (végpont-titkosított; a gép csak a „Megjegyzés magamnak”-ba ír).
VALASZ_CSATORNAK = frozenset({"signal-gep"})
#: A gépi jelzés-sablonok: kulcs → (szöveg, cím). Tartalom nélkül: se a válasz, se a kérdés, se név.
SABLONOK: dict[str, tuple[str, str]] = {
    "kabin_kesz": ("Kész a válasz a kabinban · Claus", "Claus"),
    "kabin_hiba": ("A kör hibával állt meg, a részlet a kabinban · Claus", "Claus"),
    "proba": ("próba", "Claus"),
}
_NEZET_RE = re.compile(r"^[a-z0-9]{1,24}$")
TEMA_HOSSZ = 32
_TEMA_ABC = string.ascii_lowercase + string.digits
IGEN = ("1", "be", "igen", "true", "on", "yes")


def _env(nev: str) -> str:
    return (os.environ.get(nev) or "").strip()


def nyilvanos_alap() -> str:
    """A kabin címe: `BRIDGE_PUBLIC_URL`, különben `https://$RAILWAY_PUBLIC_DOMAIN`; a kérés Host-fejléce SOHA."""
    alap = _env("BRIDGE_PUBLIC_URL").rstrip("/")
    if not alap and _env("RAILWAY_PUBLIC_DOMAIN"):
        alap = "https://" + _env("RAILWAY_PUBLIC_DOMAIN").strip("/")
    return alap if alap.startswith("https://") or alap.startswith("http://localhost") else ""


@dataclass(frozen=True)
class Jelzes:
    """Egy gazda-jelzés: a sablon kulcsa és (ha van) a kabin-nézet, ahova a koppintás visz. A szöveget a kód rakja
    össze a sablonból — szabad szöveg nem adható át."""

    sablon: str
    nezet: str = ""

    def __post_init__(self) -> None:
        if self.sablon not in SABLONOK:
            raise ValueError(f"ismeretlen jelzés-sablon: {self.sablon!r}")
        if self.nezet and not _NEZET_RE.match(self.nezet):
            raise ValueError("a nézet-azonosító csak kis betű és szám lehet (legfeljebb 24 jel)")

    def szoveg(self) -> str:
        return SABLONOK[self.sablon][0]

    def cim(self) -> str:
        return SABLONOK[self.sablon][1]

    def link(self) -> str:
        alap = nyilvanos_alap()
        if not alap or self.sablon == "proba":
            return ""
        return f"{alap}/app/?nezet=ugynok&ugynok={self.nezet}" if self.nezet else f"{alap}/app/"

    def fejlecek(self) -> dict[str, str]:
        """Az ntfy-kiadás kiegészítői (cím, koppintásra nyíló link) — szintén gépi."""
        f = {"title": self.cim()}
        if self.link():
            f["click"] = self.link()
        return f


def cim(csatorna: str = "ntfy") -> str:
    """A gazda címe a jelzőcsatornán: az ntfy-n a `NTFY_TOPIC` téma."""
    return _env("NTFY_TOPIC") if csatorna == "ntfy" else ""


def kapcsolo(csatorna: str = "ntfy") -> bool:
    return _env(f"CSATORNA_{csatorna.upper().replace('-', '')}_KULDES").lower() in IGEN


def valasz_szabad(csatorna: str, cimzett: str, *, kor_valasz: bool) -> tuple[bool, str]:
    """A GAZDA-VÁLASZ kivétele áll-e (a modul fejlécének „második kivétel” 1–4. pontja)."""
    if csatorna not in VALASZ_CSATORNAK:
        return False, f"a {csatorna} nem a gazda-válasz csatornája"
    if kor_valasz is not True:
        return False, "nem a kör válasza (értesítés, jelentés, a modell saját küldése): a kapu dönt"
    if not kapcsolo(csatorna):
        return False, f"a {csatorna} kapcsolója ki (CSATORNA_{csatorna.upper().replace('-', '')}_KULDES)"
    import csatornak
    if not csatornak.engedett(csatorna):
        return False, "nincs gazda (üres engedélylista)"
    if not csatornak.engedett_e(cimzett, csatorna):
        return False, "a címzett nem a gazda"
    return True, ""


def szabad(csatorna: str, cimzett: str, jelzes, illeszto=None) -> tuple[bool, str]:
    """A kivétel áll-e (a modul fejlécének 1–3. pontja). `illeszto`: az élő illesztő (a kiadási témáját is nézzük)."""
    if csatorna not in JELZO_CSATORNAK:
        return False, f"a {csatorna} nem a Kommandant saját jelzőcsatornája"
    if not kapcsolo(csatorna):
        return False, f"a {csatorna} kapcsolója ki (CSATORNA_{csatorna.upper()}_KULDES)"
    tema = cim(csatorna)
    if not tema:
        return False, "nincs beállított téma (NTFY_TOPIC)"
    if str(cimzett or "").strip() != tema:
        return False, "a címzett nem a gazda témája"
    kiadasi = _env("NTFY_PUBLISH_TOPIC") or tema
    if kiadasi != tema:
        return False, "a kiadási téma (NTFY_PUBLISH_TOPIC) nem a gazda témája"
    if illeszto is not None and getattr(illeszto, "_publish_topic", tema) != tema:
        return False, "az élő illesztő kiadási témája nem a gazda témája"
    if type(jelzes) is not Jelzes:
        return False, "a szöveg nem gépi jelzés-sablonból jön"
    try:
        Jelzes(jelzes.sablon, jelzes.nezet)                 # újra ellenőrizve (a mezők nem cserélhetők ki)
    except (ValueError, TypeError) as e:
        return False, str(e)
    return True, ""


async def kuld(jelzes: Jelzes) -> tuple[bool, str]:
    """A jelzés a futó csatornaközponton át (a Hermes ntfy-illesztőjével). Soha nem dob."""
    try:
        import csatorna_bekotes
        kp = csatorna_bekotes.kozpont()
        if kp is None or "ntfy" not in kp.csatornak:
            return False, "az ntfy csatorna nem él (CSATORNAK=ntfy kell)"
        return await kp.jelez("ntfy", cim("ntfy"), jelzes)
    except Exception as e:  # noqa: BLE001 — a jelzés hibája semmit nem állít meg
        logger.warning("gazda_jelzes: a jelzés nem ment ki: %s", type(e).__name__)
        return False, f"{type(e).__name__}: {str(e)[:200]}"


def uj_tema() -> str:
    """Egy 32 jeles véletlen ntfy-témanév (kis betű és szám, ~165 bit). Ez a cím és a jelszó is: titokként kezelendő."""
    return "".join(secrets.choice(_TEMA_ABC) for _ in range(TEMA_HOSSZ))


async def proba_push() -> dict:
    """Egy valódi próbapush egy EGYSZER HASZNÁLATOS, véletlen témára („próba”), a teljes úton: Kozpont → Hermes
    ntfy-illesztő, élesített bizalmi kapu NÉLKÜL (a gazda-jelzés kivételén). → {tema, ok, http_kod, ok_szoveg}."""
    import csatorna_bekotes
    import csatorna_hermes
    import csatorna_naplo
    import csatornak
    tema = uj_tema()
    regi = {k: os.environ.get(k) for k in ("NTFY_TOPIC", "NTFY_PUBLISH_TOPIC", "CSATORNA_NTFY_KULDES", "BIZALOM_MOD")}
    os.environ.update({"NTFY_TOPIC": tema, "CSATORNA_NTFY_KULDES": "1"})
    os.environ.pop("NTFY_PUBLISH_TOPIC", None)
    os.environ.pop("BIZALOM_MOD", None)                     # árnyék: a kapu NEM éles — a kivétel viszi
    kp = csatornak.Kozpont(lambda *a: None, kuldhet=csatorna_bekotes.kuldhet, sajat_nyom=False,
                           naplo=csatorna_naplo.MemNaplo())
    try:
        allapot = await kp.indit_async(["ntfy"], osztalyok=csatorna_hermes.osztalyok(["ntfy"]))
        if "ntfy" not in allapot["elo"]:
            return {"tema": tema, "ok": False, "http_kod": None, "ok_szoveg": str(allapot["kimaradt"])}
        ok, ok_szoveg = await kp.jelez("ntfy", tema, Jelzes("proba"))
        illeszto = kp.csatornak["ntfy"].adapter
        return {"tema": tema, "ok": ok, "http_kod": getattr(illeszto, "utolso_http_kod", None), "ok_szoveg": ok_szoveg,
                "kapu_eles": csatorna_bekotes.kuldhet("ntfy")}
    finally:
        for nev, cs in list(kp.csatornak.items()):
            try:
                await cs.adapter.disconnect()
            except Exception:  # noqa: BLE001
                pass
        for k, v in regi.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


if __name__ == "__main__":
    import asyncio
    import json
    import sys

    import gazda_jelzes as _modul       # a `__main__` másolata helyett a modul (a `Jelzes` típus-ellenőrzés miatt)
    parancs = sys.argv[1] if len(sys.argv) > 1 else ""
    if parancs == "tema":
        print(_modul.uj_tema())
    elif parancs == "proba":
        print(json.dumps(asyncio.run(_modul.proba_push()), ensure_ascii=False))
    else:
        print("használat: python gazda_jelzes.py tema | proba")
        sys.exit(2)
