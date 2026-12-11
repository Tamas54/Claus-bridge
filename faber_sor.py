"""FABER-SOR (2026-11-30, Opus-prompt 09, 2. lépés) — a Faber kérelem-sora a Bridge Postgresében.

MIÉRT
-----
Eddig a kérelmek a Kommandant gépén, a tudásbázis Postgresének `faber_kerelem` táblájában éltek: kikapcsolt gépnél a
sor is elérhetetlen volt. A Kommandant döntése (11-29, 11-30 „faber mehet”): Faber a felhőben is él, a Bridge mellett.
Ehhez a sor a Bridge-é lesz. A gépi Faber (`~/faber/faber.py`, `FABER_SOR=bridge`) és a felhős Faber (`faber_felho/`)
UGYANEZT a sort olvassa, a Bridge API-ján át (`faber_api.py`) — adatbázis-hozzáférést egyik sem kap.

MI VAN BENNE
------------
* `faber_sor` — a kérelem (a mai `faber_kerelem` oszlopai + `gazda`, `alairas`, `forras_kulcs`, PR-mezők, költség).
  A szám folytatódik: az átvétel (`atvesz`) a gép régi sorait azonos számmal veszi át, és a számláló utánuk lép.
* `faber_futas` — egy kérelem egy futása (gépi vagy felhős, éles vagy árnyék): idő, költség, PR, teszt, jelek. Az
  árnyékfutás (3. lépés) csak ide ír, a kérelem állapotához nem nyúl. Az összevetés (`osszevetes`) ebből készül.
* A KAPU — egy, nem öt (09: „a többi forrás ugyanezen a kapun megy át”). A gépi forrásra (HOPSZ, tanuló):
  `HOPSZ_AUTO`, ugyanaz az aláírás 7 napig egyszer, napi plafon (`HOPSZ_NAPI_MAX`, budapesti nap). Ugyanaz a szabály,
  mint a gépi Faber `hopsz_kapu`-ja — a Bridge-sorban egyszer, atomosan.
* A GAZDA — műhelyenként egy (09: „egy feladat = egy ügynök”). `FABER_FELHO_MUHELYEK` (vesszővel; alapból üres →
  minden a gépé). A felvétel (`felvesz`) csak a saját gazdájú kérelmet adja ki, `FOR UPDATE SKIP LOCKED`-del.
* A KERET — a `nachtschicht.Szamla` mintájára, ELŐRE LEFOGLALVA: a felhős futás indulás előtt lefoglal (kérelmenként
  `FABER_KERET_KERELEM_USD`, alapból 10; havonta `FABER_KERET_HAVI_USD`, alapból 120), és a zárásnál a tényleges
  költséggel számol el. A lefoglalt összeg a Managed Agents munkamenet kemény plafonja is (`budget`). Ha a hónapból
  vagy a kérelem keretéből nem jut legalább `FABER_KERET_MIN_USD` (1), a kérelem nem indul: vár, és a kabin kimondja.
  Az árnyékfutás is a keretből megy (valódi pénz).

* ÖNFEJLESZTŐ (12-02, #3383–3384, `faber_fejleszt.py`): a FEJLESZT új forrásai (hiány, tanulság, használat, ötlet)
  ugyanezen a kapun mennek (`GEPI_FORRASOK`). A FEJLESZT-kérelem az (a) kapu kártyájával indul: `inditasra_var`
  állapotban születik (a `felvesz` csak az `uj`-at adja ki, az árnyékfutás sem veszi fel), és csak a Kommandant
  gombjára lesz `uj`. A keret elfogyása megállás (`keret_elfogyott`), nem hiba.
* ALKOTMÁNY (`faber_alkotmany.py`): gépi forrás kérelme, amely a Faber kapujára, a jóváhagyási útra, a
  jogosultságaira, a védett listára vagy az őrző tesztekre mutat, NEM INDUL (`kihagyva`: „ALKOTMÁNY: …”).
* A GÉPI FABER 11-30 UTÁNI MEZŐI (12-11, a `FABER_SOR=bridge` átállás előtt): `kommandant_szava` (a Kommandant saját
  mondata, ha a kérelem elkülöníti — az önálló élesítés és az alkotmány kapuja ezt nézi), `csendes` (a Coordinator
  ügyéé: a rutinüzenet csak a kabinba), a `dontes_ideje` írható (a házmester a kézi beolvasztás idejét írja), és a
  `feltoltes_hiba` állapot (helyben élesítve, a feltöltés nem ment: élesben még a régi fut). Az állapot így egy helyen
  van: a gépi és a felhős Faber ugyanazt látja. A meglévő táblához az oszlop induláskor, csak ha hiányzik, adódik hozzá
  (`SEMA_MEZOK`): a meglévő oszlopnál nincs ALTER, nincs zár.

DSN nélkül (teszt, helyi gép) memória-sor fut ugyanazzal a felülettel, és ezt a `pg()` kimondja (pgtar-szabály).
"""
from __future__ import annotations

import copy
import itertools
import os
import threading
from datetime import datetime, timedelta, timezone

import faber_alkotmany
import pgtar

ALLAPOTOK = ("uj", "dolgozik", "jovahagyasra_var", "elesitve", "bukott", "elvetve", "nincs_valtozas", "nem_tudta",
             "visszaallitva", "cli_clausnak", "inditasra_var", "keret_elfogyott", "alkotmany_tiltva",
             "feltoltes_hiba")
#: ezekben az állapotokban a kérelem még a műhelyé vagy a Kommandanté (a kabin „mi vár” listája)
NYITOTT = ("uj", "dolgozik", "jovahagyasra_var", "inditasra_var")
#: a gépi forrás EGY kapuja (HOPSZ, tanuló, és az önfejlesztő új forrásai: hiány, tanulság, használat, ötlet)
GEPI_FORRASOK = ("hopsz", "tanulo", *faber_alkotmany.FEJLESZT_FORRASOK)
#: új kérelem ezekkel az állapotokkal születhet (a FEJLESZT-forrásé mindig `inditasra_var`: az (a) kapu előtt áll)
KEZDO_ALLAPOTOK = ("uj", "cli_clausnak", "inditasra_var")
#: az árnyékfutás ezeket NEM veszi fel (a jóváhagyatlan ötlet és az alkotmány tiltotta kérelem nem fut, pénzért sem)
ARNYEK_KIZART = ("cli_clausnak", "inditasra_var", "alkotmany_tiltva")
MUNKASOK = ("gep", "felho")
FUTAS_ALLAPOTOK = ("fut", "kesz", "bukott", "megszakitva")
#: a kérelem mezői, amelyeket a műhely (gépi vagy felhős) írhat — a `gazda`, a `forras`, a `kivansag` nem ilyen
IRHATO = ("allapot", "ag", "munkafa", "jelentes", "diffstat", "teszt", "dontes", "smoke", "megjegyzes", "nonce",
          "pr_szam", "pr_fej_sha", "alap_sha", "kommandant_szava", "csendes", "dontes_ideje")
HOPSZ_JEL = "[hopsz:{}]"
_SZOVEG_MAX = 20000

SEMA = """
CREATE TABLE IF NOT EXISTS faber_sor (
    id           serial PRIMARY KEY,
    letrehozva   timestamptz NOT NULL DEFAULT now(),
    frissitve    timestamptz NOT NULL DEFAULT now(),
    forras       text,
    repo         text NOT NULL,
    kivansag     text NOT NULL,
    allapot      text NOT NULL DEFAULT 'uj',
    gazda        text NOT NULL DEFAULT 'gep',
    alairas      text,
    forras_kulcs text UNIQUE,
    ag text, munkafa text, jelentes text, diffstat text, teszt text,
    dontes text, dontes_ideje timestamptz, smoke text, megjegyzes text, nonce text,
    lefoglalta   text,
    lefoglalva   timestamptz,
    pr_szam      integer,
    pr_fej_sha   text,
    alap_sha     text,
    koltseg_usd  numeric(10,4) NOT NULL DEFAULT 0,
    kommandant_szava text,
    csendes      boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS faber_sor_felvetel ON faber_sor (allapot, gazda, id);
CREATE TABLE IF NOT EXISTS faber_futas (
    id           serial PRIMARY KEY,
    kerelem_id   integer NOT NULL REFERENCES faber_sor(id),
    munkas       text NOT NULL,
    arnyek       boolean NOT NULL DEFAULT false,
    honap        text NOT NULL,
    kezdet       timestamptz NOT NULL DEFAULT now(),
    vege         timestamptz,
    allapot      text NOT NULL DEFAULT 'fut',
    session_id   text,
    foglalt_usd  numeric(10,4) NOT NULL DEFAULT 0,
    koltseg_usd  numeric(10,4),
    pr_szam      integer,
    pr_fej_sha   text,
    diffstat     text,
    teszt_ok     boolean,
    jelek        jsonb NOT NULL DEFAULT '[]'::jsonb,
    megjegyzes   text
);
CREATE INDEX IF NOT EXISTS faber_futas_honap ON faber_futas (honap);
CREATE INDEX IF NOT EXISTS faber_futas_kerelem ON faber_futas (kerelem_id);
"""
#: A 12-11-i oszlopok a MEGLÉVŐ táblához (az új táblában a fenti CREATE már tartalmazza őket). Csak a hiányzó oszlopra
#: fut ALTER: az `ADD COLUMN IF NOT EXISTS` a meglévő oszlopnál is ACCESS EXCLUSIVE zárat kérne, ezért előbb az
#: information_schema dönt; az IF NOT EXISTS csak két egyszerre induló folyamat versenyére marad. Idempotens.
UJ_OSZLOPOK = (("kommandant_szava", "text"), ("csendes", "boolean NOT NULL DEFAULT false"))
SEMA_MEZOK = "DO $$\nBEGIN\n" + "".join(
    f"  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
    f"AND table_name = 'faber_sor' AND column_name = '{nev}') THEN\n"
    f"    ALTER TABLE faber_sor ADD COLUMN IF NOT EXISTS {nev} {tipus};\n  END IF;\n" for nev, tipus in UJ_OSZLOPOK
) + "END $$;\n"


class SorHiba(ValueError):
    """Érvénytelen kérés a sorhoz (ismeretlen állapot, idegen kérelem, rossz munkás) — a hívó 4xx-et ad."""


# ══ BEÁLLÍTÁSOK (környezet) ══════════════════════════════════════════════

def _lista(nev: str) -> list[str]:
    return [x.strip() for x in os.environ.get(nev, "").split(",") if x.strip()]


def felho_muhelyek() -> list[str]:
    """A felhős Faber műhelyei (4. lépéstől pl. `bridge`). Alapból üres: minden kérelem gazdája a gép."""
    return _lista("FABER_FELHO_MUHELYEK")


def arnyek_muhelyek() -> list[str]:
    """Az árnyékfutás műhelyei (3. lépés: `bridge`). A felhős Faber ezek GÉPI kérelmeit is lefuttatja, kártya nélkül."""
    return _lista("FABER_ARNYEK_MUHELYEK")


def gazda(repo: str) -> str:
    return "felho" if repo in felho_muhelyek() else "gep"


def _szam(nev: str, alap: float) -> float:
    try:
        return max(0.0, float(os.environ.get(nev, "").strip() or alap))
    except ValueError:
        return alap


def keret_kerelem_usd() -> float:
    return _szam("FABER_KERET_KERELEM_USD", 10.0)


def keret_havi_usd() -> float:
    return _szam("FABER_KERET_HAVI_USD", 120.0)


def keret_min_usd() -> float:
    return _szam("FABER_KERET_MIN_USD", 1.0)


def arnyek_max() -> int:
    """Hány árnyékfutás legyen összesen (09: „vesd össze öt kérelmen”)."""
    return int(_szam("FABER_ARNYEK_MAX", 5))


def hopsz_aktiv() -> bool:
    return os.environ.get("HOPSZ_AUTO", "1").strip().lower() not in ("0", "ki", "off", "false", "no", "nem")


def hopsz_napi_max() -> int:
    return int(_szam("HOPSZ_NAPI_MAX", 3))


def _bp():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Budapest")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=1))


def honap(most: datetime | None = None) -> str:
    return (most or datetime.now(timezone.utc)).astimezone(_bp()).strftime("%Y-%m")


def _nap_eleje(most: datetime) -> datetime:
    return most.astimezone(_bp()).replace(hour=0, minute=0, second=0, microsecond=0)


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


def _kifele(sor: dict | None) -> dict | None:
    """JSON-ba írható másolat (idő ISO-szövegként, numeric float-ként)."""
    if sor is None:
        return None
    out = {}
    for k, v in sor.items():
        if isinstance(v, datetime):
            v = v.isoformat()
        elif v.__class__.__name__ == "Decimal":
            v = float(v)
        out[k] = v
    return out


def keret_szamol(havi_koltes: float, havi_foglalt: float, kerelem_koltes: float, kerelem_foglalt: float) -> float:
    """A következő futásra lefoglalható összeg (tiszta függvény): a kérelem és a hónap maradékának kisebbike."""
    marad_kerelem = keret_kerelem_usd() - kerelem_koltes - kerelem_foglalt
    marad_ho = keret_havi_usd() - havi_koltes - havi_foglalt
    return round(max(0.0, min(marad_kerelem, marad_ho)), 2)


# ══ MEMÓRIA-SOR (teszt, DSN nélkül) ══════════════════════════════════════

class MemSor:
    """A sor a memóriában — ugyanaz a felület és ugyanaz a szabály, mint a `PgSor`-é."""

    def __init__(self):
        self._zar = threading.RLock()
        self.sorok: dict[int, dict] = {}
        self.futasok: dict[int, dict] = {}
        self._kid = itertools.count(1)
        self._fid = itertools.count(1)
        self.eletjelek: dict[str, dict] = {}

    # — kérelem —
    def uj(self, *, forras: str, repo: str, kivansag: str, alairas: str = "", forras_kulcs: str = "",
           allapot: str = "uj", kommandant_szava: str = "", csendes: bool = False,
           most: datetime | None = None) -> dict:
        most = most or datetime.now(timezone.utc)
        with self._zar:
            if forras_kulcs:
                for s in self.sorok.values():
                    if s["forras_kulcs"] == forras_kulcs:
                        return {"id": s["id"], "uj": False, "kihagyva": None, "gazda": s["gazda"]}
            ok = _alkotmany_kapu(forras, kivansag) or self._kapu(forras, alairas, kivansag, most)
            if ok:
                return {"id": None, "uj": False, "kihagyva": ok, "gazda": gazda(repo)}
            allapot = _kezdo_allapot(forras, allapot)
            kid = next(self._kid)
            while kid in self.sorok:
                kid = next(self._kid)
            self.sorok[kid] = _uj_sor(kid, forras, repo, kivansag, allapot, alairas, forras_kulcs, most,
                                      kommandant_szava=kommandant_szava, csendes=csendes)
            return {"id": kid, "uj": True, "kihagyva": None, "gazda": self.sorok[kid]["gazda"]}

    def _kapu(self, forras, alairas, kivansag, most):
        if forras not in GEPI_FORRASOK:
            return None
        if not hopsz_aktiv():
            return "HOPSZ_AUTO=0"
        gepi = [s for s in self.sorok.values() if s["forras"] in GEPI_FORRASOK]
        if alairas and any(s["letrehozva"] > most - timedelta(days=7)
                           and (s["alairas"] == alairas or HOPSZ_JEL.format(alairas) in s["kivansag"]) for s in gepi):
            return "ugyanez a hiba 7 napon belül már megvolt"
        if sum(1 for s in gepi if s["letrehozva"] >= _nap_eleje(most)) >= hopsz_napi_max():
            return f"a napi plafon ({hopsz_napi_max()}) betelt"
        return None

    def atvesz(self, sorok: list[dict]) -> int:
        """A gép régi sorai, azonos számmal (egyszeri átvitel). A számláló a legnagyobb szám után lép."""
        n = 0
        with self._zar:
            for r in sorok:
                kid = int(r["id"])
                if kid in self.sorok:
                    continue
                s = _uj_sor(kid, r.get("forras"), r["repo"], r["kivansag"], r.get("allapot") or "uj", "",
                            f"gep:{kid}", _ido(r.get("letrehozva")) or datetime.now(timezone.utc),
                            kommandant_szava=r.get("kommandant_szava") or "", csendes=bool(r.get("csendes")))
                for k in IRHATO:
                    if r.get(k) is not None and k not in ("dontes", "dontes_ideje", "kommandant_szava", "csendes"):
                        s[k] = r[k]
                s["dontes"] = r.get("dontes")
                s["dontes_ideje"] = _ido(r.get("dontes_ideje"))
                self.sorok[kid] = s
                n += 1
            legnagyobb = max(self.sorok, default=0)
            self._kid = itertools.count(legnagyobb + 1)
        return n

    def kerelem(self, kid: int) -> dict | None:
        with self._zar:
            return _kifele(copy.deepcopy(self.sorok.get(int(kid))))

    def lista(self, n: int = 15, *, allapotok: tuple = ()) -> list[dict]:
        with self._zar:
            sorok = sorted(self.sorok.values(), key=lambda s: -s["id"])
            if allapotok:
                sorok = [s for s in sorok if s["allapot"] in allapotok]
            return [_kifele(copy.deepcopy(s)) for s in sorok[:n]]

    def allit(self, kid: int, mezok: dict, *, munkas: str | None = None) -> dict:
        mezok = _ellenoriz_mezok(mezok)
        with self._zar:
            s = self.sorok.get(int(kid))
            if s is None:
                raise SorHiba(f"nincs #{kid} kérelem")
            _munkas_jog(s, munkas)
            for k, v in mezok.items():
                s[k] = v
            if "dontes" in mezok and "dontes_ideje" not in mezok:
                s["dontes_ideje"] = datetime.now(timezone.utc)
            s["frissitve"] = datetime.now(timezone.utc)
            return _kifele(copy.deepcopy(s))

    def felvesz(self, munkas: str, muhelyek: list[str], *, arnyek: bool = False, keret: bool = False,
                most: datetime | None = None) -> dict:
        """A munkás következő kérelme (és a futás nyitása, felhőben a keret lefoglalása) — egy lépésben."""
        if munkas not in MUNKASOK:
            raise SorHiba(f"ismeretlen munkás: {munkas}")
        most = most or datetime.now(timezone.utc)
        with self._zar:
            if arnyek:
                if sum(1 for f in self.futasok.values() if f["arnyek"]) >= arnyek_max():
                    return {"kerelem": None, "ok": f"az árnyékfutások száma elérte a {arnyek_max()}-t"}
                arnyekolt = {f["kerelem_id"] for f in self.futasok.values() if f["arnyek"]}
                jeloltek = [s for s in sorted(self.sorok.values(), key=lambda x: x["id"])
                            if s["gazda"] == "gep" and s["repo"] in muhelyek and s["id"] not in arnyekolt
                            and s["allapot"] not in ARNYEK_KIZART and s["letrehozva"] > most - timedelta(days=3)]
            else:
                jeloltek = [s for s in sorted(self.sorok.values(), key=lambda x: x["id"])
                            if s["allapot"] == "uj" and s["gazda"] == munkas and s["repo"] in muhelyek]
            if not jeloltek:
                return {"kerelem": None, "ok": "nincs felvehető kérelem"}
            s = jeloltek[0]
            foglalt = 0.0
            if keret:
                foglalt = self._foglalhato(s["id"], most)
                if foglalt < keret_min_usd():
                    return {"kerelem": None, "ok": f"kereten túl: legfeljebb ${foglalt:.2f} foglalható "
                                                   f"(kérelem ${keret_kerelem_usd():.0f}, hónap ${keret_havi_usd():.0f})"}
            if not arnyek:
                s.update(allapot="dolgozik", lefoglalta=munkas, lefoglalva=most, frissitve=most)
            fid = next(self._fid)
            self.futasok[fid] = {"id": fid, "kerelem_id": s["id"], "munkas": munkas, "arnyek": arnyek,
                                 "honap": honap(most), "kezdet": most, "vege": None, "allapot": "fut",
                                 "session_id": None, "foglalt_usd": foglalt, "koltseg_usd": None, "pr_szam": None,
                                 "pr_fej_sha": None, "diffstat": None, "teszt_ok": None, "jelek": [],
                                 "megjegyzes": None}
            return {"kerelem": _kifele(copy.deepcopy(s)), "futas_id": fid, "keret_usd": foglalt, "ok": None}

    def _foglalhato(self, kid, most):
        ho = honap(most)
        havi = [f for f in self.futasok.values() if f["honap"] == ho]
        sajat = [f for f in self.futasok.values() if f["kerelem_id"] == kid]
        return keret_szamol(sum(f["koltseg_usd"] or 0 for f in havi if f["allapot"] != "fut"),
                            sum(f["foglalt_usd"] for f in havi if f["allapot"] == "fut"),
                            sum(f["koltseg_usd"] or 0 for f in sajat if f["allapot"] != "fut"),
                            sum(f["foglalt_usd"] for f in sajat if f["allapot"] == "fut"))

    def futas_zar(self, fid: int, *, munkas: str, allapot: str, koltseg_usd: float | None = None,
                  session_id: str | None = None, pr_szam: int | None = None, pr_fej_sha: str | None = None,
                  diffstat: str | None = None, teszt_ok: bool | None = None, jelek: list | None = None,
                  megjegyzes: str | None = None, kerelem: dict | None = None) -> dict:
        if allapot not in FUTAS_ALLAPOTOK or allapot == "fut":
            raise SorHiba(f"a futás zárása kesz|bukott|megszakitva, nem {allapot}")
        with self._zar:
            f = self.futasok.get(int(fid))
            if f is None or f["munkas"] != munkas:
                raise SorHiba(f"nincs #{fid} futás ennél a munkásnál")
            if f["allapot"] != "fut":
                raise SorHiba(f"a #{fid} futás már zárva ({f['allapot']})")
            koltseg = float(koltseg_usd or 0.0)
            f.update(allapot=allapot, vege=datetime.now(timezone.utc), koltseg_usd=koltseg, session_id=session_id,
                     pr_szam=pr_szam, pr_fej_sha=pr_fej_sha, diffstat=diffstat, teszt_ok=teszt_ok,
                     jelek=list(jelek or []), megjegyzes=megjegyzes)
            s = self.sorok[f["kerelem_id"]]
            if not f["arnyek"]:
                s["koltseg_usd"] = round(float(s["koltseg_usd"] or 0) + koltseg, 4)
                if kerelem:
                    self.allit(s["id"], kerelem, munkas=munkas)
            return _kifele(copy.deepcopy(f))

    def futasok_lista(self, n: int = 20, *, kerelem_id: int | None = None) -> list[dict]:
        with self._zar:
            fs = sorted(self.futasok.values(), key=lambda f: -f["id"])
            if kerelem_id is not None:
                fs = [f for f in fs if f["kerelem_id"] == int(kerelem_id)]
            return [_kifele(copy.deepcopy(f)) for f in fs[:n]]

    def honap_osszeg(self, most: datetime | None = None) -> dict:
        ho = honap(most)
        with self._zar:
            fs = [f for f in self.futasok.values() if f["honap"] == ho]
            return {"honap": ho, "koltes": round(sum(f["koltseg_usd"] or 0 for f in fs if f["allapot"] != "fut"), 2),
                    "foglalt": round(sum(f["foglalt_usd"] for f in fs if f["allapot"] == "fut"), 2),
                    "futasok": len(fs)}

    # — életjel —
    def eletjel(self, munkas: str, info: dict | None = None) -> None:
        if munkas not in MUNKASOK:
            raise SorHiba(f"ismeretlen munkás: {munkas}")
        self.eletjelek[munkas] = {"ido": datetime.now(timezone.utc).isoformat(), "info": dict(info or {})}

    def eletjel_olvas(self) -> dict:
        return copy.deepcopy(self.eletjelek)


def _ido(v):
    if v is None or isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return None


def _alkotmany_kapu(forras, kivansag) -> str | None:
    """Gépi forrás kérelme, amely alkotmányos célra mutat (`faber_alkotmany.kapu`) → az ok; különben None. A
    Kommandant forrásának kérelme itt átmegy: a diffnél a kapu kimondja, és a gombjára vár."""
    if not faber_alkotmany.gepi_forras(forras):
        return None
    k = faber_alkotmany.kapu(forras, kivansag)
    return k["ok"] if k["tiltva"] else None


def _kezdo_allapot(forras, allapot) -> str:
    """A FEJLESZT-forrás kérelme az (a) kapu előtt áll: `inditasra_var`, nem `uj` (nem a JAVÍT útján indul)."""
    if str(forras or "").lower() in faber_alkotmany.FEJLESZT_FORRASOK and allapot == "uj":
        return "inditasra_var"
    return allapot


def _uj_sor(kid, forras, repo, kivansag, allapot, alairas, forras_kulcs, most, *, kommandant_szava="",
            csendes=False) -> dict:
    if allapot not in KEZDO_ALLAPOTOK and not forras_kulcs.startswith("gep:"):
        raise SorHiba(f"új kérelem csak {'/'.join(KEZDO_ALLAPOTOK)} állapottal jöhet, nem {allapot}")
    if not str(repo or "").strip() or not str(kivansag or "").strip():
        raise SorHiba("a repó és a kívánság kötelező")
    return {"id": kid, "letrehozva": most, "frissitve": most, "forras": forras, "repo": repo,
            "kivansag": str(kivansag)[:_SZOVEG_MAX], "allapot": allapot, "gazda": gazda(repo),
            "alairas": alairas or None, "forras_kulcs": forras_kulcs or None, "ag": None, "munkafa": None,
            "jelentes": None, "diffstat": None, "teszt": None, "dontes": None, "dontes_ideje": None, "smoke": None,
            "megjegyzes": None, "nonce": None, "lefoglalta": None, "lefoglalva": None, "pr_szam": None,
            "pr_fej_sha": None, "alap_sha": None, "koltseg_usd": 0.0,
            "kommandant_szava": str(kommandant_szava)[:_SZOVEG_MAX] if str(kommandant_szava or "").strip() else None,
            "csendes": bool(csendes)}


def _ellenoriz_mezok(mezok: dict) -> dict:
    ki = {}
    for k, v in (mezok or {}).items():
        if k not in IRHATO:
            raise SorHiba(f"ez a mező nem írható: {k}")
        if k == "allapot" and v not in ALLAPOTOK:
            raise SorHiba(f"ismeretlen állapot: {v}")
        if k == "pr_szam" and v is not None:
            v = int(v)
        if k == "csendes":
            v = bool(v)
        if k == "dontes_ideje" and v is not None:
            v = _ido(v)
            if v is None:
                raise SorHiba("a dontes_ideje ISO-időpont legyen")
        if isinstance(v, str):
            v = v[:_SZOVEG_MAX]
        ki[k] = v
    return ki


def _munkas_jog(sor: dict, munkas: str | None) -> None:
    """A felhős munkás csak a SAJÁT (felhő-gazdájú, általa felvett) kérelmét írhatja; a gép a gép-gazdájút."""
    if munkas is None:
        return                      # a Bridge maga (merge-komponens, kabin)
    if munkas not in MUNKASOK:
        raise SorHiba(f"ismeretlen munkás: {munkas}")
    if sor["gazda"] != munkas:
        raise SorHiba(f"a #{sor['id']} kérelem gazdája a(z) {sor['gazda']}, nem a(z) {munkas}")


# ══ POSTGRES-SOR ═════════════════════════════════════════════════════════

class PgSor:
    """A sor a Bridge Postgresében (`pgtar`). Minden kérés egy tranzakció; a felvétel `FOR UPDATE SKIP LOCKED`, a
    keret-foglalás tranzakciós tanácsadó zárral (két felhős futás ne foglalja le ugyanazt a dollárt)."""

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def _k(self):
        return pgtar.kapcsolat(self.dsn)

    @staticmethod
    def _sema(k):
        pgtar.sema(k, "faber_sor", SEMA + SEMA_MEZOK)

    def uj(self, *, forras: str, repo: str, kivansag: str, alairas: str = "", forras_kulcs: str = "",
           allapot: str = "uj", kommandant_szava: str = "", csendes: bool = False,
           most: datetime | None = None) -> dict:
        most = most or datetime.now(timezone.utc)
        s = _uj_sor(0, forras, repo, kivansag, _kezdo_allapot(forras, allapot), alairas, forras_kulcs, most,
                    kommandant_szava=kommandant_szava, csendes=csendes)
        with self._k() as k:
            self._sema(k)
            k.execute("SELECT pg_advisory_xact_lock(hashtext('faber_sor_kapu'))")
            if forras_kulcs:
                r = k.execute("SELECT id, gazda FROM faber_sor WHERE forras_kulcs = %s", [forras_kulcs]).fetchone()
                if r:
                    return {"id": r["id"], "uj": False, "kihagyva": None, "gazda": r["gazda"]}
            ok = _alkotmany_kapu(forras, kivansag) or self._kapu(k, forras, alairas, most)
            if ok:
                return {"id": None, "uj": False, "kihagyva": ok, "gazda": s["gazda"]}
            r = k.execute("INSERT INTO faber_sor (letrehozva, frissitve, forras, repo, kivansag, allapot, gazda, "
                          "alairas, forras_kulcs, kommandant_szava, csendes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                          "RETURNING id",
                          [most, most, s["forras"], s["repo"], s["kivansag"], s["allapot"], s["gazda"], s["alairas"],
                           s["forras_kulcs"], s["kommandant_szava"], s["csendes"]]).fetchone()
            return {"id": r["id"], "uj": True, "kihagyva": None, "gazda": s["gazda"]}

    @staticmethod
    def _kapu(k, forras, alairas, most):
        if forras not in GEPI_FORRASOK:
            return None
        if not hopsz_aktiv():
            return "HOPSZ_AUTO=0"
        if alairas and k.execute(
                "SELECT 1 FROM faber_sor WHERE forras = ANY(%s) AND letrehozva > %s "
                "AND (alairas = %s OR strpos(kivansag, %s) > 0) LIMIT 1",
                [list(GEPI_FORRASOK), most - timedelta(days=7), alairas, HOPSZ_JEL.format(alairas)]).fetchone():
            return "ugyanez a hiba 7 napon belül már megvolt"
        ma = k.execute("SELECT count(*) AS n FROM faber_sor WHERE forras = ANY(%s) AND letrehozva >= %s",
                       [list(GEPI_FORRASOK), _nap_eleje(most)]).fetchone()["n"]
        if ma >= hopsz_napi_max():
            return f"a napi plafon ({hopsz_napi_max()}) betelt"
        return None

    def atvesz(self, sorok: list[dict]) -> int:
        n = 0
        with self._k() as k:
            self._sema(k)
            for r in sorok:
                kid = int(r["id"])
                s = _uj_sor(kid, r.get("forras"), r["repo"], r["kivansag"], r.get("allapot") or "uj", "",
                            f"gep:{kid}", _ido(r.get("letrehozva")) or datetime.now(timezone.utc),
                            kommandant_szava=r.get("kommandant_szava") or "", csendes=bool(r.get("csendes")))
                mezok = {m: r.get(m) for m in IRHATO if r.get(m) is not None}
                cur = k.execute(
                    "INSERT INTO faber_sor (id, letrehozva, frissitve, forras, repo, kivansag, allapot, gazda, "
                    "forras_kulcs, ag, munkafa, jelentes, diffstat, teszt, dontes, dontes_ideje, smoke, megjegyzes, "
                    "nonce, kommandant_szava, csendes) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT (id) DO NOTHING",
                    [kid, s["letrehozva"], s["letrehozva"], s["forras"], s["repo"], s["kivansag"], s["allapot"],
                     s["gazda"], s["forras_kulcs"], mezok.get("ag"), mezok.get("munkafa"), mezok.get("jelentes"),
                     mezok.get("diffstat"), mezok.get("teszt"), r.get("dontes"), _ido(r.get("dontes_ideje")),
                     mezok.get("smoke"), mezok.get("megjegyzes"), mezok.get("nonce"), s["kommandant_szava"],
                     s["csendes"]])
                n += cur.rowcount
            k.execute("SELECT setval(pg_get_serial_sequence('faber_sor', 'id'), "
                      "GREATEST((SELECT COALESCE(max(id), 0) FROM faber_sor), 1))")
        return n

    def kerelem(self, kid: int) -> dict | None:
        with self._k() as k:
            self._sema(k)
            return _kifele(k.execute("SELECT * FROM faber_sor WHERE id = %s", [int(kid)]).fetchone())

    def lista(self, n: int = 15, *, allapotok: tuple = ()) -> list[dict]:
        with self._k() as k:
            self._sema(k)
            if allapotok:
                sorok = k.execute("SELECT * FROM faber_sor WHERE allapot = ANY(%s) ORDER BY id DESC LIMIT %s",
                                  [list(allapotok), int(n)]).fetchall()
            else:
                sorok = k.execute("SELECT * FROM faber_sor ORDER BY id DESC LIMIT %s", [int(n)]).fetchall()
            return [_kifele(s) for s in sorok]

    def allit(self, kid: int, mezok: dict, *, munkas: str | None = None, _k=None) -> dict:
        mezok = _ellenoriz_mezok(mezok)
        if _k is not None:
            return self._allit(_k, kid, mezok, munkas)
        with self._k() as k:
            self._sema(k)
            return self._allit(k, kid, mezok, munkas)

    @staticmethod
    def _allit(k, kid, mezok, munkas):
        s = k.execute("SELECT * FROM faber_sor WHERE id = %s FOR UPDATE", [int(kid)]).fetchone()
        if s is None:
            raise SorHiba(f"nincs #{kid} kérelem")
        _munkas_jog(s, munkas)
        if mezok:
            reszek = [f"{m} = %s" for m in mezok] + ["frissitve = now()"]
            if "dontes" in mezok and "dontes_ideje" not in mezok:
                reszek.append("dontes_ideje = now()")
            s = k.execute(f"UPDATE faber_sor SET {', '.join(reszek)} WHERE id = %s RETURNING *",
                          [*mezok.values(), int(kid)]).fetchone()
        return _kifele(s)

    def felvesz(self, munkas: str, muhelyek: list[str], *, arnyek: bool = False, keret: bool = False,
                most: datetime | None = None) -> dict:
        if munkas not in MUNKASOK:
            raise SorHiba(f"ismeretlen munkás: {munkas}")
        most = most or datetime.now(timezone.utc)
        with self._k() as k:
            self._sema(k)
            if keret or arnyek:
                k.execute("SELECT pg_advisory_xact_lock(hashtext('faber_keret'))")
            if arnyek:
                n = k.execute("SELECT count(*) AS n FROM faber_futas WHERE arnyek").fetchone()["n"]
                if n >= arnyek_max():
                    return {"kerelem": None, "ok": f"az árnyékfutások száma elérte a {arnyek_max()}-t"}
                s = k.execute(
                    "SELECT * FROM faber_sor s WHERE gazda = 'gep' AND repo = ANY(%s) AND allapot <> ALL(%s) "
                    "AND letrehozva > %s AND NOT EXISTS (SELECT 1 FROM faber_futas f WHERE f.kerelem_id = s.id AND "
                    "f.arnyek) ORDER BY id LIMIT 1",
                    [list(muhelyek), list(ARNYEK_KIZART), most - timedelta(days=3)]).fetchone()
            else:
                s = k.execute("SELECT * FROM faber_sor WHERE allapot = 'uj' AND gazda = %s AND repo = ANY(%s) "
                              "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED", [munkas, list(muhelyek)]).fetchone()
            if s is None:
                return {"kerelem": None, "ok": "nincs felvehető kérelem"}
            foglalt = 0.0
            if keret:
                ho = honap(most)
                h = k.execute("SELECT COALESCE(sum(koltseg_usd) FILTER (WHERE allapot <> 'fut'), 0) AS kolt, "
                              "COALESCE(sum(foglalt_usd) FILTER (WHERE allapot = 'fut'), 0) AS fogl "
                              "FROM faber_futas WHERE honap = %s", [ho]).fetchone()
                q = k.execute("SELECT COALESCE(sum(koltseg_usd) FILTER (WHERE allapot <> 'fut'), 0) AS kolt, "
                              "COALESCE(sum(foglalt_usd) FILTER (WHERE allapot = 'fut'), 0) AS fogl "
                              "FROM faber_futas WHERE kerelem_id = %s", [s["id"]]).fetchone()
                foglalt = keret_szamol(float(h["kolt"]), float(h["fogl"]), float(q["kolt"]), float(q["fogl"]))
                if foglalt < keret_min_usd():
                    return {"kerelem": None, "ok": f"kereten túl: legfeljebb ${foglalt:.2f} foglalható "
                                                   f"(kérelem ${keret_kerelem_usd():.0f}, hónap ${keret_havi_usd():.0f})"}
            if not arnyek:
                s = k.execute("UPDATE faber_sor SET allapot = 'dolgozik', lefoglalta = %s, lefoglalva = %s, "
                              "frissitve = now() WHERE id = %s RETURNING *", [munkas, most, s["id"]]).fetchone()
            f = k.execute("INSERT INTO faber_futas (kerelem_id, munkas, arnyek, honap, kezdet, foglalt_usd) "
                          "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id", [s["id"], munkas, arnyek, honap(most), most,
                                                                       foglalt]).fetchone()
            return {"kerelem": _kifele(s), "futas_id": f["id"], "keret_usd": foglalt, "ok": None}

    def futas_zar(self, fid: int, *, munkas: str, allapot: str, koltseg_usd: float | None = None,
                  session_id: str | None = None, pr_szam: int | None = None, pr_fej_sha: str | None = None,
                  diffstat: str | None = None, teszt_ok: bool | None = None, jelek: list | None = None,
                  megjegyzes: str | None = None, kerelem: dict | None = None) -> dict:
        if allapot not in FUTAS_ALLAPOTOK or allapot == "fut":
            raise SorHiba(f"a futás zárása kesz|bukott|megszakitva, nem {allapot}")
        with self._k() as k:
            self._sema(k)
            f = k.execute("SELECT * FROM faber_futas WHERE id = %s FOR UPDATE", [int(fid)]).fetchone()
            if f is None or f["munkas"] != munkas:
                raise SorHiba(f"nincs #{fid} futás ennél a munkásnál")
            if f["allapot"] != "fut":
                raise SorHiba(f"a #{fid} futás már zárva ({f['allapot']})")
            koltseg = float(koltseg_usd or 0.0)
            f = k.execute("UPDATE faber_futas SET allapot = %s, vege = now(), koltseg_usd = %s, session_id = %s, "
                          "pr_szam = %s, pr_fej_sha = %s, diffstat = %s, teszt_ok = %s, jelek = %s, megjegyzes = %s "
                          "WHERE id = %s RETURNING *",
                          [allapot, koltseg, session_id, pr_szam, pr_fej_sha, diffstat, teszt_ok,
                           pgtar.jsonb(list(jelek or [])), megjegyzes, int(fid)]).fetchone()
            if not f["arnyek"]:
                k.execute("UPDATE faber_sor SET koltseg_usd = koltseg_usd + %s, frissitve = now() WHERE id = %s",
                          [koltseg, f["kerelem_id"]])
                if kerelem:
                    self.allit(f["kerelem_id"], kerelem, munkas=munkas, _k=k)
            return _kifele(f)

    def futasok_lista(self, n: int = 20, *, kerelem_id: int | None = None) -> list[dict]:
        with self._k() as k:
            self._sema(k)
            if kerelem_id is not None:
                fs = k.execute("SELECT * FROM faber_futas WHERE kerelem_id = %s ORDER BY id DESC LIMIT %s",
                               [int(kerelem_id), int(n)]).fetchall()
            else:
                fs = k.execute("SELECT * FROM faber_futas ORDER BY id DESC LIMIT %s", [int(n)]).fetchall()
            return [_kifele(f) for f in fs]

    def honap_osszeg(self, most: datetime | None = None) -> dict:
        ho = honap(most)
        with self._k() as k:
            self._sema(k)
            h = k.execute("SELECT COALESCE(sum(koltseg_usd) FILTER (WHERE allapot <> 'fut'), 0) AS kolt, "
                          "COALESCE(sum(foglalt_usd) FILTER (WHERE allapot = 'fut'), 0) AS fogl, count(*) AS n "
                          "FROM faber_futas WHERE honap = %s", [ho]).fetchone()
        return {"honap": ho, "koltes": round(float(h["kolt"]), 2), "foglalt": round(float(h["fogl"]), 2),
                "futasok": int(h["n"])}

    def eletjel(self, munkas: str, info: dict | None = None) -> None:
        if munkas not in MUNKASOK:
            raise SorHiba(f"ismeretlen munkás: {munkas}")
        pgtar.PgKv(self.dsn).ir(f"faber_eletjel:{munkas}",
                                {"ido": datetime.now(timezone.utc).isoformat(), "info": dict(info or {})})

    def eletjel_olvas(self) -> dict:
        kv = pgtar.PgKv(self.dsn)
        return {m: v for m in MUNKASOK if (v := kv.olvas(f"faber_eletjel:{m}")) is not None}


# ══ A FOLYAMAT SORA ══════════════════════════════════════════════════════

_MEM = MemSor()


def sor():
    """A folyamat sora: Postgres, ha van (`pgtar.van()`); különben memória (újraindulásig él — `pg()` hamis)."""
    return PgSor() if pgtar.van() else _MEM


def pg() -> bool:
    return pgtar.van()


#: ennyi percnél régebbi életjel → a munkás nem él (a gépi Faber 10 mp-enként, a felhős percenként jelez)
ELETJEL_PERC = 5


def osszkep(s=None, *, most: datetime | None = None) -> dict:
    """A kabin Faber-lapja: hol fut Faber (műhelyenként a gazda és az élő munkások), mennyit költött (a hónap), és mi
    vár (jóváhagyásra, a sorban, dolgozik). Hibánál kimondott hiba, nem üres kép."""
    s = s or sor()
    most = most or datetime.now(timezone.utc)
    jelek = s.eletjel_olvas()
    munkasok = {}
    for m in MUNKASOK:
        j = jelek.get(m)
        ido = _ido(j["ido"]) if j else None
        munkasok[m] = {"utolso": ido.isoformat() if ido else None,
                       "el": bool(ido and most - ido < timedelta(minutes=ELETJEL_PERC)),
                       "info": (j or {}).get("info") or {}}
    nyitott = s.lista(60, allapotok=NYITOTT)
    ho = s.honap_osszeg(most)
    muhelyek = sorted(set(["bridge", "echolot", "statdata", "studio", "memoria-rag"]) | set(felho_muhelyek())
                      | set(arnyek_muhelyek()))
    return {
        "pg": pg(),
        "muhelyek": [{"repo": r, "gazda": gazda(r), "arnyek": r in arnyek_muhelyek()} for r in muhelyek],
        "munkasok": munkasok,
        "honap": {**ho, "keret": keret_havi_usd(), "kerelem_keret": keret_kerelem_usd(),
                  "marad": round(max(0.0, keret_havi_usd() - ho["koltes"] - ho["foglalt"]), 2)},
        "var": {a: [_rovid(x) for x in nyitott if x["allapot"] == a] for a in NYITOTT},
        "futasok": [_rovid_futas(f) for f in s.futasok_lista(10)],
    }


def _rovid(x: dict) -> dict:
    return {"id": x["id"], "repo": x["repo"], "gazda": x["gazda"], "allapot": x["allapot"], "forras": x.get("forras"),
            "kivansag": (x.get("kivansag") or "")[:160], "letrehozva": x.get("letrehozva"),
            "pr_szam": x.get("pr_szam"), "koltseg_usd": x.get("koltseg_usd")}


def _rovid_futas(f: dict) -> dict:
    perc = None
    if f.get("vege") and f.get("kezdet"):
        perc = round((_ido(f["vege"]) - _ido(f["kezdet"])).total_seconds() / 60, 1)
    return {"id": f["id"], "kerelem_id": f["kerelem_id"], "munkas": f["munkas"], "arnyek": f["arnyek"],
            "allapot": f["allapot"], "koltseg_usd": f.get("koltseg_usd"), "foglalt_usd": f.get("foglalt_usd"),
            "perc": perc, "pr_szam": f.get("pr_szam"), "teszt_ok": f.get("teszt_ok"), "kezdet": f.get("kezdet")}


def osszevetes(s=None, n: int = 5) -> list[dict]:
    """Az árnyékfutás mérlege (3. lépés, „vesd össze öt kérelmen”): kérelmenként a gépi és a felhős futás — diff,
    teszt, költség, idő — egymás mellett. Ami hiányzik (pl. a gép még dolgozik), az None, nem nulla."""
    s = s or sor()
    arnyek = [f for f in s.futasok_lista(200) if f["arnyek"]][:n]
    out = []
    for f in arnyek:
        gepi = next((g for g in s.futasok_lista(20, kerelem_id=f["kerelem_id"]) if g["munkas"] == "gep"), None)
        out.append({"kerelem_id": f["kerelem_id"], "felho": _rovid_futas(f) | {"diffstat": f.get("diffstat"),
                                                                                 "jelek": f.get("jelek")},
                    "gep": (_rovid_futas(gepi) | {"diffstat": gepi.get("diffstat")}) if gepi else None})
    return out
