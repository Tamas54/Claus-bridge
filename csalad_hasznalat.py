"""CSALÁD-HASZNÁLAT (2026-12-05) — a Feldwebel látja, használta-e Réka (Anna, Bella) a rendszert. TARTALOM NÉLKÜL.

MIÉRT
-----
A Kommandant 12-05-én megkérdezte a Feldwebeltől: „Réka használta a rendszert?”. A Feldwebel nem tudta megmondani: a
`family_presence` MCP-eszköz megvolt (web-Claus és cli-Claus eléri), de a Feldwebel készletében nem, így a tudásbázisból
és a forráskódból próbált következtetni („valószínűleg igen, de megbízható használati naplót nem találtam”). Pedig a
Bridge pontosan tudja: az Olvasóterem minden üzenete időbélyeggel a `yr_chat_messages`-ben van, a költése a `yr_spend`-
ben, az MCP-úton (Réka saját Claude-ja) tett minden hívás a `heartbeats.last_seen`-t frissíti (presence.py).

MIT AD
------
Egy eszköz (`csalad_hasznalat`), családtagonként:
  * Olvasóterem: hány üzenetet írt összesen, az első és az utolsó mikor, hány napja nem írt, az utolsó 14 nap és az
    előző 14 nap üzenetszáma (a VÁLTOZÁS a jel), belépés új eszközről, hibák (`youngereka_chat.presence`, ugyanaz, amit a
    `family_presence` ad);
  * MCP-út: mikor hívott utoljára eszközt a saját Claude-jából, és melyiket (`heartbeats`);
  * költés: az utolsó 30 nap napi összege (`yr_spend`), ma mennyi, a napi keret.
Tartalom (cím, üzenetszöveg, kérdés) SOHA nincs benne — a nyers beszélgetéshez a Kommandant nyit ablakot
(`oversight_open`), ez az út nem.

MODELLEK: a család használata személyes adat — csak Claude-elsődlegességnél van az eszköz a készletben, a kör ettől
védett (`tartalom`), kínai modell nem kapja. BIZALMI OSZTÁLY: `olvas`.

ELŐTÖLTÉS (LLM nélkül): a szándékra (`szandek`: a családtag neve + használat, belépés, írt, költött…) a rejtett
`csalad` kategória — egy eszköz, a stabil előtag nem nő.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

logger = logging.getLogger("bridge.csalad_hasznalat")

ESZKOZ = "csalad_hasznalat"
KATEGORIA = "csalad"
CSAK_CLAUDE = "a család használati adata csak Claude-modellnek megy ki"
BP = ZoneInfo("Europe/Budapest")

#: a családi példányok (permissions: YoungeReka, AnnaKatheder, Bella) és a megszólításuk
CSALAD = {"YoungeReka": "Réka", "AnnaKatheder": "Anna", "Bella": "Bella"}
_KI = {"reka": "YoungeReka", "fulecske": "YoungeReka", "youngereka": "YoungeReka", "anna": "AnnaKatheder",
       "annakatheder": "AnnaKatheder", "bella": "Bella"}
KOLTES_NAP = 30

CSALAD_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": (
        "A CSALÁD (Réka, Anna, Bella) Bridge-használata, TARTALOM NÉLKÜL: az Olvasóteremben hány üzenetet írt, "
        "mikor először és utoljára, az utolsó 14 nap az előzőhöz képest; az MCP-úton (a saját Claude-jából) mikor "
        "hívott utoljára eszközt; a költése az utolsó 30 napban és ma. Arra a kérdésre, hogy „használta-e”, ez a "
        "forrás — ne a tudásbázisból következtess. A válaszban mondd ki az időpontokat."),
    "parameters": {"type": "object", "properties": {
        "ki": {"type": "string", "enum": ["Réka", "Anna", "Bella", ""],
               "description": "Elhagyható; üresen mindhárom."}}}}}

UTMUTATO = ("CSALÁD (`csalad_hasznalat`): Réka, Anna, Bella használata a Bridge-ben — Olvasóterem-üzenetek (szám, első, "
            "utolsó, 14 napos változás), MCP-hívás (utolsó), költés (30 nap). Tartalmat nem ad; „használta-e” "
            "kérdésre ezt hívd, és az időpontot mondd ki.")
REJTETT_KATEGORIA = {"leiras": "a család Bridge-használata", "eszkozok": (ESZKOZ,), "utmutato": UTMUTATO}


def hajt(s: str) -> str:
    """Kisbetű, ékezet nélkül — a minták ezen futnak."""
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


#: „anna” csak a név alakjaiban (Anna, Annát, Annának, Annával…) — az „annak”, „annál” névmás nem az
_NEV = re.compile(r"\b(reka\w*|fulecske\w*|youngereka|anna(t|nak|val|tol|nal|hoz|ra|e)?\b|bella\w*|unokahug\w*|"
                  r"kislany\w*|csalad\w*)")
_HASZNALAT = re.compile(
    r"\b(hasznal\w*|belep\w*|bejelentkez\w*|irt\b|irt\w*|jart\w*|aktiv\w*|online|kolt\w*|keret\w*|olvasoterem\w*|"
    r"kerdez\w*|beszelget\w*|chatel\w*|mikor\s+volt|utoljara)")


def szandek(szoveg: str) -> bool:
    """A családtag neve ÉS a használat szava (használta, belépett, írt, költött, utoljára…) — LLM nélkül."""
    h = hajt(szoveg)
    return bool(_NEV.search(h) and _HASZNALAT.search(h))


def eszkoz_definiciok() -> list:
    """Csak Claude-elsődlegességnél (a család használata személyes adat, mint a `sajat_adat`)."""
    try:
        import futar_kliens
        return [CSALAD_DEF] if futar_kliens.claude_elerheto() else []
    except Exception:  # noqa: BLE001
        return []


def tartalom(nev: str, eredmeny) -> bool:
    """Az eszköz valódi adatot adott-e — ettől a kör védett (csak Claude-dal megy tovább)."""
    return nev == ESZKOZ and isinstance(eredmeny, str) and not eredmeny.lstrip().startswith('{"error"')


def _hiba(s: str) -> str:
    return json.dumps({"error": s}, ensure_ascii=False)


def _ido(v) -> datetime | None:
    if not v:
        return None
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _helyi(v) -> str:
    d = _ido(v)
    return d.astimezone(BP).strftime("%Y-%m-%d %H:%M") if d else "soha"


def _nap_ota(v, most: datetime) -> str:
    d = _ido(v)
    if not d:
        return ""
    nap = (most.astimezone(BP).date() - d.astimezone(BP).date()).days     # naptári nap (helyi idő), nem 24 óra
    return " (ma)" if nap <= 0 else " (tegnap)" if nap == 1 else f" ({nap} napja)"


def _mcp_ut(conn, inst: str) -> dict:
    """Az MCP-út utolsó hívása (`heartbeats`); az eszköz neve, ha az oszlop megvan (presence.ensure_schema)."""
    for sql in ("SELECT last_seen, last_activity_source FROM heartbeats WHERE instance = ?",
                "SELECT last_seen FROM heartbeats WHERE instance = ?"):
        try:
            r = conn.execute(sql, (inst,)).fetchone()
        except Exception:  # noqa: BLE001 — régi séma: a második lekérdezés
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            continue
        if not r:
            return {}
        d = dict(r) if not isinstance(r, (tuple, list)) else {"last_seen": r[0]}
        return {"utolso": d.get("last_seen"), "eszkoz": d.get("last_activity_source") or ""}
    return {}


def _koltes(conn, inst: str, most: datetime) -> list[tuple[str, float, int]]:
    """Az utolsó `KOLTES_NAP` nap költése napra összegezve (`yr_spend`): (nap, usd, hívás)."""
    tol = (most - timedelta(days=KOLTES_NAP)).strftime("%Y-%m-%d")
    try:
        sorok = conn.execute("SELECT day, SUM(usd) AS usd, COUNT(*) AS db FROM yr_spend WHERE instance = ? AND day >= ? "
                             "GROUP BY day ORDER BY day", (inst, tol)).fetchall()
    except Exception as e:  # noqa: BLE001
        logger.warning("csalad_hasznalat: a költés nem olvasható (%s): %s", inst, e)
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []
    ki = []
    for r in sorok:
        d = dict(r) if not isinstance(r, (tuple, list)) else {"day": r[0], "usd": r[1], "db": r[2]}
        ki.append((str(d["day"]), float(d["usd"] or 0), int(d["db"] or 0)))
    return ki


def adat(conn, inst: str, *, most: datetime | None = None) -> dict:
    """Egy családtag használata (tartalom nélkül). A `youngereka_chat.presence` ugyanaz, mint a `family_presence`-é."""
    import youngereka_chat as yrc
    most = most or datetime.now(timezone.utc)
    try:
        chat = (yrc.presence(conn, instance=inst).get("instances") or {}).get(inst) or {}
    except Exception as e:  # noqa: BLE001 — a chat hiánya ne vigye a másik két forrást
        logger.warning("csalad_hasznalat: az Olvasóterem nem olvasható (%s): %s", inst, e)
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        chat = {"hiba": f"{type(e).__name__}"}
    return {"chat": chat, "mcp": _mcp_ut(conn, inst), "koltes": _koltes(conn, inst, most)}


def szoveg(inst: str, a: dict, *, most: datetime) -> str:
    nev = CSALAD.get(inst, inst)
    c, m, k = a.get("chat") or {}, a.get("mcp") or {}, a.get("koltes") or []
    sorok = [f"{nev} ({inst}):"]
    if c.get("hiba"):
        sorok.append(f"  Olvasóterem: most nem olvasható ({c['hiba']}).")
    elif not c.get("uzenet_osszesen"):
        sorok.append("  Olvasóterem: még egyetlen üzenetet sem írt.")
    else:
        valt = c.get("valtozas")
        sorok.append(
            f"  Olvasóterem: {c['uzenet_osszesen']} üzenet összesen; első {_helyi(c.get('elso_uzenet'))}, utolsó "
            f"{_helyi(c.get('utolso_uzenet'))}{_nap_ota(c.get('utolso_uzenet'), most)}. Az utolsó 14 napban "
            f"{c.get('uzenet_utolso_14_nap', 0)}, az előző 14-ben {c.get('uzenet_elozo_14_nap', 0)}"
            + (f" ({valt:+.0%})" if isinstance(valt, (int, float)) else "") + "."
            + (f" Belépés új eszközről 14 nap alatt: {c['belepes_uj_eszkozrol']}." if c.get("belepes_uj_eszkozrol")
               else "")
            + (f" Hiba 14 nap alatt: {c['hiba_14_nap']}." if c.get("hiba_14_nap") else ""))
    if m.get("utolso"):
        sorok.append(f"  MCP-út (a saját Claude-jából): utolsó eszközhívás {_helyi(m['utolso'])}"
                     f"{_nap_ota(m['utolso'], most)}" + (f", ez volt: {m['eszkoz']}" if m.get("eszkoz") else "") + ".")
    else:
        sorok.append("  MCP-út: nincs nyoma eszközhívásnak.")
    if k:
        ossz = sum(u for _, u, _ in k)
        napok = ", ".join(f"{n[5:]}: {u:.2f}" for n, u, _ in k[-7:])
        sorok.append(f"  Költés az utolsó {KOLTES_NAP} napban: {ossz:.2f} USD, {len(k)} napon (utolsó napok: {napok})."
                     + (f" Ma {float(c['koltes_ma_usd']):.2f} / {float(c.get('napi_keret_usd') or 0):.2f} USD."
                        if c.get("koltes_ma_usd") is not None else ""))
    else:
        sorok.append(f"  Költés az utolsó {KOLTES_NAP} napban: nincs.")
    return "\n".join(sorok)


def eszkoz(args: dict | None, *, modell: str = "", get_db=None, most: datetime | None = None) -> str:
    """A `csalad_hasznalat` végrehajtása. Nem Claude-modell: kimondott hiba."""
    import futar_kliens
    if not futar_kliens.claude_modell(modell):
        logger.warning("csalad_hasznalat: hívás elutasítva (a kört nem Claude adta: %s)", modell or "?")
        return _hiba(f"{CSAK_CLAUDE} (ezt a kört a(z) {modell or 'ismeretlen modell'} adta)")
    if get_db is None:
        return _hiba("a Bridge adatbázisa ebben a körben nem érhető el")
    a = args if isinstance(args, dict) else {}
    ki = hajt(str(a.get("ki") or "")).strip()
    if ki and ki not in _KI:
        return _hiba("ki: Réka | Anna | Bella (vagy üres: mindhárom)")
    nevek = [_KI[ki]] if ki else list(CSALAD)
    most = most or datetime.now(timezone.utc)
    conn = get_db()
    try:
        reszek = [szoveg(n, adat(conn, n, most=most), most=most) for n in nevek]
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    return ("\n".join(reszek) + f"\n(Forrás: a Bridge adatbázisa — yr_chat_messages, heartbeats, yr_spend; lekérdezve "
            f"{_helyi(most)}. Tartalom nincs benne.)")
