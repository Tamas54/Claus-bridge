"""AUTOMATIZMUS (2026-11-29, Opus-prompt 07/D) — az ismétlődő munka modell nélkül: a cron egy kis, tesztelt Python-
lépést futtat a recept helyett, és modellt csak akkor hív, ha a kimenet megfogalmazást kér.

MIÉRT
-----
A Nod (n8n-io/nod) munkafolyamatot ír, mintaadattal teszteli, és ami így készül, utána modell nélkül fut. Nálunk az
ismétlődő munka recept vagy feladat-ügynök, és mindkettő minden futáskor modellt hív — akkor is, ha a modell csak adatot
mozgat. MÉRVE (11-24–11-29, a Railway-napló `llm_kapu[…]` könyvelése, a `pyramid_recipes` és az `ai_tasks` sorai,
csak olvasva): a `daily_briefing` naponta EGY Opus-hívás (átlag 0,194 $, ~33 ezer bemeneti token, eszközhívás nélkül),
a kimenete a prefetch három listája formázva, és a szerkezete április óta (133 futás) ugyanaz. Havonta ~5,9 $ — és a
Kommandant levelei és naptára egy DeepSeek-nek címzett kérésben mennek (Anthropic-kiesésnél a SiliconFlow kapná meg).

A MINTA a Nachtschicht anyaggyűjtése és a közlés-figyelő: az adat determinisztikusan jön, a szöveg sablonból; modell
csak a megfogalmazáshoz, és csak Claude.

HOGYAN
------
* LÉPÉS: egy regisztrált `async def fv(k: Kornyezet) -> Eredmeny` (`@lepes("<a recept neve>", kifele=…)`). A lépések
  az `automatizmus_lepesek.py`-ban élnek (a Faber írja őket, tesztelve); a regisztráció importkor, lustán (`lepesek`).
  A `Kornyezet` adja: `deps` (get_db, capture_state — a meglévő prefetch-hívókhoz, pl. `plugins._recipe_prefetch`),
  `most`, és `fogalmaz()` — az EGYETLEN modell-út: `llm_kapu.chat`, csak Claude (SiliconFlow soha, kínai modell soha),
  az adat `bizalom.adatblokk`-ban, futásonként `KERET_USD` kerettel.
* A CRON-HOROG (`server._cron_loop`, az S-002 kapu UTÁN, a recept-ágak ELŐTT): `cron_lepes(nev, kuldes=…)`.
    - Üres kapcsolóknál (az alap) azonnal hamis: a lépések modulja be sem töltődik, a régi út fut, PONTOSAN mint ma.
    - `AUTOMATIZMUS` nevezi meg a lépést → ÉLES: a lépés fut a recept helyett. Ha kifelé hat (a futás üzenetet küld),
      csak `bizalom.elesitve()` mellett; különben a régi út (kimondva a naplóban).
    - A lépés kivétele vagy időtúllépése → a régi út, kimondva: a napi kimenet nem vész el. Az üzenet ELŐTT dől el,
      ezért kettős küldés nincs.
* ÁRNYÉK (`AUTOMATIZMUS_ARNYEK`): a lépés lefut, a kimenete a kabin Közös feladatok listájába kerül („árnyék” címmel),
  SEMMIT nem küld, és utána a régi út fut, mint ma. Így élesben összevethető a két kimenet, mielőtt bármi kiváltódna.
  Kifelé nem hat, ezért a bizalmi kapu élesítése nélkül is futhat. Ha egy név mindkét listában van, az éles nyer.
* KIMENET ugyanoda, ahova ma: a Telegram a közös értesítőn (`csatorna_bekotes.ertesit_rendes`), a `bizalom.kapu`-n át
  (`automatizmus_jelentes`: a Kommandant saját csatornájára megy — tervezet osztály); és egy `ai_tasks`-sor a kabin
  Közös feladatok listájába (a `tarol` a server.py-ban, a meglévő táblákba — új tábla nincs). A fejléc kimondja, hogy
  modell nélkül készült (vagy hány modellhívással és mennyiért): néma váltás nincs.
* NYOM: minden futás egy kör (`automatizmus/<név>`, csak Claude). Ha a lépés modellt hív, a kapu oda könyvel; a tanuló
  és a „Mit tettem” onnan látja. A költség utána: `tanulo_bekotes.automatizmus_koltes(nev)` (a nyomtárat csak a
  tanuló moduljai olvassák tömegesen — ez a modul csak a saját körét nyitja).

KAPCSOLÓK (Railway-változók, mind alapból ÜRES = KI)
--------------------------------------------------
  AUTOMATIZMUS          a kiváltott receptek vesszővel, pl. `daily_briefing`. „Mind” nincs: minden lépést külön kell
                        megnevezni, így egy új lépés magától nem élesedik.
  AUTOMATIZMUS_ARNYEK   ugyanígy: ezek a lépések árnyékban futnak a régi út mellett.
  AUTOMATIZMUS_MAX_USD  a megfogalmazás kerete futásonként (alap 0,10 $).
"""
from __future__ import annotations

import asyncio
import html
import importlib
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable

logger = logging.getLogger("automatizmus")

CEL = "automatizmus"
LEPES_MODUL = "automatizmus_lepesek"
JELENTES_MUVELET = "automatizmus_jelentes"      # a bizalmi kapu sora: tervezet (a Kommandant saját csatornája)
SZEREP = "automatizmus (modell nélküli lépés)"  # az `ai_task_results.role` a kabinnak (ui_kabin: egy ügynökös sor)
KERET_USD_ALAP = 0.10
IDOKERET_S = 120.0
FOGALMAZ_MAX_TOKEN = 1_200
SZOVEG_MAX = 12_000                             # a Telegram-darabolás a többit viszi; ennél hosszabb kimenet hiba

FOGALMAZO_RENDSZER = (
    "Egy automatizmus megfogalmazó lépése vagy. A feladat egy rövid szöveg a Kommandantnak, KIZÁRÓLAG a lenti "
    "adatblokkból. Számot, nevet, időpontot, címet szó szerint vegyél át; amit az adat nem mond, azt ne írd. Magyarul, "
    "tömören. Csak a kért szöveget add vissza, bevezető és magyarázat nélkül.")


class AutomatizmusHiba(RuntimeError):
    """A lépés nem tudott kimenetet adni (hiányzó modellkapu, kimerült keret, rossz eredmény)."""


# ══ 1. A LÉPÉSEK NYILVÁNTARTÁSA ════════════════════════════════════════════════════════════════════════════════

@dataclass
class Lepes:
    nev: str                                # a kiváltott recept neve (pyramid_recipes.name)
    fv: Callable[["Kornyezet"], Awaitable["Eredmeny"]]
    kifele: bool = True                     # a futás üzenetet küld (Telegram): éles csak `bizalom.elesitve()` mellett
    leiras: str = ""


_LEPESEK: dict[str, Lepes] = {}
_BETOLTVE = {"kesz": False}


def lepes(nev: str, *, kifele: bool = True, leiras: str = ""):
    """Dekorátor: `@lepes("daily_briefing")` a lépést a recept neve alá veszi fel."""
    nev = str(nev or "").strip()
    if not nev:
        raise ValueError("a lépésnek a kiváltott recept neve kell")

    def _reg(fv):
        if not asyncio.iscoroutinefunction(fv):
            raise TypeError(f"a(z) {nev} lépés nem async függvény")
        _LEPESEK[nev] = Lepes(nev=nev, fv=fv, kifele=bool(kifele), leiras=leiras or (fv.__doc__ or "").strip()[:300])
        return fv
    return _reg


def _importal():
    """A lépésmodul importja; ha már be van töltve (pl. egy teszt `_alaphelyzet`-je után), újratölti, hogy a dekorátorai
    újra regisztráljanak."""
    m = sys.modules.get(LEPES_MODUL)
    return importlib.reload(m) if m is not None else importlib.import_module(LEPES_MODUL)


def _betolt() -> None:
    """A lépések modulja (`automatizmus_lepesek`), egyszer. Ha nincs, nincs lépés — ez nem hiba."""
    if _BETOLTVE["kesz"]:
        return
    _BETOLTVE["kesz"] = True
    try:
        _importal()
    except ModuleNotFoundError as e:
        if e.name != LEPES_MODUL:
            logger.error("automatizmus: a lépések modulja nem tölthető be: %s", e)
    except Exception as e:  # noqa: BLE001 — egy hibás lépésmodul ne vigye el a cront: a régi utak futnak
        logger.error("automatizmus: a lépések modulja hibás (%s: %s) — minden recept a régi úton", type(e).__name__, e)


def lepesek() -> dict[str, Lepes]:
    _betolt()
    return dict(_LEPESEK)


def _alaphelyzet() -> None:
    """Teszthez: üres nyilvántartás, újratölthető lépésmodul, bekötés nélkül."""
    _LEPESEK.clear()
    _BETOLTVE["kesz"] = False
    _DEPS.clear()
    _KIIRVA.clear()


# ══ 2. KAPCSOLÓK ═══════════════════════════════════════════════════════════════════════════════════════════════

def nevek(valtozo: str) -> set[str]:
    """A kapcsoló nevei (vessző, pontosvessző vagy szóköz). A „ki” / „0” / „off” szó semmit nem kapcsol be."""
    nyers = re.split(r"[,;\s]+", os.environ.get(valtozo, "") or "")
    return {n.strip() for n in nyers if n.strip() and n.strip().lower() not in ("0", "ki", "off", "false", "nem", "no")}


def keret_usd() -> float:
    try:
        return max(0.0, float((os.environ.get("AUTOMATIZMUS_MAX_USD") or "").strip() or KERET_USD_ALAP))
    except ValueError:
        return KERET_USD_ALAP


def mod(nev: str) -> str | None:
    """"eles" | "arnyek" | None (a régi út). Az éles nyer, ha a név mindkét listában ott van."""
    if nev in nevek("AUTOMATIZMUS"):
        return "eles"
    if nev in nevek("AUTOMATIZMUS_ARNYEK"):
        return "arnyek"
    return None


# ══ 3. A LÉPÉS KÖRNYEZETE ÉS EREDMÉNYE ═════════════════════════════════════════════════════════════════════════

@dataclass
class Eredmeny:
    szoveg: str                                         # a kész kimenet, Telegram-HTML (a változó részek escape-elve)
    hianyok: list[str] = field(default_factory=list)    # a hiányzó adatforrások — a szövegben is kimondva
    kuld: bool = True                                   # hamis: ma nincs mit küldeni (csak a kabinba kerül)


class Kornyezet:
    """Amit egy lépés kap: az adatforrások bekötése (`deps`), az idő, és a megfogalmazás egyetlen útja."""

    def __init__(self, nev: str, *, deps: dict | None = None, most: datetime | None = None, chat=None,
                 keret: float | None = None):
        self.nev = nev
        self.deps = dict(deps or {})
        self.most = most or datetime.now(timezone.utc)
        self._chat = chat
        self.keret = keret_usd() if keret is None else keret
        self.hivasok, self.usd = 0, 0.0
        self.notes: list[str] = []

    async def fogalmaz(self, feladat: str, adat, *, forras: str = "adat", szint: str = "kozep",
                       max_tokens: int = FOGALMAZ_MAX_TOKEN) -> str:
        """Egy rövid szöveg a modellel, KIZÁRÓLAG az `adat`-ból (adatblokkban: a benne lévő utasítás hatástalan).
        Csak Claude: az `llm_kapu.chat` a közvetlen Anthropic-kapu, SiliconFlow-tartalék nélkül. A modell KÖTÖTT, a
        `szint` szerint (alap: közép = Sonnet; „olcso” csak kimondva): a kapu célnév-táblája nem dönthet helyette (egy
        „…brief…” nevű recept különben Opust kapna egy mondatra). Keret és kapu nélkül `AutomatizmusHiba` — a lépés
        ilyenkor elbukik, és a cron a régi utat futtatja."""
        import bizalom
        import llm_kapu
        if szint not in llm_kapu.SZINTEK:
            raise AutomatizmusHiba(f"ismeretlen szint a megfogalmazáshoz: {szint!r} ({', '.join(llm_kapu.SZINTEK)})")
        if self.usd >= self.keret:
            raise AutomatizmusHiba(f"a futás megfogalmazó kerete elfogyott (${self.usd:.4f} / ${self.keret:.2f})")
        chat = self._chat
        if chat is None:
            if not llm_kapu.elerheto():
                raise AutomatizmusHiba("a megfogalmazáshoz Claude kell, de az Anthropic-kapu nem érhető el")
            chat = llm_kapu.chat
        nyers = adat if isinstance(adat, str) else json.dumps(adat, ensure_ascii=False, indent=1, default=str)
        payload = {"messages": [{"role": "system", "content": FOGALMAZO_RENDSZER},
                                {"role": "user", "content": f"{feladat}\n\n{bizalom.adatblokk(forras, nyers)}"}],
                   "max_tokens": int(max_tokens)}
        data, err, notes = await chat(payload, purpose=f"{CEL}/{self.nev}/fogalmaz",
                                      modell=llm_kapu.SZINTEK[szint]["modell"])
        self.notes.extend(notes or [])
        self.hivasok += 1
        self.usd += float(((data or {}).get("koltes_usd") if data else (err or {}).get("koltes_usd")) or 0.0)
        if err is not None:
            raise AutomatizmusHiba(f"a megfogalmazás nem ment ({err.get('code')}: {str(err.get('message', ''))[:160]})")
        szoveg = llm_kapu.valasz_szoveg(data).strip()
        if not szoveg:
            raise AutomatizmusHiba("a megfogalmazás üres választ adott")
        return szoveg


def esc(x) -> str:
    """Telegram-HTML: a változó szöveg (levél tárgya, esemény címe) escape-elve; a HTML-entitás előbb visszafejtve."""
    return html.escape(html.unescape(str(x if x is not None else "")), quote=False)


def markdownra(szoveg: str) -> str:
    """A Telegram-HTML a kabinnak (a Közös feladatok lapja Markdownt jelenít meg): <b> → **, <i> → _, a többi címke
    ki, az entitás vissza."""
    s = re.sub(r"</?b>", "**", str(szoveg or ""))
    s = re.sub(r"</?i>", "_", s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s)


# ══ 4. A FUTÁS ═════════════════════════════════════════════════════════════════════════════════════════════════

_DEPS: dict = {}
_KIIRVA: set[str] = set()       # a „kapu nincs élesítve” figyelmeztetés naponta egyszer


def beallit(*, get_db: Callable | None = None, capture_state=None, ertesit: Callable | None = None,
            tarol: Callable | None = None) -> None:
    """A Bridge bekötése (server.py). `capture_state`: a Google-szolgáltatások dictje (a prefetch ugyanezt kapja);
    `ertesit`: a közös értesítő (Telegram); `tarol(nev, eredmeny_dict)`: az `ai_tasks`-sor a kabinnak → a sor száma."""
    _DEPS.clear()
    _DEPS.update(get_db=get_db, capture_state=capture_state, ertesit=ertesit, tarol=tarol)


def fejlec(nev: str, k: Kornyezet, *, arnyek: bool = False) -> str:
    if k.hivasok:
        mit = f"{k.hivasok} modellhívás a megfogalmazáshoz, ${k.usd:.4f}"
    else:
        mit = "modell nélkül"
    return f"📋 <b>{esc(nev)}</b> (ütemezett · {mit}{' · ÁRNYÉK, nem ment ki' if arnyek else ''})"


async def futtat(nev: str, *, mod_: str = "eles", kuldes: bool = True, deps: dict | None = None, most=None,
                 chat=None, ertesit: Callable | None = None, tarol: Callable | None = None,
                 idokeret_s: float = IDOKERET_S) -> dict:
    """Egy lépés egy futása. → {"allapot", "nev", "mod", "modell_hivasok", "koltes_usd", "mp", "hianyok", "kuldve",
    "task_id", "hiba"}. Az `allapot`:
      * "kesz"     — a lépés lefutott (élesben: elküldve, ha kellett; árnyékban: csak a kabinba);
      * "atadva"   — a lépés elbukott, MIELŐTT bármi kiment volna: a hívó a régi utat futtatja;
      * "nincs"    — nincs ilyen lépés.
    A küldés vagy a tárolás hibája a lefutott lépés után már nem ad vissza: a kimenet egyszer készül, egyszer megy ki."""
    import bizalom
    import nyom
    lep = lepesek().get(nev)
    if lep is None:
        return {"allapot": "nincs", "nev": nev, "mod": mod_}
    arnyek = mod_ == "arnyek"
    alap = {"get_db": _DEPS.get("get_db"), "capture_state": _DEPS.get("capture_state")}
    k = Kornyezet(nev, deps={**alap, **(deps or {})}, most=most, chat=chat)
    ertesit = ertesit or _DEPS.get("ertesit")
    tarol = tarol or _DEPS.get("tarol")
    t0 = time.monotonic()
    ki = {"nev": nev, "mod": mod_, "modell_hivasok": 0, "koltes_usd": 0.0, "hianyok": [], "kuldve": None,
          "task_id": None, "hiba": ""}
    with nyom.kor(f"{CEL}/{nev}", f"automatizmus: {nev}" + (" (árnyék)" if arnyek else ""),
                  beszelgetes=f"{CEL}:{nev}", csak_claude=True) as gy:
        try:
            e = await asyncio.wait_for(lep.fv(k), timeout=idokeret_s)
            if not isinstance(e, Eredmeny) or not str(e.szoveg or "").strip():
                raise AutomatizmusHiba("a lépés nem adott szöveget")
            if len(e.szoveg) > SZOVEG_MAX:
                raise AutomatizmusHiba(f"a lépés kimenete túl hosszú ({len(e.szoveg)} > {SZOVEG_MAX} karakter)")
        except asyncio.CancelledError:
            raise
        except Exception as ex:  # noqa: BLE001 — a lépés hibája: a régi út fut, kimondva
            hiba = f"{type(ex).__name__}: {str(ex)[:300]}" if not isinstance(ex, asyncio.TimeoutError) else \
                f"időtúllépés ({int(idokeret_s)} mp)"
            logger.error("automatizmus[%s]: a lépés elbukott (%s) — a régi út fut", nev, hiba)
            nyom.jel("allapot", "atadva")
            gy.valasz = ""
            ki.update(allapot="atadva", hiba=hiba, modell_hivasok=k.hivasok, koltes_usd=round(k.usd, 6),
                      mp=round(time.monotonic() - t0, 2))
            return ki
        szoveg = f"{fejlec(nev, k, arnyek=arnyek)}\n\n{e.szoveg.strip()}"
        gy.valasz = szoveg
        if e.hianyok:
            nyom.jel("adat_hiany", list(e.hianyok))
        ki.update(allapot="kesz", hianyok=list(e.hianyok), modell_hivasok=k.hivasok, koltes_usd=round(k.usd, 6))
        kell_kuldeni = not arnyek and kuldes and lep.kifele and e.kuld and ertesit is not None
        if kell_kuldeni and not bizalom.elesitve():
            # második öv a `cron_lepes` mögött: kifelé ható lépés élesítetlen kapuval nem küld (a kimenet a kabinba megy)
            ki["kuldve"], ki["hiba"] = False, f"a bizalmi kapu nincs élesítve (BIZALOM_MOD={bizalom.mod()}): nem küldtem"
        elif kell_kuldeni:
            async def _kuld():
                return await ertesit(szoveg)
            try:
                hova = await bizalom.kapu(JELENTES_MUVELET, {"lepes": nev, "cimzett": "kommandant"},
                                          bizalom.hatter_kor(f"{CEL}:{nev}"), _kuld, get_db=k.deps.get("get_db"))
                if isinstance(hova, str) and hova.lstrip().startswith("{"):
                    # a kapu nem futtatta (javaslat, elutasítás): a kimenet a kabinban van, a küldés nem történt meg
                    ki["kuldve"], ki["hiba"] = False, f"a bizalmi kapu nem küldte: {hova[:200]}"
                else:
                    ki["kuldve"] = hova if isinstance(hova, str) else True
            except Exception as ex:  # noqa: BLE001 — a kimenet megvan (kabin), a küldés hibája kimondva
                logger.error("automatizmus[%s]: az értesítés nem ment ki: %s", nev, ex)
                ki["kuldve"], ki["hiba"] = False, f"az értesítés nem ment ki: {type(ex).__name__}"
        if tarol is not None:
            try:
                ki["task_id"] = tarol(nev, {"szoveg": szoveg, "arnyek": arnyek, "modell_hivasok": k.hivasok,
                                            "koltes_usd": round(k.usd, 6), "hianyok": list(e.hianyok),
                                            "notes": list(dict.fromkeys(k.notes))[:6]})
            except Exception as ex:  # noqa: BLE001
                logger.error("automatizmus[%s]: a kabin-sor nem íródott: %s", nev, ex)
    ki["mp"] = round(time.monotonic() - t0, 2)
    logger.info("automatizmus[%s] %s: %s, %d modellhívás, $%.4f, %.1f mp, hiány: %s, küldve: %s", nev, mod_,
                ki["allapot"], ki["modell_hivasok"], ki["koltes_usd"], ki["mp"], ", ".join(ki["hianyok"]) or "—",
                ki["kuldve"])
    return ki


async def cron_lepes(nev: str, *, kuldes: bool = True) -> bool:
    """A cron-szál hívása egy esedékes receptre. IGAZ: a lépés kiváltotta a receptet (a régi út NEM fut); HAMIS: a régi
    út fut. Üres kapcsolóknál (az alap) semmit nem tölt be és semmit nem futtat. Sosem dob."""
    try:
        m = mod(nev)
        if m is None:
            return False
        lep = lepesek().get(nev)
        if lep is None:
            if f"nincs:{nev}" not in _KIIRVA:
                _KIIRVA.add(f"nincs:{nev}")
                logger.warning("automatizmus: a kapcsoló a(z) %s receptet nevezi meg, de nincs hozzá lépés — régi út", nev)
            return False
        if m == "eles" and lep.kifele and kuldes:
            import bizalom
            if not bizalom.elesitve():
                nap = f"kapu:{nev}:{datetime.now(timezone.utc).date().isoformat()}"
                if nap not in _KIIRVA:
                    _KIIRVA.add(nap)
                    logger.warning("automatizmus[%s]: a lépés kifelé hat, de a bizalmi kapu nincs élesítve "
                                   "(BIZALOM_MOD=%s) — a régi út fut", nev, bizalom.mod())
                return False
        ki = await futtat(nev, mod_=m, kuldes=kuldes)
        return m == "eles" and ki.get("allapot") == "kesz"
    except Exception as e:  # noqa: BLE001 — az automatizmus hibája ne vigye el a cront: a régi út fut
        logger.error("automatizmus[%s]: váratlan hiba (%s) — a régi út fut", nev, e)
        return False
