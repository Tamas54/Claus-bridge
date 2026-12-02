"""CSATORNAKÖZPONT (2026-11-29) — a Bridge bármelyik üzenőcsatornán elérhető; a válasz ott jön, ahol a kérdés.

HONNAN: az OpenJarvis (Stanford, Apache-2.0) 30 csatorna-illesztője változatlanul az `atvett/openjarvis/channels/`
alatt (Signal, WhatsApp, Discord, Slack, Matrix, Teams, e-mail, SMS, …). 12-02 (Hermes-átvétel „CSATORNÁK”): ahol a
Hermes Agent illesztője jobb (Signal, WhatsApp Cloud, SMS, e-mail, ntfy), az fut — az `atvett/hermes_agent/` alól, a
`csatorna_hermes.HermesCsatorna` vékony rétegén át. Ez a modul köti őket a Bridge agyához.

MIT AD
------
* `Kozpont.indit(nevek)` / `indit_async(nevek)` — a kért csatornák példányosítása a saját környezeti változóikból, és
  csatlakozás (az aszinkron illesztőké — `acsatlakozik` — csak az `indit_async`-ban). Amelyik nem csatlakozik, az
  KIMONDVA kimarad (`allapot()`), a többi megy.
* `Kozpont.bejovo(uzenet)` — EGY út minden bejövő üzenetnek, akár a csatorna saját figyelőszála hozza (Discord, Signal
  SSE, ntfy, e-mail), akár a Bridge webhook-útja (WhatsApp, SMS: a `server.py` útja hívja).
* `Kozpont.kuld(csatorna, cimzett, szoveg)` — kimenő üzenet (értesítés, jelentés), a csatorna hosszkorlátjára darabolva
  (a Hermes-illesztő maga darabol: `sajat_darabolas`).

A SZABÁLYOK (kódban)
--------------------
1. CSAK A GAZDA: csatornánként engedélylista (`CSATORNA_<NÉV>_ENGEDETT`, vesszővel; a feladó azonosítója, ahogy a
   csatorna adja; kis- és nagybetű nem számít). Aki nincs rajta, annak az üzenete nem jut el a modellhez, és választ sem
   kap. Üres lista = a csatorna bejövő iránya ZÁRVA (kimenő megy). Ez nem kényelmi beállítás: a Bridge a Kommandant
   levelét és naptárát kezeli.
2. EGYSZER: ugyanaz az üzenet (csatorna + üzenetazonosító) csak egyszer fut (a webhookok ismételnek). 12-02: a memória
   mellett a CSATORNA-NAPLÓ (`csatorna_naplo.py`, Postgres) is foglal — újraindulás és két példány mellett is egyszer.
3. VÁLASZ OTT, AHOL KÉRDEZTE (a Kommandant, 11-25): a válasz a bejövő üzenet beszélgetésébe megy, rá hivatkozva.
4. A KÖVETKEZŐ ÜZENET MINŐSÍT: a bejövő szöveg előbb az előző kör nyomára ír visszajelzést (`nyom`), utána fut.
5. Egy beszélgetésben egyszerre egy kör fut. 12-02 (Hermes `merge_pending_message_event`): a közben érkező üzenetek
   ÖSSZEVONVA, EGY következő körben futnak (`CSATORNA_OSSZEVONAS`, alap: be) — három gyors üzenet nem három kör.
6. KÜLDÉS CSAK ÉLESÍTVE (Opus-prompt 05, a Kommandant 11-29): a `kuldhet(csatorna)` horog dönt (a Bridge-ben:
   `bizalom.elesitve()` ÉS a csatorna saját kapcsolója). Ha a csatornán nem lehet válaszolni, a kör NEM fut (a
   Kommandant ne higgye, hogy a kérése végrehajtódott, miközben választ nem kap) — a szám az `allapot()`-ban látszik.
   Horog nélkül (teszt, önálló használat) a küldés szabad.
   KIVÉTEL (12-02, `gazda_jelzes.py`): a GAZDA-JELZÉS — tartalom nélküli, gépi sablonú jelzés a Kommandant SAJÁT
   jelzőcsatornájára (ma: ntfy, a `NTFY_TOPIC`-ra, `CSATORNA_NTFY_KULDES=1`) — élesített kapu nélkül is megy
   (`Kozpont.jelez`). A Kommandant, 11-29: „A bizalmi kaput még nem élesítjük.”; 12-02: „A csatornák közül valamit
   ki kéne próbálni.” A kapu a MÁSNAK menő küldést őrzi; a saját telefonjára menő jelzés olyan, mint a Telegram-
   értesítés neki. Minden más küldés (más címzett, más csatorna, a modell szövege) változatlanul a kapura vár.
   MÁSODIK KIVÉTEL (12-02, `gazda_jelzes.valasz_szabad`): a GAZDA-VÁLASZ — a kör válasza, TARTALOMMAL, a Kommandant
   saját, végpont-titkosított Signaljára a gépen át (`signal-gep`, `csatorna_signal_gep.py`). Csak ezen a csatornán,
   csak a gazdának (engedélylista), csak a kör válaszaként (`kuld_naplozva` és az újraküldés; a `kuld` NEM), és csak
   `CSATORNA_SIGNALGEP_KULDES=1`-gyel. Ilyenkor a kör élesítetlen kapuval is fut.
7. (12-02) BOT-HUROK-ŐR (a Hermes `bot_loop_guard.py`-ja szó szerint): a bot-feladó (`metadata["is_bot"]`, vagy a
   `CSATORNA_<NÉV>_BOTOK` listán) üzenete láncot nyit; legfeljebb 4 ugrás, ugyanaz a kérés kétszer nem, a válaszunkra
   adott válaszára nem felelünk, és 5 percenként legfeljebb 20 — két bot nem pingpongozhat (`CSATORNA_BOTHUROK=0`: ki).
8. (12-02) KÉZBESÍTÉS-NAPLÓ: a válasz kötelezettségként kerül a naplóba a küldés ELŐTT; a kézbesített válasz soha nem
   megy ki kétszer, a bukott a Hermes ütemén újra (`ujrakuld`), jelöléssel, ha már megjöhetett.
9. (12-02) SZEMÉLYES TARTALOM CSAK CLAUDE-HOZ: a `metadata["szemelyes"]` jelű üzenet (a levél, a csatolt irat) és a
   `SZEMELYES_CSATORNAK` (alap: e-mail) minden üzenete a `llm_kapu.SZEMELYES_JEL`-lel megy a körbe. A Kommandant saját
   Signalja (`signal-gep`) MINDIG személyes (`MINDIG_SZEMELYES`): a beállítás nem veheti ki.
10. (12-02) BEJÖVŐ-JELÖLŐ HOROG (`bejovo_jelolo`): a prompt-injekció jelölése (a h4 csomagé) az egyesítéskor ide köt;
    a horog hibája a kört nem állítja meg.
11. (12-02) CSAK KIMENŐ CSATORNA (`CSAK_KIMENO`, ma: ntfy): az ntfy-témán bárki írhat, aki ismeri — az onnan jövő
    üzenet ezért NEM a Kommandant parancsa. Engedélylistától függetlenül eldobjuk, a modellhez nem jut (a bejövő
    figyelő el sem indul: `csatorna_hermes` ntfy-alosztálya).

BEKÖTÉS (05): `sajat_nyom=False`, ha az asszisztens maga nyit kört (a Bridge `_kommandant_kor`-ja: a jel és a nyom
ott készül — két kör ne legyen egy üzenetből); `hang_atiro`: a hangüzenet szövege (a `hang.py` átírója), csak az
engedélylista és az ismétlés-szűrő UTÁN fut (idegen hangját nem írjuk át); `indit(..., osztalyok=…)`: a Bridge vékony
alosztályai az átvett illesztők fölé (az átvett kód változatlan marad).
"""
from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import os
import time
from collections import OrderedDict

import atvett  # noqa: F401 — ez teszi importálhatóvá az `openjarvis` csomagot
import csatorna_naplo
import nyom
from openjarvis.channels._stubs import BaseChannel, ChannelMessage, ChannelStatus
from openjarvis.core.registry import ChannelRegistry

logger = logging.getLogger("csatornak")

#: Csatornánkénti üzenethossz (karakter). Ami nincs itt: `ALAP_HOSSZ`.
HOSSZ = {"telegram": 4000, "discord": 1900, "whatsapp": 3900, "signal": 3900, "twilio": 1500, "sendblue": 1500,
         "slack": 3500, "matrix": 8000, "mastodon": 480, "twitter": 270, "irc": 400, "twitch": 480, "ntfy": 4000,
         "signal-gep": 4000}
ALAP_HOSSZ = 3500
LATOTT_MAX = 2000
UJRAKULDO_PERC = 1.0
IGEN = ("1", "be", "igen", "true", "on", "yes")
NEM = ("0", "ki", "nem", "false", "off", "no")
#: Ezeken a bejövő irány ZÁRVA, az engedélylistától függetlenül (11. szabály): az ntfy-témára bárki írhat, aki ismeri.
CSAK_KIMENO = frozenset({"ntfy"})
#: Ezek minden üzenete személyes (csak Claude kaphatja), a `SZEMELYES_CSATORNAK`-tól függetlenül (9. szabály).
MINDIG_SZEMELYES = frozenset({"signal-gep"})


def modul_nev(csatorna: str) -> str:
    """A regisztrált név → a fájl neve. A legtöbb `<név>.py`, néhány `<név>_channel.py`."""
    for jelolt in (csatorna, f"{csatorna}_channel", {"twilio": "twilio_sms"}.get(csatorna, "")):
        if jelolt and os.path.isfile(os.path.join(os.path.dirname(atvett.__file__), "openjarvis", "channels", f"{jelolt}.py")):
            return f"openjarvis.channels.{jelolt}"
    raise KeyError(f"nincs ilyen csatorna-illesztő: {csatorna}")


def _lista(valtozo: str) -> set[str]:
    nyers = os.environ.get(valtozo) or ""
    return {s.strip() for s in nyers.split(",") if s.strip()}


def env_nev(csatorna: str) -> str:
    """A csatorna neve a környezeti változóban: nagybetűvel, kötőjel nélkül (`signal-gep` → `SIGNALGEP`)."""
    return (csatorna or "").upper().replace("-", "")


def engedett(csatorna: str) -> set[str]:
    return _lista(f"CSATORNA_{env_nev(csatorna)}_ENGEDETT")


def engedett_e(felado: str, csatorna: str) -> bool:
    """A feladó az engedélylistán van-e (kis- és nagybetű nem számít: e-mail-cím, ntfy-téma)."""
    f = str(felado or "").strip().lower()
    return bool(f) and f in {e.lower() for e in engedett(csatorna)}


def botok(csatorna: str) -> set[str]:
    """`CSATORNA_<NÉV>_BOTOK`: az engedett feladók közül azok, akik botok (a Hermes `bot_users`-e)."""
    return {b.lower() for b in _lista(f"CSATORNA_{env_nev(csatorna)}_BOTOK")}


def _kapcsolo(nev: str, alap: bool) -> bool:
    v = (os.environ.get(nev) or "").strip().lower()
    return True if v in IGEN else False if v in NEM else alap


def darabol(szoveg: str, hossz: int) -> list[str]:
    """Bekezdés-, sor-, végül szóhatáron vág; üres darab nincs."""
    szoveg = (szoveg or "").strip()
    ki: list[str] = []
    while len(szoveg) > hossz:
        vag = max(szoveg.rfind("\n\n", 0, hossz), szoveg.rfind("\n", 0, hossz))
        if vag < hossz // 2:
            vag = szoveg.rfind(" ", 0, hossz)
        if vag < hossz // 2:
            vag = hossz
        ki.append(szoveg[:vag].rstrip())
        szoveg = szoveg[vag:].lstrip()
    return ki + ([szoveg] if szoveg else [])


# ── bot-hurok-őr (a Hermes `gateway/bot_loop_guard.py`-ja, a beállítás környezeti változóból) ──

def _szam(nev: str, alap: float) -> float:
    try:
        v = float(os.environ.get(nev) or alap)
        return v if v > 0 else alap
    except ValueError:
        return alap


def bothurok_beallitas():
    from atvett.hermes_agent.gateway.bot_loop_guard import BotLoopGuardSettings
    return BotLoopGuardSettings(
        enabled=_kapcsolo("CSATORNA_BOTHUROK", True),
        max_events=int(_szam("CSATORNA_BOTHUROK_MAX_UZENET", 20)),
        window_seconds=_szam("CSATORNA_BOTHUROK_ABLAK_MP", 300.0),
        cooldown_seconds=_szam("CSATORNA_BOTHUROK_SZUNET_MP", 600.0),
        max_hops=int(_szam("CSATORNA_BOTHUROK_MAX_UGRAS", 4)),
        bot_replies_expect_reply=False)


def uj_bothurok_or():
    from atvett.hermes_agent.gateway.bot_loop_guard import BotLoopGuard
    return BotLoopGuard(settings=bothurok_beallitas, clock=time.monotonic)


# ── bejövő-jelölő horog (a prompt-injekció jelölése a h4 csomagé; az egyesítéskor köt ide) ──

_JELOLO = None


def bejovo_jelolo(fn) -> None:
    """`fn(szoveg, *, csatorna, felado, metadata) -> szoveg`: a bejövő szöveg jelölése a modell előtt. `None`: ki."""
    global _JELOLO
    _JELOLO = fn


def _szemelyes_csatornak() -> set[str]:
    nyers = os.environ.get("SZEMELYES_CSATORNAK")
    alap = {"email"} if nyers is None else {s.strip().lower() for s in nyers.split(",") if s.strip()}
    return alap | MINDIG_SZEMELYES


async def _horog(fn, *args) -> None:
    """Az illesztő horga (gépelés-jelzés, reakció): a hibája a kört nem állítja meg."""
    if fn is None:
        return
    try:
        r = fn(*args)
        if inspect.isawaitable(r):
            await r
    except Exception as e:  # noqa: BLE001
        logger.debug("csatornak: horog-hiba: %s", e)


class Kozpont:
    """`asszisztens`: async (szoveg, beszelgetes, csatorna) → válasz szövege. Ez a Bridge agya (a Feldwebel köre)."""

    def __init__(self, asszisztens, *, nyomtar=None, cel: str = "feldwebel", kuldhet=None, sajat_nyom: bool = True,
                 hang_atiro=None, naplo=None, jelolo=None, bothurok=None, osszevonas: bool | None = None):
        self.asszisztens = asszisztens
        self.nyomtar = nyomtar
        self.cel = cel
        self.kuldhet = kuldhet
        self.sajat_nyom = sajat_nyom
        self.hang_atiro = hang_atiro
        self.naplo = naplo if naplo is not None else csatorna_naplo.naplo()
        self.jelolo = jelolo
        self.bothurok = bothurok if bothurok is not None else uj_bothurok_or()
        self.osszevonas = _kapcsolo("CSATORNA_OSSZEVONAS", True) if osszevonas is None else osszevonas
        self.csatornak: dict[str, BaseChannel] = {}
        self.hibak: dict[str, str] = {}
        self._latott: OrderedDict[tuple[str, str], bool] = OrderedDict()
        self._zarak: dict[str, asyncio.Lock] = {}
        self._varo: dict[str, list[ChannelMessage]] = {}
        self._hurok: asyncio.AbstractEventLoop | None = None
        self._hatter: asyncio.Task | None = None
        self.eldobva = 0
        self.nem_eles = 0           # gazda üzenete, de a csatornán a küldés nincs élesítve: a kör nem futott
        self.korok = 0
        self.ismetelt = 0           # a napló szerint már futott (másik példány, újraindulás előtti webhook)
        self.osszevonva = 0         # foglalt beszélgetésbe érkezett: a következő, összevont körben fut
        self.bot_megallitva = 0     # a bot-hurok-őr megállította
        self.mar_kezbesitett = 0    # a napló szerint ez a válasz már kiment: nem küldtük újra
        self.ujrakuldve = 0
        self.jelzesek = 0           # kiment gazda-jelzés (a kapu kivétele: `jelez`)

    def kuldes_szabad(self, csatorna: str) -> bool:
        if self.kuldhet is None:
            return True
        try:
            return bool(self.kuldhet(csatorna))
        except Exception as e:  # noqa: BLE001 — a kapcsoló hibája: zárva
            logger.warning("csatornak: a %s küldési kapcsolója hibás (%s) — zárva", csatorna, e)
            return False

    def valasz_szabad(self, csatorna: str, cimzett: str) -> bool:
        """GAZDA-VÁLASZ (6. szabály, második kivétel): a kör válasza a gazdának a saját, végpont-titkosított
        csatornáján élesítetlen kapuval is mehet (`gazda_jelzes.valasz_szabad`). A hibája: zárva."""
        try:
            return bool(__import__("gazda_jelzes").valasz_szabad(csatorna, cimzett, kor_valasz=True)[0])
        except Exception as e:  # noqa: BLE001
            logger.warning("csatornak: a gazda-válasz szabálya nem értékelhető (%s) — zárva", type(e).__name__)
            return False

    # ── indítás ──
    def _letrehoz(self, nev: str, osztalyok: dict | None, peldany_kw: dict) -> BaseChannel:
        if (osztalyok or {}).get(nev) is not None:
            cs = osztalyok[nev](**(peldany_kw.get(nev) or {}))
        else:
            if not ChannelRegistry.contains(nev):
                importlib.import_module(modul_nev(nev))
            cs = ChannelRegistry.create(nev, **(peldany_kw.get(nev) or {}))
        self.felvesz(nev, cs)
        return cs

    def _kimarad(self, nev: str, e: Exception) -> None:
        self.csatornak.pop(nev, None)
        self.hibak[nev] = f"{type(e).__name__}: {e}"[:300]
        logger.warning("csatornak: a %s nem indult: %s", nev, self.hibak[nev])

    def indit(self, nevek, osztalyok: dict | None = None, **peldany_kw) -> dict:
        """A csatornák példányosítása és csatlakoztatása. `peldany_kw`: név → konstruktor-paraméterek (teszthez, vagy
        ha a beállítás nem környezeti változóból jön); `osztalyok`: név → a Bridge alosztálya az átvett illesztő helyett.
        Aszinkron környezetből hívd: a figyelőszálak ide adnak vissza. Az aszinkron illesztőkhöz: `indit_async`."""
        try:
            self._hurok = asyncio.get_running_loop()
        except RuntimeError:
            self._hurok = None
        for nev in nevek:
            try:
                cs = self._letrehoz(nev, osztalyok, peldany_kw)
                if getattr(cs, "acsatlakozik", None) is not None:
                    raise RuntimeError("aszinkron illesztő: az indit_async indítja")
                cs.connect()
                if cs.status() == ChannelStatus.ERROR:
                    raise RuntimeError("a csatorna hibát jelez (hiányzó beállítás?)")
            except Exception as e:
                self._kimarad(nev, e)
        return self.allapot()

    async def indit_async(self, nevek, osztalyok: dict | None = None, *, hatter: bool = False, **peldany_kw) -> dict:
        """Mint az `indit`, de az aszinkron (Hermes-) illesztőket is csatlakoztatja; `hatter`: az újraküldő és a
        média-takarító percenkénti köre (a Bridge-ben be; a tesztek maguk hívják az `ujrakuld`-ot)."""
        self._hurok = asyncio.get_running_loop()
        for nev in nevek:
            try:
                cs = self._letrehoz(nev, osztalyok, peldany_kw)
                acs = getattr(cs, "acsatlakozik", None)
                if acs is not None:
                    if not await acs():
                        raise RuntimeError(getattr(cs, "hiba_ok", "") or "a csatorna nem csatlakozott")
                else:
                    cs.connect()
                if cs.status() == ChannelStatus.ERROR:
                    raise RuntimeError(getattr(cs, "hiba_ok", "") or "a csatorna hibát jelez (hiányzó beállítás?)")
            except Exception as e:
                self._kimarad(nev, e)
        if hatter and self.csatornak and self._hatter is None:
            self._hatter = asyncio.get_running_loop().create_task(self._hatterkor())
        return self.allapot()

    def felvesz(self, nev: str, cs: BaseChannel) -> None:
        self.csatornak[nev] = cs
        self.hibak.pop(nev, None)
        cs.on_message(lambda m, _nev=nev: self._szalrol(_nev, m))

    def leallit(self) -> None:
        if self._hatter is not None:
            self._hatter.cancel()
            self._hatter = None
        for nev, cs in list(self.csatornak.items()):
            try:
                cs.disconnect()
            except Exception as e:
                logger.warning("csatornak: a %s leállítása: %s", nev, e)
        self.csatornak.clear()

    def allapot(self) -> dict:
        return {"elo": {n: (c.status().value,
                            "bejövő ZÁRVA (csak kimenő)" if n in CSAK_KIMENO else
                            "bejövő nyitva" if engedett(n) else "bejövő ZÁRVA (nincs engedélylista)")
                        for n, c in self.csatornak.items()},
                "kimaradt": dict(self.hibak), "eldobott_uzenet": self.eldobva,
                "nem_eles_uzenet": self.nem_eles, "korok": self.korok, "ismetelt": self.ismetelt,
                "osszevonva": self.osszevonva, "bot_megallitva": self.bot_megallitva,
                "mar_kezbesitett": self.mar_kezbesitett, "ujrakuldve": self.ujrakuldve,
                "jelzesek": self.jelzesek, "naplo_tartos": bool(getattr(self.naplo, "tartos", False))}

    async def _hatterkor(self) -> None:
        from atvett.hermes_agent.gateway._kompat import media_takaritas
        kor = 0
        while True:
            await asyncio.sleep(UJRAKULDO_PERC * 60)
            kor += 1
            try:
                await self.ujrakuld()
                if kor % 60 == 0:
                    await asyncio.to_thread(media_takaritas)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 — a háttérkör hibája nem állítja meg a csatornákat
                logger.warning("csatornak: a háttérkör hibája: %s", e)

    # ── bejövő ──
    def _szalrol(self, nev: str, m: ChannelMessage):
        """A csatorna saját szálából: átadjuk a fő eseményhuroknak. Az illesztő a visszatérési értéket nem várja."""
        if not m.channel:
            m.channel = nev
        if self._hurok is not None and self._hurok.is_running():
            asyncio.run_coroutine_threadsafe(self.bejovo(m), self._hurok)
        else:
            logger.warning("csatornak: nincs futó eseményhurok, a %s üzenete elveszett", nev)
        return None

    async def bejovo_webhook(self, csatorna: str, felado: str, szoveg: str, *, uzenet_id: str = "",
                             beszelgetes: str = "", metadata: dict | None = None) -> str | None:
        """A Bridge webhook-útjai ezt hívják (a hitelesítést — aláírás, titkos token — az ÚT végzi el előtte).
        `metadata["hang"]`: a hangüzenet letöltője (a `hang_atiro` kapja meg, csak a gazda üzeneténél)."""
        return await self.bejovo(ChannelMessage(channel=csatorna, sender=felado, content=szoveg, message_id=uzenet_id,
                                                conversation_id=beszelgetes or felado, metadata=dict(metadata or {})))

    async def bejovo(self, m: ChannelMessage) -> str | None:
        """Egy bejövő üzenet útja. A válasz szövegét adja vissza (None, ha az üzenet nem futott, vagy egy már futó
        kör után, összevonva fut)."""
        csatorna, szoveg = m.channel, (m.content or "").strip()
        meta = m.metadata or {}
        hang = meta.get("hang")
        if (not szoveg and not hang) or csatorna not in self.csatornak:
            return None
        if csatorna in CSAK_KIMENO:             # 11. szabály: a témára bárki írhat — nem a Kommandant parancsa
            self.eldobva += 1
            logger.warning("csatornak: %s — csak kimenő csatorna, a bejövő üzenet eldobva", csatorna)
            return None
        if not engedett_e(m.sender, csatorna):
            self.eldobva += 1
            logger.warning("csatornak: %s — nem engedélyezett feladó, eldobva (az azonosító vége: …%s)", csatorna,
                           str(m.sender)[-4:])
            return None
        if m.message_id:
            kulcs = (csatorna, m.message_id)
            if kulcs in self._latott:
                return None
            self._latott[kulcs] = True
            while len(self._latott) > LATOTT_MAX:
                self._latott.popitem(last=False)
            try:
                if not await asyncio.to_thread(self.naplo.bejovo_foglal, csatorna, str(m.message_id)):
                    self.ismetelt += 1
                    logger.info("csatornak: %s — a napló szerint ez az üzenet már futott, kihagyva", csatorna)
                    return None
            except Exception as e:  # noqa: BLE001 — a napló hibája nem állítja meg a kört (a memória-szűrő él)
                logger.warning("csatornak: a bejövő napló nem írható (%s) — a memória-szűrő véd", type(e).__name__)
        cel_hely = m.conversation_id or m.sender
        if not self.kuldes_szabad(csatorna) and not self.valasz_szabad(csatorna, cel_hely):
            self.nem_eles += 1
            logger.warning("csatornak: %s — a gazda üzenete megjött, de a küldés nincs élesítve: a kör nem fut",
                           csatorna)
            return None
        beszelgetes = f"{csatorna}:{cel_hely}"
        bot = bool(meta.get("is_bot")) or str(m.sender).lower() in botok(csatorna)
        mehet, allas = self.bothurok.chain_admit(beszelgetes, str(m.sender), szoveg, is_bot=bot)
        if mehet and bot:
            mehet, allas = self.bothurok.admit(beszelgetes)
        if not mehet:
            self.bot_megallitva += 1
            logger.warning("csatornak: %s — a bot-hurok-őr megállította (%s)", csatorna, allas)
            return None
        zar = self._zarak.setdefault(beszelgetes, asyncio.Lock())
        if self.osszevonas and zar.locked():
            self._varo.setdefault(beszelgetes, []).append(m)
            self.osszevonva += 1
            return None
        async with zar:
            szoveg = await self._szovegge(m, szoveg, csatorna, cel_hely)
            valasz = await self._kor(szoveg, m, csatorna, cel_hely, beszelgetes, bot) if szoveg else None
            while self.osszevonas and self._varo.get(beszelgetes):
                varo = self._varo.pop(beszelgetes)
                reszek = [await self._szovegge(x, (x.content or "").strip(), csatorna, cel_hely) for x in varo]
                osszevont = "\n\n".join(r for r in reszek if r)
                if osszevont:
                    await self._kor(osszevont, varo[-1], csatorna, cel_hely, beszelgetes, bot)
            return valasz

    async def _szovegge(self, m: ChannelMessage, szoveg: str, csatorna: str, cel_hely: str) -> str:
        """A hangüzenet átírása (csak a gazdától — ide csak az engedélylista után jutunk). Hibánál kimondott válasz."""
        hang = (m.metadata or {}).get("hang")
        if szoveg or hang is None:
            return szoveg
        try:
            szoveg = ((await self.hang_atiro(m)) if self.hang_atiro else "") or ""
        except Exception as e:  # noqa: BLE001 — a hiba kimondva megy vissza, nem némaság
            logger.warning("csatornak: a %s hangüzenete nem íródott át: %s", csatorna, e)
            await self.kuld(csatorna, cel_hely, f"A hangüzenetet nem tudtam átírni: {str(e)[:200]}",
                            valasz_erre=m.message_id)
            return ""
        return szoveg.strip()

    def _elokeszit(self, szoveg: str, m: ChannelMessage, csatorna: str) -> str:
        """A modell elé: a jelölő horog (h4), és a személyes tartalom jele (csak Claude kaphatja)."""
        fn = self.jelolo or _JELOLO
        if fn is not None:
            try:
                r = fn(szoveg, csatorna=csatorna, felado=m.sender, metadata=dict(m.metadata or {}))
                if isinstance(r, str) and r.strip():
                    szoveg = r
            except Exception as e:  # noqa: BLE001 — a horog SOHA nem állítja meg a kört
                logger.warning("csatornak: a bejövő-jelölő horog hibája: %s", e)
        if (m.metadata or {}).get("szemelyes") or csatorna in _szemelyes_csatornak():
            import llm_kapu
            if llm_kapu.SZEMELYES_JEL not in szoveg:
                szoveg = f"{szoveg}\n\n{llm_kapu.SZEMELYES_JEL}"
        return szoveg

    async def _kor(self, szoveg: str, m: ChannelMessage, csatorna: str, cel_hely: str, beszelgetes: str,
                   bot: bool) -> str | None:
        meta = m.metadata or {}
        szoveg = self._elokeszit(szoveg, m, csatorna)
        await _horog(meta.get("kor_kezdet"))
        siker = False
        try:
            if not self.sajat_nyom:
                self.korok += 1
                try:
                    valasz = await self.asszisztens(szoveg, beszelgetes, csatorna)
                    siker = True
                except Exception as e:
                    logger.exception("csatornak: a kör hibával állt meg (%s)", beszelgetes)
                    valasz = f"Hiba történt, a kérés nem futott le: {type(e).__name__}."
            else:
                tar = self.nyomtar or nyom.nyomtar()
                try:        # a következő üzenet minősíti az előző kört
                    elozo = tar.utolso(beszelgetes)
                    jel = nyom.visszajelzes_szovegbol(szoveg, elozo.kerdes if elozo else "")
                    if jel is not None:
                        tar.visszajelez_utolso(beszelgetes, jel)
                except Exception as e:
                    logger.warning("csatornak: a visszajelzés nem íródott: %s", e)
                self.korok += 1
                with nyom.kor(self.cel, szoveg, beszelgetes=beszelgetes, tar=tar) as gy:
                    try:
                        valasz = await self.asszisztens(szoveg, beszelgetes, csatorna)
                        siker = True
                    except Exception as e:
                        logger.exception("csatornak: a kör hibával állt meg (%s)", beszelgetes)
                        valasz = f"Hiba történt, a kérés nem futott le: {type(e).__name__}."
                        gy.nyom.jelek["kivetel"] = type(e).__name__
                        gy.valasz = ""
                    else:
                        gy.valasz = valasz or ""
        finally:
            await _horog(meta.get("kor_vege"), siker)
        if valasz:
            ok = await self.kuld_naplozva(csatorna, cel_hely, valasz, valasz_erre=m.message_id or "",
                                          beszelgetes=beszelgetes)
            if ok and bot:
                self.bothurok.note_reply(beszelgetes, str(m.sender))
        return valasz

    # ── kimenő ──
    async def _kuld(self, csatorna: str, cimzett: str, szoveg: str, *, valasz_erre: str = "",
                    jelzes=None, kor_valasz: bool = False) -> tuple[bool, str]:
        cs = self.csatornak.get(csatorna)
        if cs is None:
            logger.warning("csatornak: a %s nem él, az üzenet nem ment el", csatorna)
            return False, "a csatorna nem él"
        meta = None
        if jelzes is not None:                  # gazda-jelzés: a szöveg és a kiegészítők a sablonból, nem a hívótól
            szoveg, meta = jelzes.szoveg(), jelzes.fejlecek()
        if not self.kuldes_szabad(csatorna) and not (
                jelzes is not None and __import__("gazda_jelzes").szabad(
                    csatorna, cimzett, jelzes, getattr(cs, "adapter", None))[0]) and not (
                kor_valasz and jelzes is None and self.valasz_szabad(csatorna, cimzett)):
            logger.warning("csatornak: a %s csatornán a küldés nincs élesítve — az üzenet nem ment el", csatorna)
            return False, "nincs élesítve"
        # 12-02 (OpenUI): a ```openui blokk helyett szöveges tartalék — nyers Lang nem megy ki (openui_bekotes.py); a
        # Hermes-illesztő saját darabolása ELŐTT, hogy mindkét úton (asend és darabolás) a tartalék menjen
        szoveg = __import__("openui_bekotes").tartalek(szoveg)
        asend = getattr(cs, "asend", None)
        if asend is not None and getattr(cs, "sajat_darabolas", False):
            try:            # a Hermes-illesztő maga formáz és darabol (pl. Signal: a stílusok a darabokon át)
                r = await (asend(cimzett, szoveg, conversation_id=valasz_erre) if meta is None else
                           asend(cimzett, szoveg, conversation_id=valasz_erre, metadata=meta))
            except Exception as e:  # noqa: BLE001
                logger.warning("csatornak: %s küldési hiba: %s", csatorna, e)
                return False, f"{type(e).__name__}: {e}"[:300]
            ok = bool(getattr(r, "success", r))
            return ok, "" if ok else str(getattr(r, "error", "") or "ismeretlen hiba")[:300]
        mind, hiba = True, ""
        for i, darab in enumerate(darabol(szoveg, HOSSZ.get(csatorna, ALAP_HOSSZ))):
            try:
                if asend is not None:
                    r = await asend(cimzett, darab, conversation_id=valasz_erre if i == 0 else "")
                    ok = bool(getattr(r, "success", r))
                    hiba = hiba or ("" if ok else str(getattr(r, "error", "") or ""))
                else:
                    ok = await asyncio.to_thread(cs.send, cimzett, darab, conversation_id=valasz_erre if i == 0 else "")
            except Exception as e:
                logger.warning("csatornak: %s küldési hiba: %s", csatorna, e)
                ok, hiba = False, hiba or f"{type(e).__name__}: {e}"[:300]
            mind = mind and bool(ok)
        return mind, "" if mind else (hiba or "a csatorna nem fogadta el")

    async def kuld(self, csatorna: str, cimzett: str, szoveg: str, *, valasz_erre: str = "") -> bool:
        """Kimenő üzenet. Igaz, ha MINDEN darab elment. A küldés a csatorna (blokkoló) kliensén megy, külön szálon;
        az aszinkron (Hermes-) illesztőn közvetlenül."""
        ok, _ = await self._kuld(csatorna, cimzett, szoveg, valasz_erre=valasz_erre)
        return ok

    async def jelez(self, csatorna: str, cimzett: str, jelzes) -> tuple[bool, str]:
        """GAZDA-JELZÉS (6. szabály, kivétel): tartalom nélküli, gépi sablonú jelzés a Kommandant saját
        jelzőcsatornájára. Élesített bizalmi kapu nélkül CSAK akkor megy, ha a `gazda_jelzes.szabad` mindhárom feltétele
        áll (saját jelzőcsatorna a kapcsolójával, a gazda a címzett, a szöveg a sablonból); különben a rendes kapu dönt.
        A szöveget a `jelzes` adja (szabad szöveg nem adható át). → (kiment-e, ok)."""
        try:
            ok, hiba = await self._kuld(csatorna, cimzett, "", jelzes=jelzes)
        except Exception as e:  # noqa: BLE001 — a jelzés hibája semmit nem állít meg
            ok, hiba = False, f"{type(e).__name__}: {e}"[:300]
        if ok:
            self.jelzesek += 1
        else:
            logger.warning("csatornak: a gazda-jelzés nem ment ki (%s): %s", csatorna, hiba)
        return ok, hiba

    async def kuld_naplozva(self, csatorna: str, cimzett: str, szoveg: str, *, valasz_erre: str,
                            beszelgetes: str) -> bool:
        """A válasz a kézbesítés-naplón át: felvétel a küldés ELŐTT, a kézbesített nem megy ki kétszer, a bukott
        újrapróbára marad. A napló hibája a küldést nem állítja meg."""
        if csatorna not in self.csatornak or not (self.kuldes_szabad(csatorna)
                                                  or self.valasz_szabad(csatorna, cimzett)):
            return await self.kuld(csatorna, cimzett, szoveg, valasz_erre=valasz_erre)
        kid, sor = csatorna_naplo.kot_id(beszelgetes, valasz_erre, szoveg), None
        try:
            sor = await asyncio.to_thread(self.naplo.felvesz, kid, beszelgetes=beszelgetes, csatorna=csatorna,
                                          cimzett=cimzett, valasz_erre=valasz_erre, szoveg=szoveg)
            if sor["allapot"] == "kezbesitve":
                self.mar_kezbesitett += 1
                logger.info("csatornak: %s — a napló szerint ez a válasz már kiment, nem küldjük újra", csatorna)
                return True
            if not await asyncio.to_thread(lambda: self.naplo.foglal_kuldesre(kid, sor["allapot"], sor["frissitve"],
                                                                              ujraproba=False)):
                logger.info("csatornak: %s — ezt a választ épp más küldi", csatorna)
                return True
        except Exception as e:  # noqa: BLE001
            logger.warning("csatornak: a kézbesítés-napló nem írható (%s) — a küldés megy", type(e).__name__)
            sor = None
        ok, hiba = await self._kuld(csatorna, cimzett, szoveg, valasz_erre=valasz_erre, kor_valasz=True)
        if sor is not None:
            try:
                if ok:
                    await asyncio.to_thread(self.naplo.kezbesitve, kid)
                else:
                    await asyncio.to_thread(self.naplo.bukott, kid, hiba)
            except Exception as e:  # noqa: BLE001
                logger.warning("csatornak: a kézbesítés-napló nem frissült (%s)", type(e).__name__)
        return ok

    async def ujrakuld(self, most: float | None = None) -> int:
        """A naplóban maradt, esedékes válaszok újraküldése (a Hermes ütemén). → a most kiment válaszok száma."""
        most = time.time() if most is None else most
        try:
            sorok = await asyncio.to_thread(self.naplo.nyitott_sorok, list(self.csatornak))
        except Exception as e:  # noqa: BLE001
            logger.warning("csatornak: a kézbesítés-napló nem olvasható (%s)", type(e).__name__)
            return 0
        kiment = 0
        for s in sorok:
            dontes = csatorna_naplo.esedekes_e(s, most)
            try:
                if dontes == "felad":
                    await asyncio.to_thread(self.naplo.feladva, s["kot_id"])
                    logger.warning("csatornak: %s — a válasz %d próba után feladva", s["csatorna"], s["probak"])
                    continue
                if dontes != "kuld" or s["csatorna"] not in self.csatornak or not (
                        self.kuldes_szabad(s["csatorna"]) or self.valasz_szabad(s["csatorna"], s["cimzett"])):
                    continue
                if not await asyncio.to_thread(self.naplo.foglal_kuldesre, s["kot_id"], s["allapot"], s["frissitve"]):
                    continue
                ok, hiba = await self._kuld(s["csatorna"], s["cimzett"], csatorna_naplo.jel(s) + s["szoveg"],
                                            valasz_erre=s["valasz_erre"], kor_valasz=True)
                if ok:
                    await asyncio.to_thread(self.naplo.kezbesitve, s["kot_id"])
                    kiment += 1
                else:
                    await asyncio.to_thread(self.naplo.bukott, s["kot_id"], hiba)
            except Exception as e:  # noqa: BLE001 — egy sor hibája a többit nem állítja meg
                logger.warning("csatornak: az újraküldés hibája (%s)", type(e).__name__)
        self.ujrakuldve += kiment
        return kiment
