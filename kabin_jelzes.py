"""KABIN-JELZÉS (2026-12-02) — ha a kabinból indított kör véget ér, és 45 mp után is olvasatlan, a telefon jelez.

MIÉRT
-----
Az OpenBot-szabály (v1.2.0, #2192; `~/Claus/refs/openbot_frissites_20261202.md`, 4. fejezet 8. pont): „ha a kabinból
indított kör véget ér, és a beszélgetés 45 másodperc után is olvasatlan, egyetlen értesítés megy. Nem a válasz megy
ki, csak a jelzés.” A Kommandant (12-02): „A csatornák közül valamit ki kéne próbálni.” Ez az első: ntfy-push.

HOGYAN
------
* A kör vége (`ui_kabin._kor_fut`, egy horog-sor) → `kor_vege(kor)`: ha `KABIN_JELZES=ntfy`, EGY időzítő indul
  (`KABIN_JELZES_MP`, alap 45 mp). Ha az idő lejártáig nem jött olvasás-nyugta, EGY jelzés megy: „Kész a válasz a
  kabinban · Claus” (hibánál: „A kör hibával állt meg, …”), koppintásra a kabin annak az ügynöknek az ablakával nyílik.
  Egy körre egyszer szól; ismétlés nincs, akkor sem, ha a küldés nem ment ki.
* OLVASÁS-NYUGTA: a kabin eddig nem tudta, olvasott-e a válasz (a kliens 0,9 mp-enként kérdezi a kör állapotát — ezt a
  háttérben futó lap is megteszi, tehát a lekérdezés nem olvasás; SSE nincs; a „látott” jel csak a böngésző saját
  tárában van). Ezért a kabin-JS a kész kört akkor nyugtázza (`POST /api/ui/chat/{kor_id}/olvasva`), amikor a lap
  LÁTHATÓ és épp annak a beszélgetésnek a nézete van nyitva; ha nem, akkor amikor azzá válik.
* A jelzés a GAZDA-JELZÉS útján megy (`gazda_jelzes.py`): gépi sablon, tartalom nélkül, a Kommandant saját ntfy-
  témájára, élesített bizalmi kapu nélkül is (ez a kapu szűk kivétele — a kapu a MÁSNAK menő küldést őrzi).

KAPCSOLÓK
---------
`KABIN_JELZES` = `ntfy` | `ki` (alap: KI) · `KABIN_JELZES_MP` (alap 45). A küldéshez a csatorna kell: `CSATORNAK=ntfy`,
`NTFY_TOPIC`, `CSATORNA_NTFY_KULDES=1`. Újraindulásnál a még ketyegő időzítő elvész (a kör is: a kabin köre memóriában
él) — ilyenkor nem jön jelzés.

MIT AD
------
* `kor_vege(kor)` — a kabin horga (SOHA nem dob). · `olvasva(kor)` — a nyugta. · `utak(vedett, korok)` — a nyugta útja.
* `allapot_szoveg()` — a kabin Csatornák-kártyájának sora.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time

logger = logging.getLogger("kabin_jelzes")

KAPCSOLO = "KABIN_JELZES"
VARAKOZAS = "KABIN_JELZES_MP"
ALAP_MP = 45.0
_KOR_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
_UTOLSO: dict = {"ido": None, "ok": None, "ok_szoveg": ""}


def mod() -> str:
    """`ntfy` | `ki` — hívásonként olvasva. Ismeretlen érték: ki."""
    return "ntfy" if (os.environ.get(KAPCSOLO) or "").strip().lower() == "ntfy" else "ki"


def varakozas() -> float:
    try:
        v = float((os.environ.get(VARAKOZAS) or "").strip() or ALAP_MP)
        return v if v >= 0 else ALAP_MP
    except ValueError:
        return ALAP_MP


def olvasva(kor: dict) -> None:
    """A Kommandant látta a kész kört (a kabin nyugtája)."""
    kor.setdefault("olvasva", time.time())


def kor_vege(kor: dict) -> None:
    """A kabin-kör vége (`ui_kabin._kor_fut`). Ha a jelzés be van kapcsolva, EGY időzítő indul. SOHA nem dob."""
    try:
        if mod() != "ntfy" or kor.get("jelzes_utemezve"):
            return
        kor["jelzes_utemezve"] = time.time()
        kor["jelzes_task"] = asyncio.get_running_loop().create_task(_var_es_jelez(kor, varakozas()))
    except Exception as e:  # noqa: BLE001 — a horog hibája a kört nem érinti
        logger.warning("kabin_jelzes: az időzítő nem indult: %s", type(e).__name__)


async def _var_es_jelez(kor: dict, mp: float) -> None:
    try:
        await asyncio.sleep(mp)
        if kor.get("olvasva") or kor.get("jelezve"):
            return
        kor["jelezve"] = time.time()                       # egy körre egyszer — a küldés eredményétől függetlenül
        import gazda_jelzes
        import ui_kabin
        nezet = kor.get("ugynok") if kor.get("ugynok") in ui_kabin.UGYNOKOK else ""
        sablon = "kabin_kesz" if kor.get("allapot") == "kesz" else "kabin_hiba"
        ok, ok_szoveg = await gazda_jelzes.kuld(gazda_jelzes.Jelzes(sablon, nezet))
        kor["jelzes_eredmeny"] = ok
        _UTOLSO.update(ido=time.time(), ok=ok, ok_szoveg=ok_szoveg)
        if not ok:
            logger.warning("kabin_jelzes: a jelzés nem ment ki: %s", ok_szoveg)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        logger.warning("kabin_jelzes: a jelzés hibája: %s", type(e).__name__)


def allapot_szoveg() -> str:
    if mod() != "ntfy":
        return f"ki ({KAPCSOLO})"
    s = f"be, {varakozas():g} mp után, ha olvasatlan"
    if _UTOLSO["ido"]:
        ido = time.strftime("%H:%M", time.localtime(_UTOLSO["ido"]))
        s += f" · utolsó: {ido}, " + ("kiment" if _UTOLSO["ok"] else f"nem ment ki ({_UTOLSO['ok_szoveg'][:80]})")
    return s


def utak(vedett, korok) -> list[tuple]:
    """A nyugta útja a kabin kapujával. `korok`: () → a kabin köreinek tára (`ui_kabin._KOROK`)."""
    from starlette.responses import JSONResponse

    @vedett
    async def api_chat_olvasva(request):
        kid = str(request.path_params.get("kor_id") or "")
        kor = korok().get(kid) if _KOR_ID_RE.match(kid) else None
        if kor is None:
            return JSONResponse({"hiba": "nincs ilyen kör", "kod": "nincs_kor"}, status_code=404)
        if kor.get("allapot") == "fut":
            return JSONResponse({"hiba": "a kör még fut"}, status_code=409)
        olvasva(kor)
        return JSONResponse({"ok": True, "jelezve": bool(kor.get("jelezve"))})

    return [("/api/ui/chat/{kor_id}/olvasva", ["POST"], api_chat_olvasva)]
