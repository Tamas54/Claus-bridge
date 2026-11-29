"""CSATORNAKÖZPONT (2026-11-29) — a Bridge bármelyik üzenőcsatornán elérhető; a válasz ott jön, ahol a kérdés.

HONNAN: az OpenJarvis (Stanford, Apache-2.0) 30 csatorna-illesztője változatlanul az `atvett/openjarvis/channels/`
alatt (Signal, WhatsApp, Discord, Slack, Matrix, Teams, e-mail, SMS, …). Ez a modul köti őket a Bridge agyához.

MIT AD
------
* `Kozpont.indit(nevek)` — a kért csatornák példányosítása a saját környezeti változóikból (pl. `SIGNAL_API_URL`,
  `WHATSAPP_ACCESS_TOKEN`, `DISCORD_BOT_TOKEN` — az illesztő fájlja mondja meg), és csatlakozás. Amelyik nem
  csatlakozik, az KIMONDVA kimarad (`allapot()`), a többi megy.
* `Kozpont.bejovo(uzenet)` — EGY út minden bejövő üzenetnek, akár a csatorna saját figyelőszála hozza (Discord),
  akár a Bridge webhook-útja (Signal, WhatsApp: a `server.py` útja hívja `bejovo_webhook`-kal).
* `Kozpont.kuld(csatorna, cimzett, szoveg)` — kimenő üzenet (értesítés, jelentés), a csatorna hosszkorlátjára darabolva.

A SZABÁLYOK (kódban)
--------------------
1. CSAK A GAZDA: csatornánként engedélylista (`CSATORNA_<NÉV>_ENGEDETT`, vesszővel; a feladó azonosítója, ahogy a
   csatorna adja). Aki nincs rajta, annak az üzenete nem jut el a modellhez, és választ sem kap. Üres lista = a
   csatorna bejövő iránya ZÁRVA (kimenő megy). Ez nem kényelmi beállítás: a Bridge a Kommandant levelét és
   naptárát kezeli.
2. EGYSZER: ugyanaz az üzenet (csatorna + üzenetazonosító) csak egyszer fut (a webhookok ismételnek).
3. VÁLASZ OTT, AHOL KÉRDEZTE (a Kommandant, 11-25): a válasz a bejövő üzenet beszélgetésébe megy, rá hivatkozva.
4. A KÖVETKEZŐ ÜZENET MINŐSÍT: a bejövő szöveg előbb az előző kör nyomára ír visszajelzést (`nyom`), utána fut.
5. Egy beszélgetésben egyszerre egy kör fut; a közben érkező üzenet sorban vár.
"""
from __future__ import annotations

import asyncio
import importlib
import logging
import os
from collections import OrderedDict

import atvett  # noqa: F401 — ez teszi importálhatóvá az `openjarvis` csomagot
import nyom
from openjarvis.channels._stubs import BaseChannel, ChannelMessage, ChannelStatus
from openjarvis.core.registry import ChannelRegistry

logger = logging.getLogger("csatornak")

#: Csatornánkénti üzenethossz (karakter). Ami nincs itt: `ALAP_HOSSZ`.
HOSSZ = {"telegram": 4000, "discord": 1900, "whatsapp": 3900, "signal": 3900, "twilio": 1500, "sendblue": 1500,
         "slack": 3500, "matrix": 8000, "mastodon": 480, "twitter": 270, "irc": 400, "twitch": 480}
ALAP_HOSSZ = 3500
LATOTT_MAX = 2000


def modul_nev(csatorna: str) -> str:
    """A regisztrált név → a fájl neve. A legtöbb `<név>.py`, néhány `<név>_channel.py`."""
    for jelolt in (csatorna, f"{csatorna}_channel", {"twilio": "twilio_sms"}.get(csatorna, "")):
        if jelolt and os.path.isfile(os.path.join(os.path.dirname(atvett.__file__), "openjarvis", "channels", f"{jelolt}.py")):
            return f"openjarvis.channels.{jelolt}"
    raise KeyError(f"nincs ilyen csatorna-illesztő: {csatorna}")


def engedett(csatorna: str) -> set[str]:
    nyers = os.environ.get(f"CSATORNA_{csatorna.upper()}_ENGEDETT") or ""
    return {s.strip() for s in nyers.split(",") if s.strip()}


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


class Kozpont:
    """`asszisztens`: async (szoveg, beszelgetes, csatorna) → válasz szövege. Ez a Bridge agya (a Feldwebel köre)."""

    def __init__(self, asszisztens, *, nyomtar=None, cel: str = "feldwebel"):
        self.asszisztens = asszisztens
        self.nyomtar = nyomtar
        self.cel = cel
        self.csatornak: dict[str, BaseChannel] = {}
        self.hibak: dict[str, str] = {}
        self._latott: OrderedDict[tuple[str, str], bool] = OrderedDict()
        self._zarak: dict[str, asyncio.Lock] = {}
        self._hurok: asyncio.AbstractEventLoop | None = None
        self.eldobva = 0

    # ── indítás ──
    def indit(self, nevek, **peldany_kw) -> dict:
        """A csatornák példányosítása és csatlakoztatása. `peldany_kw`: név → konstruktor-paraméterek (teszthez, vagy
        ha a beállítás nem környezeti változóból jön). Aszinkron környezetből hívd: a figyelőszálak ide adnak vissza."""
        try:
            self._hurok = asyncio.get_running_loop()
        except RuntimeError:
            self._hurok = None
        for nev in nevek:
            try:
                if not ChannelRegistry.contains(nev):
                    importlib.import_module(modul_nev(nev))
                cs = ChannelRegistry.create(nev, **(peldany_kw.get(nev) or {}))
                self.felvesz(nev, cs)
                cs.connect()
                if cs.status() == ChannelStatus.ERROR:
                    raise RuntimeError("a csatorna hibát jelez (hiányzó beállítás?)")
            except Exception as e:
                self.csatornak.pop(nev, None)
                self.hibak[nev] = f"{type(e).__name__}: {e}"[:300]
                logger.warning("csatornak: a %s nem indult: %s", nev, self.hibak[nev])
        return self.allapot()

    def felvesz(self, nev: str, cs: BaseChannel) -> None:
        self.csatornak[nev] = cs
        self.hibak.pop(nev, None)
        cs.on_message(lambda m, _nev=nev: self._szalrol(_nev, m))

    def leallit(self) -> None:
        for nev, cs in list(self.csatornak.items()):
            try:
                cs.disconnect()
            except Exception as e:
                logger.warning("csatornak: a %s leállítása: %s", nev, e)
        self.csatornak.clear()

    def allapot(self) -> dict:
        return {"elo": {n: (c.status().value,
                            "bejövő nyitva" if engedett(n) else "bejövő ZÁRVA (nincs engedélylista)")
                        for n, c in self.csatornak.items()},
                "kimaradt": dict(self.hibak), "eldobott_uzenet": self.eldobva}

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
                             beszelgetes: str = "") -> str | None:
        """A Bridge webhook-útjai ezt hívják (a hitelesítést — aláírás, titkos token — az ÚT végzi el előtte)."""
        return await self.bejovo(ChannelMessage(channel=csatorna, sender=felado, content=szoveg, message_id=uzenet_id,
                                                conversation_id=beszelgetes or felado))

    async def bejovo(self, m: ChannelMessage) -> str | None:
        """Egy bejövő üzenet útja. A válasz szövegét adja vissza (None, ha az üzenet nem futott)."""
        csatorna, szoveg = m.channel, (m.content or "").strip()
        if not szoveg or csatorna not in self.csatornak:
            return None
        if m.sender not in engedett(csatorna):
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
        cel_hely = m.conversation_id or m.sender
        beszelgetes = f"{csatorna}:{cel_hely}"
        async with self._zarak.setdefault(beszelgetes, asyncio.Lock()):
            tar = self.nyomtar or nyom.nyomtar()
            try:        # a következő üzenet minősíti az előző kört
                elozo = tar.utolso(beszelgetes)
                jel = nyom.visszajelzes_szovegbol(szoveg, elozo.kerdes if elozo else "")
                if jel is not None:
                    tar.visszajelez_utolso(beszelgetes, jel)
            except Exception as e:
                logger.warning("csatornak: a visszajelzés nem íródott: %s", e)
            with nyom.kor(self.cel, szoveg, beszelgetes=beszelgetes, tar=tar) as gy:
                try:
                    valasz = await self.asszisztens(szoveg, beszelgetes, csatorna)
                except Exception as e:
                    logger.exception("csatornak: a kör hibával állt meg (%s)", beszelgetes)
                    valasz = f"Hiba történt, a kérés nem futott le: {type(e).__name__}."
                    gy.nyom.jelek["kivetel"] = type(e).__name__
                    gy.valasz = ""
                else:
                    gy.valasz = valasz or ""
            if valasz:
                await self.kuld(csatorna, cel_hely, valasz, valasz_erre=m.message_id)
            return valasz

    # ── kimenő ──
    async def kuld(self, csatorna: str, cimzett: str, szoveg: str, *, valasz_erre: str = "") -> bool:
        """Kimenő üzenet. Igaz, ha MINDEN darab elment. A küldés a csatorna (blokkoló) kliensén megy, külön szálon."""
        cs = self.csatornak.get(csatorna)
        if cs is None:
            logger.warning("csatornak: a %s nem él, az üzenet nem ment el", csatorna)
            return False
        mind = True
        for i, darab in enumerate(darabol(szoveg, HOSSZ.get(csatorna, ALAP_HOSSZ))):
            try:
                ok = await asyncio.to_thread(cs.send, cimzett, darab, conversation_id=valasz_erre if i == 0 else "")
            except Exception as e:
                logger.warning("csatornak: %s küldési hiba: %s", csatorna, e)
                ok = False
            mind = mind and bool(ok)
        return mind
