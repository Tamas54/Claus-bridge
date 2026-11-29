"""SZÉF (2026-11-29) — mentett belépések, amelyeket a Bridge HASZNÁL, de a modell soha nem LÁT.

HONNAN: a Nod (n8n, Apache-2.0) Vault-ja (`src/server/vault*.ts`, `docs/trust/vault.mdx`). Ettől tud egy ügynök
weboldalon ügyet intézni: belép a Kommandant fiókjával úgy, hogy a jelszó nem kerül se promptba, se naplóba, se
eszköz-eredménybe.

A SZABÁLYOK (mind kódban, nem promptban)
----------------------------------------
1. A MODELL CSAK ENNYIT KAP egy belépésről (`Belepes.modell_nezet`): név, weboldal, a felhasználónév első két
   karaktere, van-e hitelesítő kulcs. A jelszót és a kódot a szerver írja be az oldalra (`belep`).
2. EREDETHEZ KÖTÖTT (`eredet_illik`): a belépés csak a mentett eredeten használható (protokoll + gazdagép + port),
   és a hozzá tartozó gyökér ↔ `www` páron. Más aldomain, más port, http a https helyett: NEM. A mezők KERETÉNEK
   eredetét is ellenőrizzük (beágyazott, idegen keretbe nem ír).
3. EGY ENGEDÉLY = EGY HASZNÁLAT (`Kitoltes`): a kitöltés egyszer hajtható végre; hiba után nem ismétli magától.
   Engedély nélkül (`engedely` üres) nincs kitöltés — az engedélyt a bizalmi kapu vagy a Kommandant igenje adja.
4. MINDEN HASZNÁLAT NAPLÓBAN: ki kérte (feladat), miért (engedély), hol (eredet), mi lett. Titok a naplóba nem kerül.
5. ZÁRVA BUKIK: kulcs nélkül vagy rossz kulccsal a széf nem ír és nem olvas (`SzefZarva`) — nem ír felül semmit.
6. MASZK (`maszkol`): a belépés utáni oldalszövegből és hibaüzenetből a titok minden alakja kikerül, mielőtt a
   modellhez jut.

TITKOSÍTÁS: AES-256-GCM; minden érték a rekordjához és a céljához kötött (AAD), így egy kimásolt érték máshol nem
nyílik. A kulcs az adatbázison KÍVÜL van: `SZEF_KULCS` (base64, 32 bájt) Railway-változó. ⚠ A kulcsról legyen
másolat (`~/Documents/`): nélküle a mentett belépések olvashatatlanok.

KÁRTYA SZÁNDÉKOSAN NINCS (a Kommandant szabálya: „PAN soha az ügynöknek”); a fizetés külön döntés.

BEKÖTÉS (Opus-prompt 03): a böngészőmotor illesztője a `Bongeszo` protokollt valósítja meg; a Feldwebel eszköze
(`belepes`) csak rekord-azonosítót és mezőválasztókat ad át.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import inspect
import ipaddress
import json
import logging
import os
import struct
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from typing import Protocol

import pgtar

logger = logging.getLogger("szef")

KULCS_VALTOZO = "SZEF_KULCS"
PROBA_KULCS = "szef_proba"
PROBA_SZOVEG = "szef-proba-v1"
MASZK = "«titok»"


class SzefZarva(RuntimeError):
    """A széf nem használható (nincs kulcs, rossz kulcs). Semmi nem íródott és semmi nem olvasódott."""


class SzefElutasit(RuntimeError):
    """A kérés szabályt sért (más eredet, nincs engedély, már felhasznált kitöltés). Titok nem mozdult."""


# ══ 1. KULCS ÉS TITKOSÍTÁS ══════════════════════════════════════════════════════════════════════════════════════

def uj_kulcs() -> str:
    """Új széfkulcs base64-ben — egyszer kell generálni, és a Railway-változóba meg a `~/Documents/`-be tenni."""
    return base64.b64encode(os.urandom(32)).decode()


def kulcs() -> bytes:
    nyers = (os.environ.get(KULCS_VALTOZO) or "").strip()
    if not nyers:
        raise SzefZarva(f"nincs széfkulcs ({KULCS_VALTOZO})")
    try:
        k = base64.b64decode(nyers, validate=True)
    except Exception:
        raise SzefZarva(f"a széfkulcs ({KULCS_VALTOZO}) nem érvényes base64") from None
    if len(k) != 32:
        raise SzefZarva(f"a széfkulcs ({KULCS_VALTOZO}) nem 32 bájt")
    return k


def lezar(k: bytes, kotes: list[str], ertek: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(k).encrypt(nonce, ertek.encode(), json.dumps(kotes).encode())).decode()


def kinyit(k: bytes, kotes: list[str], zart: str) -> str:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        b = base64.b64decode(zart)
        return AESGCM(k).decrypt(b[:12], b[12:], json.dumps(kotes).encode()).decode()
    except (InvalidTag, ValueError):
        raise SzefZarva("az érték ezzel a kulccsal és kötéssel nem nyitható") from None


# ══ 2. EREDET ═══════════════════════════════════════════════════════════════════════════════════════════════════

ALAP_PORT = {"https": 443, "http": 80}


def eredet(url: str) -> tuple[str, str, int]:
    """`(protokoll, gazdagép, port)`. Csak http(s); a gazdagép kisbetűs, záró pont nélkül."""
    u = urllib.parse.urlsplit((url or "").strip())
    if u.scheme not in ALAP_PORT or not u.hostname:
        raise SzefElutasit(f"nem webcím: {url!r}")
    return u.scheme, u.hostname.lower().rstrip("."), u.port or ALAP_PORT[u.scheme]


def eredet_szoveg(url: str) -> str:
    s, h, p = eredet(url)
    return f"{s}://{h}" + ("" if p == ALAP_PORT[s] else f":{p}")


def _www_parja(gazda: str) -> str | None:
    """A gyökér ↔ `www` pár, ha a név nyilvános domainnek látszik. IP-cím, helyi név, egytagú név: nincs pár."""
    try:
        ipaddress.ip_address(gazda)
        return None
    except ValueError:
        pass
    cimkek = gazda.split(".")
    if len(cimkek) < 2 or cimkek[-1] in ("local", "localhost", "internal", "lan", "test"):
        return None
    if cimkek[0] == "www":
        maradek = cimkek[1:]
        return ".".join(maradek) if len(maradek) >= 2 and maradek[0] != "www" else None
    return "www." + gazda


def helyi_gep(gazda: str) -> bool:
    """Visszacsatolt (loopback) cím: a saját gép (127.0.0.0/8, ::1, localhost, *.localhost)."""
    g = (gazda or "").lower().rstrip(".").strip("[]")
    if g == "localhost" or g.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(g).is_loopback
    except ValueError:
        return False


def mentheto_eredet(url: str) -> bool:
    """Menthető-e jelszó ehhez a weboldalhoz: https, vagy (a Nod szabálya szerint) a saját gépen http is — a helyi
    próbaportálhoz és a saját szolgáltatásokhoz. Más http-oldalra a jelszó nyíltan menne: oda nem."""
    try:
        s, h, _ = eredet(url)
    except SzefElutasit:
        return False
    return s == "https" or (s == "http" and helyi_gep(h))


def eredet_illik(mentett_url: str, oldal_url: str) -> bool:
    """A mentett belépés használható-e ezen az oldalon. Az út nem számít; protokoll, port és gazdagép igen."""
    try:
        ms, mh, mp = eredet(mentett_url)
        os_, oh, op = eredet(oldal_url)
    except SzefElutasit:
        return False
    if (ms, mp) != (os_, op):
        return False
    return mh == oh or _www_parja(mh) == oh


# ══ 3. HITELESÍTŐ KÓD (TOTP, RFC 6238) ══════════════════════════════════════════════════════════════════════════

def totp(titok_b32: str, *, most: float | None = None, lepes: int = 30, jegy: int = 6) -> str:
    tiszta = titok_b32.replace(" ", "").replace("-", "").upper()
    kulcs_b = base64.b32decode(tiszta + "=" * (-len(tiszta) % 8))
    szamlalo = struct.pack(">Q", int((time.time() if most is None else most) // lepes))
    h = hmac.new(kulcs_b, szamlalo, hashlib.sha1).digest()
    i = h[-1] & 0x0F
    return str((struct.unpack(">I", h[i:i + 4])[0] & 0x7FFFFFFF) % 10 ** jegy).zfill(jegy)


# ══ 4. MASZK ════════════════════════════════════════════════════════════════════════════════════════════════════

def _alakok(titok: str) -> set[str]:
    """A titok alakjai, ahogy egy oldalon, URL-ben vagy hibaüzenetben megjelenhet."""
    b = titok.encode()
    return {titok, urllib.parse.quote(titok, safe=""), urllib.parse.quote_plus(titok),
            base64.b64encode(b).decode(), base64.urlsafe_b64encode(b).decode().rstrip("="),
            json.dumps(titok)[1:-1], titok.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}


def maszkol(szoveg: str, titkok) -> str:
    """A `szoveg`-ből minden titok minden alakja kikerül. A 4 karakternél rövidebb titkot nem maszkoljuk
    (mindenhol találatot adna) — ilyet a széf nem is ment el (`MIN_TITOK`)."""
    if not szoveg:
        return szoveg
    alakok = sorted({a for t in titkok if t and len(t) >= MIN_TITOK for a in _alakok(t)}, key=len, reverse=True)
    for a in alakok:
        szoveg = szoveg.replace(a, MASZK)
    return szoveg


MIN_TITOK = 4


# ══ 5. REKORD ═══════════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Belepes:
    id: str
    nev: str                # a Kommandant adta név ("Munkahelyi riportok")
    eredet: str             # "https://reports.example.com"
    felhasznalo_z: str      # zárt
    jelszo_z: str           # zárt
    totp_z: str = ""        # zárt hitelesítő kulcs, ha van
    letrehozva: float = 0.0
    felhasznalo_eleje: str = ""     # az első két karakter, nyíltan (ennyit lát a modell és a jóváhagyó kérdés)

    def modell_nezet(self) -> dict:
        return {"id": self.id, "nev": self.nev, "weboldal": self.eredet,
                "felhasznalo": (self.felhasznalo_eleje + "…") if self.felhasznalo_eleje else "",
                "hitelesito_kod": bool(self.totp_z)}


class Bongeszo(Protocol):
    """Amit a böngészőmotor illesztőjének tudnia kell. A metódusok lehetnek aszinkronok is."""

    def oldal_url(self) -> str: ...
    def mezo_eredet(self, valaszto: str) -> str | None: ...   # a mezőt tartalmazó KERET URL-je; None, ha nincs ilyen mező
    def beir(self, valaszto: str, ertek: str) -> None: ...    # NAPLÓZÁS ÉS KÉPERNYŐKÉP NÉLKÜL
    def kattint(self, valaszto: str) -> None: ...


async def _var(x):
    return await x if inspect.isawaitable(x) else x


class Kitoltes:
    """Egy engedélyezett, EGYSZER végrehajtható privát kitöltés. A titok csak ebben az objektumban él, a
    `vegrehajt` idejéig; a szöveges alakja (`repr`) semmit nem árul el."""

    __slots__ = ("_szef", "_rekord", "_titkok", "_kesz", "feladat")

    def __init__(self, szef: "Szef", rekord: Belepes, titkok: dict, feladat: str):
        self._szef, self._rekord, self._titkok, self._kesz, self.feladat = szef, rekord, titkok, False, feladat

    def __repr__(self) -> str:
        return f"<Kitoltes {self._rekord.nev!r} @ {self._rekord.eredet} {'felhasználva' if self._kesz else 'kész'}>"

    def titkok(self) -> list[str]:
        """A maszkoláshoz: a hívó ezzel tisztítja a belépés UTÁNI oldalszöveget (`maszkol`)."""
        return [v for v in self._titkok.values() if v]

    async def vegrehajt(self, b: Bongeszo, *, felhasznalo_mezo: str = "", jelszo_mezo: str = "",
                        kod_mezo: str = "", bekuldo: str = "") -> dict:
        """Beírja a megadott mezőket és beküld. Csak állapotot ad vissza. Minden megadott mezőnek léteznie kell, és a
        mentett eredeten kell lennie — különben SEMMIT nem ír be."""
        if self._kesz:
            raise SzefElutasit("ez a kitöltés már fel lett használva; új engedély kell")
        r, szef = self._rekord, self._szef
        mezok = [(felhasznalo_mezo, "felhasznalo"), (jelszo_mezo, "jelszo"), (kod_mezo, "kod")]
        mezok = [(v, m) for v, m in mezok if v]
        if not mezok:
            raise SzefElutasit("nincs megadva kitöltendő mező")
        try:
            oldal = await _var(b.oldal_url())
            if not eredet_illik(r.eredet, oldal):
                raise SzefElutasit(f"az oldal ({_biztos_eredet(oldal)}) nem a mentett weboldal ({r.eredet})")
            for valaszto, _ in mezok + ([(bekuldo, "bekuldo")] if bekuldo else []):
                keret = await _var(b.mezo_eredet(valaszto))
                if keret is None:
                    raise SzefElutasit(f"a mező nincs az oldalon: {valaszto}")
                if not eredet_illik(r.eredet, keret):
                    raise SzefElutasit(f"a mező ({valaszto}) idegen keretben van ({_biztos_eredet(keret)})")
            if kod_mezo and not self._titkok.get("totp"):
                raise SzefElutasit("ehhez a belépéshez nincs hitelesítő kulcs mentve")
        except SzefElutasit as e:
            szef._naploz(r, self.feladat, "elutasitva", str(e))
            raise
        self._kesz = True       # innen a kitöltés elhasználódott, akkor is, ha a beírás félbeszakad
        try:
            for valaszto, mi in mezok:
                ertek = totp(self._titkok["totp"]) if mi == "kod" else self._titkok[mi]
                await _var(b.beir(valaszto, ertek))
            if bekuldo:
                await _var(b.kattint(bekuldo))
        except Exception as e:
            uzenet = maszkol(f"{type(e).__name__}: {e}", self.titkok())[:300]
            szef._naploz(r, self.feladat, "bizonytalan", uzenet)
            return {"ok": False, "allapot": "bizonytalan", "uzenet": "a privát kitöltés megszakadt: " + uzenet
                    + " — nézd meg az oldalt, mielőtt újra kérnéd; magától nem ismétlődik"}
        szef._naploz(r, self.feladat, "bekuldve" if bekuldo else "beirva", ", ".join(m for _, m in mezok))
        return {"ok": True, "allapot": "bekuldve" if bekuldo else "beirva"}


def _biztos_eredet(url: str) -> str:
    try:
        return eredet_szoveg(url)
    except SzefElutasit:
        return "ismeretlen"


# ══ 6. A SZÉF ═══════════════════════════════════════════════════════════════════════════════════════════════════

class Szef:
    def __init__(self, tar=None, kv=None, tulaj: str = "kommandant"):
        self.tar = tar or (PgSzeftar() if pgtar.van() else _MEM_TAR)
        self.kv = kv or pgtar.kv()
        self.tulaj = tulaj
        self._ellenorizve = False

    def _kulcs(self) -> bytes:
        """A kulcs, a meglévő adathoz ELLENŐRIZVE: rossz kulccsal nem írunk új rekordot a régiek mellé."""
        k = kulcs()
        if not self._ellenorizve:
            proba = self.kv.olvas(PROBA_KULCS)
            if proba is None:
                self.kv.ir(PROBA_KULCS, lezar(k, [self.tulaj, PROBA_KULCS], PROBA_SZOVEG))
            else:
                try:
                    kinyit(k, [self.tulaj, PROBA_KULCS], proba)
                except SzefZarva:
                    raise SzefZarva(f"a széfkulcs ({KULCS_VALTOZO}) nem az, amivel a széf készült") from None
            self._ellenorizve = True
        return k

    def ment(self, nev: str, url: str, felhasznalo: str, jelszo: str, totp_titok: str = "") -> dict:
        k = self._kulcs()
        if not nev.strip() or not felhasznalo or len(jelszo) < MIN_TITOK:
            raise SzefElutasit(f"név, felhasználónév és legalább {MIN_TITOK} karakteres jelszó kell")
        if not mentheto_eredet(url):
            raise SzefElutasit("jelszót csak https-oldalhoz mentünk (http csak a saját gépen: localhost, 127.0.0.1)")
        if totp_titok:
            totp(totp_titok)    # érvénytelen kulcsnál itt bukik, nem belépés közben
        rid = uuid.uuid4().hex
        r = Belepes(id=rid, nev=nev.strip()[:80], eredet=eredet_szoveg(url),
                    felhasznalo_z=lezar(k, [self.tulaj, rid, "felhasznalo"], felhasznalo),
                    jelszo_z=lezar(k, [self.tulaj, rid, "jelszo"], jelszo),
                    totp_z=lezar(k, [self.tulaj, rid, "totp"], totp_titok) if totp_titok else "",
                    letrehozva=time.time(), felhasznalo_eleje=felhasznalo[:2])
        self.tar.beszur(r)
        self._naploz(r, "", "mentve", "")
        return r.modell_nezet()

    def lista(self) -> list[dict]:
        return [r.modell_nezet() for r in self.tar.sorok()]

    def illok(self, oldal_url: str) -> list[dict]:
        """Az oldalon használható belépések (a modellnek: ebből választ, vagy ha több van, megkérdezi)."""
        return [r.modell_nezet() for r in self.tar.sorok() if eredet_illik(r.eredet, oldal_url)]

    def torol(self, rekord_id: str) -> bool:
        r = self._rekord(rekord_id)
        self._naploz(r, "", "torolve", "")
        return self.tar.torol(rekord_id)

    def _rekord(self, rekord_id: str) -> Belepes:
        for r in self.tar.sorok():
            if r.id == rekord_id:
                return r
        raise SzefElutasit("nincs ilyen mentett belépés")

    def kitoltes(self, rekord_id: str, oldal_url: str, *, feladat: str, engedely: str) -> Kitoltes:
        """Egy használat lefoglalása. `engedely`: honnan a jog (pl. "kommandant: »lépj be a riportoldalra«",
        "szabaly:12") — üresen nincs kitöltés. Az eredetet itt is, a végrehajtáskor is ellenőrizzük."""
        r = self._rekord(rekord_id)
        if not (engedely or "").strip():
            self._naploz(r, feladat, "elutasitva", "nincs engedély")
            raise SzefElutasit("a belépéshez engedély kell (a Kommandant szava vagy szabálya)")
        if not eredet_illik(r.eredet, oldal_url):
            self._naploz(r, feladat, "elutasitva", f"más eredet: {_biztos_eredet(oldal_url)}")
            raise SzefElutasit(f"ez a belépés csak itt használható: {r.eredet}")
        k = self._kulcs()
        titkok = {"felhasznalo": kinyit(k, [self.tulaj, r.id, "felhasznalo"], r.felhasznalo_z),
                  "jelszo": kinyit(k, [self.tulaj, r.id, "jelszo"], r.jelszo_z),
                  "totp": kinyit(k, [self.tulaj, r.id, "totp"], r.totp_z) if r.totp_z else ""}
        self._naploz(r, feladat, "engedelyezve", engedely[:300])
        return Kitoltes(self, r, titkok, feladat)

    def _naploz(self, r: Belepes, feladat: str, esemeny: str, reszlet: str) -> None:
        try:
            self.tar.naploz({"ido": time.time(), "rekord": r.id, "nev": r.nev, "eredet": r.eredet,
                             "feladat": feladat, "esemeny": esemeny, "reszlet": reszlet})
        except Exception as e:
            logger.warning("szef: a napló nem írható (%s)", e)

    def naplo(self, limit: int = 100) -> list[dict]:
        return self.tar.naplo(limit)


# ══ 7. TÁR ══════════════════════════════════════════════════════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS szef_belepes (
    id         text PRIMARY KEY,
    letrehozva timestamptz NOT NULL DEFAULT now(),
    adat       jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS szef_naplo (
    id   bigserial PRIMARY KEY,
    ido  timestamptz NOT NULL DEFAULT now(),
    adat jsonb NOT NULL
)"""


class MemSzeftar:
    def __init__(self):
        self._r: dict[str, Belepes] = {}
        self._n: list[dict] = []

    def sorok(self) -> list[Belepes]:
        return sorted(self._r.values(), key=lambda r: r.letrehozva)

    def beszur(self, r: Belepes) -> None:
        self._r[r.id] = r

    def torol(self, rid: str) -> bool:
        return self._r.pop(rid, None) is not None

    def naploz(self, sor: dict) -> None:
        self._n.append(sor)

    def naplo(self, limit: int = 100) -> list[dict]:
        return self._n[-limit:][::-1]


class PgSzeftar:
    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    def sorok(self) -> list[Belepes]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "szef", SEMA)
            return [Belepes(**r["adat"]) for r in k.execute("SELECT adat FROM szef_belepes ORDER BY letrehozva")]

    def beszur(self, r: Belepes) -> None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "szef", SEMA)
            k.execute("INSERT INTO szef_belepes (id, adat) VALUES (%s, %s)", [r.id, pgtar.jsonb(r.__dict__)])

    def torol(self, rid: str) -> bool:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "szef", SEMA)
            return k.execute("DELETE FROM szef_belepes WHERE id = %s", [rid]).rowcount > 0

    def naploz(self, sor: dict) -> None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "szef", SEMA)
            k.execute("INSERT INTO szef_naplo (adat) VALUES (%s)", [pgtar.jsonb(sor)])

    def naplo(self, limit: int = 100) -> list[dict]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "szef", SEMA)
            return [r["adat"] for r in k.execute("SELECT adat FROM szef_naplo ORDER BY id DESC LIMIT %s", [limit])]


_MEM_TAR = MemSzeftar()
