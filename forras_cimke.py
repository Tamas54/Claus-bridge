"""FORRÁS-CÍMKE (2026-12-01, Faber #16) — ki küldte a Bridge magától kiment üzenetét?

AZ ESET (11-30 11:22, Bridge-üzenet #2806): „Valaki mondja már meg nekem mi a fasz az a kibaszott heti fitnesz?” A
Feldwebel kétszer azt felelte, hogy sehol nincs ilyen. Közben a saját botunk küldte a „Piac-eltérés — heti fitnesz”
jelentést (`piac_elteres.py`, a cron naponta 12 után, hétfőn a heti elszámolás is). 11-30-án a jelentés a Feldwebel
előzményébe került (`server._proaktiv_elozmenybe`), a szó a szótárba (`fogalomtar.py`), a forráskód kereshető lett
(`forraskod.py`), és a név „heti elszámolás: mi vagy a piac?” lett (Faber #14). Ami még hiányzott:
  1. A Feldwebel a proaktív üzenetet az előzményében a SAJÁT korábbi válaszaként látta. Nem tudta, melyik modul
     küldte. A küldő neve csak három helyen volt megadva (piac-eltérés, közlés-figyelő, piaci brief), a többi
     üzenetnél csak annyi állt, hogy „bridge”.
  2. Az előzmény 30 sor után törlődik. A régebbi jelentést semmi nem kereste.

A JAVÍTÁS, LLM nélkül:
  * `kitalal()`: ha a küldő nem nevezte meg magát (`server.proaktiv_kuldo`), a hívási láncból jön a név: modul és
    függvény, pl. `automatizmus.figyel`. A küldés csővezetéke (Telegram-küldő, közös értesítő, kimenet) kimarad, a
    repón kívüli keret (asyncio, könyvtár) és a teszt is. Az eredmény a sor jele lesz: `proaktiv/<küldő>`.
  * `jegyzet(agent_id)`: a Feldwebel az előzményben a Bridge sora mögött egy rövid rendszer-jegyzetet lát: ezt nem
    ő írta, a Bridge küldte magától, és ki a küldő (név + modul). A „ki küldte?” kérdésre egy szóból felel.
  * `naplo_keres(...)`: a Bridge kimenő üzeneteinek naplója. A `telegram_history` a Bridge saját soraiból a
    legutóbbi `MEGTART` darabot megtartja (`feldwebel.history.trim_history`), a `forraskod` eszköz ezeket is átnézi:
    mikor, ki küldte, és a szöveg részlete. A csak-Claude jelű sor szövegét csak Claude-modell kapja meg.

A Telegram-üzenet szövege NEM változik: lábjegyzet nem kerül alá (a Kommandant: „ne lábjegyzetelj”). A címke a
Feldwebel oldalán él, ott, ahol a kérdésre felelni kell.
"""
from __future__ import annotations

import html
import os
import re
import sys
import unicodedata
from pathlib import Path

GYOKER = Path(__file__).resolve().parent
PROAKTIV_ELOTAG = "proaktiv/"

#: a Bridge ismert küldői: jel → (modul, mi ez — egy rövid, laikusnak is érthető félmondat)
KULDOK: dict[str, tuple[str, str]] = {
    "piac-elteres": ("piac_elteres.py", "piac-eltérés: naponta 12 után összeveti az előrejelzésünket a fogadási "
                                        "piacokkal, hétfőn a heti elszámolást is küldi"),
    "kozles-figyelo": ("kozles_figyelo.py", "közlés-figyelő: a hivatalos statisztikai közlések első számai"),
    "piaci-brief": ("feldwebel/market_brief.py", "piaci brief"),
    "nachtschicht": ("nachtschicht.py", "Nachtschicht: az éjszakai munka jelentése"),
    "tanulo": ("tanulo.py", "tanuló: a heti jelentés"),
    "feladat-ugynok": ("feladat_ugynok.py", "feladat-ügynök: egy elindított ügynök jelentése"),
    "feladat": ("feladat_fokonyv.py", "feladat-főkönyv: egy önálló feladat kérdése vagy eredménye"),
    "reggeli": ("strategiai.py", "reggeli nyitó: a stratégiai helyzetkép"),
}
#: a saját előzmény-írók jele (nem `proaktiv/`-val kezdődik, de a Bridge magától küldte)
SAJAT_IROK = ("nachtschicht", "tanulo", "feladat-ugynok", "feladat", "reggeli")
ISMERETLEN = "bridge"

#: a kimenő napló: a Bridge saját soraiból ennyi marad meg csetenként (a Feldwebel 8 soros ablaka ettől nem nő)
MEGTART = 60
#: egy keresésben legfeljebb ennyi találat, egy részlet legfeljebb ennyi karakter
NAPLO_TALALAT = 5
RESZLET_KAR = 240

#: a hívási lánc ennyi kerete nézhető (a küldő a csővezeték után pár kerettel van)
KERET_MAX = 40
#: a küldés csővezetéke: modul → az átlépendő függvények (üres halmaz: az egész modul)
CSOVEZETEK: dict[str, frozenset] = {
    "server.py": frozenset({"_telegram_push", "_telegram_push_strict", "_telegram_kuld", "_proaktiv_elozmenybe",
                            "_kuld"}),
    "csatorna_bekotes.py": frozenset(),
    "kimenet.py": frozenset(),
    "forras_cimke.py": frozenset(),
}


def _kihagy(rel: str, fv: str) -> bool:
    reszek = rel.split("/")
    if any(r.startswith(".") or r in ("tests", "venv", "site-packages") for r in reszek[:-1]):
        return True
    nev = reszek[-1]
    if nev.startswith("test_") or nev == "conftest.py" or fv.startswith("<"):    # <lambda>, <module>, <genexpr>
        return True
    cso = CSOVEZETEK.get(rel)
    return cso is not None and (not cso or fv in cso)


def kitalal(keret=None) -> str:
    """A proaktív üzenet küldője a hívási láncból: `modul.fuggveny` (pl. `automatizmus.figyel`,
    `feldwebel.market_brief.kuld`), vagy üres, ha a láncban nincs repóbeli küldő (pl. puszta `create_task`). Sosem
    dob."""
    try:
        f = keret if keret is not None else sys._getframe(1)
        gy = str(GYOKER) + os.sep
        for _ in range(KERET_MAX):
            if f is None:
                break
            ut = f.f_code.co_filename
            if not os.path.isabs(ut):
                ut = os.path.abspath(ut)
            if ut.startswith(gy):
                rel = ut[len(gy):].replace(os.sep, "/")
                fv = f.f_code.co_name
                if rel.endswith(".py") and not _kihagy(rel, fv):
                    return rel[:-3].replace("/", ".") + "." + fv
            f = f.f_back
    except Exception:  # noqa: BLE001 — a címke hiánya nem állíthatja meg a küldést
        pass
    return ""


def felado(agent_id) -> str:
    """A sor jeléből a küldő: `proaktiv/piac-elteres:claude-csak` → `piac-elteres`; `nachtschicht:claude-csak` →
    `nachtschicht`. Nem a Bridge saját sora (a Feldwebel válasza, a Kommandant): üres."""
    a = str(agent_id or "")
    if a.startswith(PROAKTIV_ELOTAG):
        return a[len(PROAKTIV_ELOTAG):].split(":", 1)[0] or ISMERETLEN
    alap = a.split(":", 1)[0]
    return alap if alap in SAJAT_IROK else ""


def modul_es_leiras(kuldo: str) -> tuple[str, str]:
    """(modul, leírás) a küldő nevéhez. Az ismert küldő a `KULDOK`-ból; a hívási láncból kitalált `modul.fuggveny`
    a modul fájljára mutat (ha létezik); az ismeretlen üres modult kap."""
    if kuldo in KULDOK:
        return KULDOK[kuldo]
    if kuldo and kuldo != ISMERETLEN and "." in kuldo:
        modul, _, fv = kuldo.rpartition(".")
        fajl = modul.replace(".", "/") + ".py"
        if (GYOKER / fajl).is_file():
            nevelo = "az" if _ekezet_nelkul(fajl[:1]) in "aeiou" else "a"
            return fajl, f"{nevelo} {fajl} {fv}() függvénye"
        return "", kuldo
    return "", "a Bridge egy ütemezett vagy háttérfolyamata (a küldő modul nem azonosítható)"


def cimke(agent_id) -> str:
    """Rövid forrás-címke a sorhoz: „piac-eltérés: … (piac_elteres.py)”. Nem a Bridge saját sora: üres."""
    k = felado(agent_id)
    if not k:
        return ""
    modul, leiras = modul_es_leiras(k)
    return f"{leiras} ({modul})" if modul and modul not in leiras else leiras


def jegyzet(agent_id) -> str:
    """A Feldwebel rendszer-jegyzete a Bridge saját sora mögé (üres, ha a sor nem a Bridge-é)."""
    c = cimke(agent_id)
    if not c:
        return ""
    return (f"FORRÁS (rendszer-jegyzet): az előző üzenetet nem te írtad, a Bridge küldte magától. Küldő: {c}. Ha a "
            "Kommandant rákérdez, ezt mondd meg; a szavát a `forraskod` magyarázza.")


# ══ A KIMENŐ NAPLÓ ════════════════════════════════════════════════════════════════════════════════════════════════

def sql_feltetel() -> tuple[str, tuple]:
    """SQL-feltétel a Bridge saját soraira (a `telegram_history.agent_id` eleje) és a paraméterei."""
    elotagok = (PROAKTIV_ELOTAG,) + SAJAT_IROK
    return "(" + " OR ".join("agent_id LIKE ?" for _ in elotagok) + ")", tuple(e + "%" for e in elotagok)


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _reszlet(szoveg: str, kifejezes: str) -> str:
    s = " ".join(html.unescape(re.sub(r"<[^>]{1,200}>", "", str(szoveg or ""))).split())
    i = _ekezet_nelkul(s).find(kifejezes)
    tol = max(0, i - RESZLET_KAR // 3) if i >= 0 else 0
    r = s[tol:tol + RESZLET_KAR]
    return ("…" if tol else "") + r + ("…" if tol + RESZLET_KAR < len(s) else "")


def naplo_keres(get_db, kifejezes: str, *, chat_id=None, claude: bool = False, n: int = NAPLO_TALALAT) -> dict:
    """A Bridge kimenő (magától küldött) üzenetei, amelyekben a kifejezés vagy a küldő neve szerepel, a legújabb elöl.
    → {"talalat": int, "szoveg": str}. A csak-Claude jelű sor szövege csak `claude=True` mellett látszik (különben
    csak az ideje és a küldője). Hibánál {"talalat": 0, "hiba": …}; sosem dob."""
    import futar_kliens
    k = _ekezet_nelkul(" ".join(str(kifejezes or "").split()))
    if len(k) < 2:
        return {"talalat": 0, "szoveg": ""}
    feltetel, param = sql_feltetel()
    hol, hp = ("chat_id = ? AND ", (str(chat_id),)) if chat_id else ("", ())
    try:
        conn = get_db()
        try:
            sorok = conn.execute(
                f"SELECT agent_id, content, timestamp FROM telegram_history WHERE {hol}role = 'assistant' AND "
                f"{feltetel} ORDER BY timestamp DESC LIMIT ?", (*hp, *param, MEGTART * 4)).fetchall()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — Feldwebel nélkül nincs előzménytábla
        return {"talalat": 0, "hiba": f"a kimenő napló nem olvasható: {str(e)[:200]}"}
    talalt = []
    for r in sorok:
        c = cimke(r["agent_id"])
        if k in _ekezet_nelkul(r["content"]) or k in _ekezet_nelkul(c) or k in _ekezet_nelkul(felado(r["agent_id"])):
            talalt.append((r, c))
    if not talalt:
        return {"talalat": 0, "szoveg": ""}
    ki = []
    for r, c in talalt[:max(1, int(n or NAPLO_TALALAT))]:
        ido = str(r["timestamp"] or "")[:16].replace("T", " ")
        if futar_kliens.vedett_elozmeny(r["agent_id"]) and not claude:
            ki.append(f"• {ido} UTC — küldő: {c}. (A szövege személyes adatot hordozhat: csak Claude-modell látja.)")
        else:
            ki.append(f"• {ido} UTC — küldő: {c}.\n  „{_reszlet(r['content'], k)}”")
    fej = (f"A Bridge kimenő (magától küldött) üzenetei közül {len(talalt)} illik rá (a legutóbbi {MEGTART} között "
           f"csetenként); itt a legújabb {len(ki)}:")
    return {"talalat": len(talalt), "szoveg": fej + "\n" + "\n".join(ki)}
