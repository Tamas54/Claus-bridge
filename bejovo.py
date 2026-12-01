"""BEJÖVŐ SÁV (2026-12-01) — a futás közben érkező üzenet nem vész el, és nem vár a kör végéig.

MIÉRT
-----
A Telegram-hurok minden üzenetet SORBAN, a kört megvárva dolgozott fel (`await _handle_telegram_message`): amíg a
Feldwebel percekig dolgozott, a Kommandant közben írt pontosítása („DE! a forintot is”) a Telegramnál várt, a kör
nélküle fejeződött be, és utána KÜLÖN körként jött — az első válasz addigra már elment, a javítás nélkül. A jóváhagyó
gomb (Faber „Mehet”) is a kör végéig várt. Az OpenClaw (`docs/concepts/queue.md`: steer / followup / collect) és az
OpenMausBot (`server/steer-queue.ts`) tanulsága: a futó körbe a KÖVETKEZŐ ESZKÖZHATÁRON beszúrható az új üzenet;
ami nem szúrható be, a kör után megy, sorban.

HOGYAN
------
  * Beszélgetésenként (chat) EGY sáv: a feladatai (üzenet, hang, melléklet) SORBAN futnak, de a Telegram-hurok nem vár
    rájuk — a gombnyomás és az új üzenet azonnal beérkezik.
  * Ha a sávban kör fut, és az új üzenet BESZÚRHATÓ (sima szöveg; nem parancs, nem más ügynöknek szól, nem egyszavas
    igen/nem/mehet, nem tweet-/HOG-kérés), a futó kör a következő eszközhatáron megkapja (`kivesz`) — a modell
    „KÖZBEN ÉRKEZETT” felirattal látja, az előzménybe is bekerül. Egy rövid nyugta megy: „beépítem”.
  * Ami nem szúrható be, vagy amit a kör nem vett fel (mert közben véget ért), a kör UTÁN megy, a sorban — több
    felvetlen beszúrható üzenet EGY körben, összefűzve (collect).
  * A kör a sáv kontextusából tudja, melyik sávé (`AKTIV`, contextvar) — háttérkör (`hatter`) nem vesz ki semmit.
  * `BEJOVO_SAV=ki`: a régi viselkedés (a hurok megvárja a kört, nincs beszúrás).
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Awaitable, Callable

logger = logging.getLogger("bejovo")

#: a futó kör sávja (a `_munkas` állítja; a Feldwebel-kör ebből veszi ki a közben jött üzenetet)
AKTIV: contextvars.ContextVar = contextvars.ContextVar("bejovo_sav", default=None)

BEILLESZTES_FEJ = ("[KÖZBEN ÉRKEZETT ÜZENET A KOMMANDANTTÓL — a mostani munkád közben írta; vedd figyelembe a folyó "
                   "feladatban (pontosítás, kiegészítés vagy irányváltás), és a válaszodban mondd ki, hogy beépítetted]")
NYUGTA = "↪ Megkaptam — beépítem a mostani munkába."
_EGYSZAVAS = re.compile(r"^\s*(igen|nem|mehet|ok[eé]?|jó|rendben|mégse|megse|stop|állj|allj|na\??|de!?)\s*[.!?]*\s*$",
                        re.I)


def bekapcsolva() -> bool:
    return (os.environ.get("BEJOVO_SAV") or "be").strip().lower() not in ("ki", "0", "off", "false")


@dataclass
class Sav:
    chat_id: str
    sor: deque = field(default_factory=deque)              # (fajta, adat): ("szoveg", str) | ("feladat", korutin-gyár)
    kozben: list = field(default_factory=list)             # a futó körbe beszúrható, még fel nem vett szövegek
    fut: bool = False                                      # fut-e most kör a sávban
    munkas: asyncio.Task | None = None


_SAVOK: dict[str, Sav] = {}


def sav(chat_id: str) -> Sav:
    s = _SAVOK.get(str(chat_id))
    if s is None:
        s = _SAVOK[str(chat_id)] = Sav(str(chat_id))
    return s


def beszurhato(szoveg: str, *, cimzett_fv: Callable[[str], str | None] | None = None,
               kulon_ut: Callable[[str], bool] | None = None) -> bool:
    """Mehet-e a futó körbe: sima szöveg, nem parancs, nem más ügynöknek, nem egyszavas döntés, nem külön út."""
    s = str(szoveg or "").strip()
    if not s or s.startswith("/") or _EGYSZAVAS.match(s):
        return False
    if cimzett_fv is not None:
        try:
            c = cimzett_fv(s)
        except Exception:  # noqa: BLE001
            c = None
        if c not in (None, "feldwebel", "claus"):
            return False
    if kulon_ut is not None:
        try:
            if kulon_ut(s):
                return False
        except Exception:  # noqa: BLE001
            return False
    return True


def kivesz() -> list[str]:
    """A futó kör hívja a következő eszközhatáron: a sávjába közben beérkezett, beszúrható szövegek (és ki is veszi
    őket). Sáv nélkül (háttérkör, webes kör, teszt) üres."""
    s = AKTIV.get()
    if s is None or not s.kozben:
        return []
    ki, s.kozben = list(s.kozben), []
    logger.info("bejövő sáv %s: %d közben jött üzenet a futó körbe", s.chat_id, len(ki))
    return ki


def beillesztes(szovegek: list[str]) -> str:
    """A modellnek szóló user-üzenet a közben jött szövegekből."""
    return BEILLESZTES_FEJ + "\n\n" + "\n\n".join(f"„{t}”" for t in szovegek)


async def _munkas(s: Sav, szoveg_kezelo: Callable[[str], Awaitable]) -> None:
    tok = AKTIV.set(s)
    try:
        while s.sor or s.kozben:
            if s.sor:
                fajta, adat = s.sor.popleft()
            else:
                # a kör véget ért, de maradt fel nem vett beszúrható üzenet: EGY körben, összefűzve (collect)
                fajta, adat, s.kozben = "szoveg", "\n\n".join(s.kozben), []
            s.fut = fajta == "szoveg"
            try:
                if fajta == "szoveg":
                    await szoveg_kezelo(adat)
                else:
                    await adat()
            except Exception as e:  # noqa: BLE001 — egy üzenet hibája ne állítsa meg a sávot
                logger.error("bejövő sáv %s: a feladat hibája: %s", s.chat_id, e)
            finally:
                s.fut = False
    finally:
        AKTIV.reset(tok)
        s.munkas = None


def _indit(s: Sav, szoveg_kezelo) -> None:
    if s.munkas is None or s.munkas.done():
        s.munkas = asyncio.get_running_loop().create_task(_munkas(s, szoveg_kezelo))


async def uzenet(chat_id: str, szoveg: str, szoveg_kezelo: Callable[[str], Awaitable], *,
                 nyugta: Callable[[str], Awaitable] | None = None, cimzett_fv=None, kulon_ut=None) -> str:
    """Egy beérkezett szöveges üzenet. → mi lett vele: „fut” (most indult), „beszur” (a futó körbe), „sor” (utána)."""
    if not bekapcsolva():
        await szoveg_kezelo(szoveg)
        return "fut"
    s = sav(chat_id)
    if s.fut and beszurhato(szoveg, cimzett_fv=cimzett_fv, kulon_ut=kulon_ut):
        s.kozben.append(szoveg)
        if nyugta is not None:
            try:
                await nyugta(NYUGTA)
            except Exception as e:  # noqa: BLE001
                logger.warning("bejövő sáv: a nyugta nem ment ki: %s", e)
        return "beszur"
    allapot = "sor" if (s.munkas is not None and not s.munkas.done()) else "fut"
    s.sor.append(("szoveg", szoveg))
    _indit(s, szoveg_kezelo)
    return allapot


async def feladat(chat_id: str, gyar: Callable[[], Awaitable], szoveg_kezelo: Callable[[str], Awaitable]) -> None:
    """Nem szöveges munka (hang, melléklet) a sávba — sorban a többivel, a hurok nem vár rá."""
    if not bekapcsolva():
        await gyar()
        return
    s = sav(chat_id)
    s.sor.append(("feladat", gyar))
    _indit(s, szoveg_kezelo)
