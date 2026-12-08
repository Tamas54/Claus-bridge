"""A LEVÉL TELJES SZÖVEGE A GMAIL-KERESÉSBEN — 2026-12-08 (Faber #35).

MIÉRT
-----
A Feldwebel a Hír TV Láncreakció-adásának (12-09, 13–14, élő) producerleveléből csak az első témát látta
(„1. Franciaország cáfolja Kalinyingrád blokádjának…”). Az ok: a `gmail_search` a `server.capture_inbox`-ot hívja, az a
levelet teljes alakban (`format="full"`) letöltötte, de csak a Gmail ~200 jeles kivonatát (`snippet`) adta vissza. A
többi téma, a beérkezési idő és a logisztika (taxi, érkezés) a kivonaton túl volt.

HOGYAN
------
  * A `capture_inbox` új paramétere a `torzs` (karakter). Ha nem nulla, minden levél sorában a kivonat helyett a TELJES
    szöveg áll (`body`), mellette a beérkezés pontos ideje (`erkezett_utc`, a Gmail `internalDate`-jéből). A szöveg
    ugyanazzal a kinyerővel jön, mint a Gmail-értesítésé (`server._gmail_torzs_szoveg`: text/plain, különben a HTML
    szövege, végül a kivonat). Alapból 0: a web-Claus és a többi hívó a régi választ kapja.
  * Levelenként legfeljebb `TORZS_MAX_KAR` karakter (mint a Nachtschicht `gmail_level`-jénél). Ha a levél hosszabb, a
    vágás kimondva (`body_hossz`, `body_levagva`); néma csonkolás nincs.
  * Sok levél együtt nagy lehet: a hurok kivonatolója (`kivonat.py`, 4000 karakter fölött) a feladathoz sűríti, és a
    teljes szöveg lapozható (`eredmeny_lapoz`). Ezért itt nincs külön összplafon.
  * A levélszöveg személyes adat (AGENTS.md: „Kínai modell: külön memória”). Ha a keresés levelet hozott (`tartalom`),
    a Feldwebel köre innentől csak Claude-dal megy, SiliconFlow-tartalék nélkül, mint a tudásbázis-találatnál.

MIT AD
------
`torzs_mezok(szoveg, max_kar, internal_date)`: a levél sorába kerülő mezők. `tartalom(nev, eredmeny)`: a kör védett-e
(a `gmail_search` levelet hozott). Egyik sem dob.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

#: A Feldwebel levélkereső eszköze (feldwebel/responder.py `_execute_tool`).
ESZKOZ = "gmail_search"
#: Egy levél szövegéből legfeljebb ennyi karakter megy (a Nachtschicht `gmail_level`-je is 8000-nél vág).
TORZS_MAX_KAR = 8_000


def erkezett_utc(internal_date) -> str | None:
    """A Gmail `internalDate`-je (ezredmásodperc, szövegként) → „2026-12-08 18:24 UTC”; értelmezhetetlenül None."""
    try:
        ms = int(internal_date)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def torzs_mezok(szoveg: str, max_kar: int = TORZS_MAX_KAR, internal_date=None) -> dict:
    """A levél sorának szöveg-mezői: `body` (legfeljebb `max_kar`), vágásnál `body_hossz` + `body_levagva`, és ha a
    Gmail megadta, `erkezett_utc`. Sosem dob."""
    szoveg = str(szoveg or "").strip()
    try:
        max_kar = max(1, int(max_kar))
    except (TypeError, ValueError):
        max_kar = TORZS_MAX_KAR
    mezok: dict = {"body": szoveg[:max_kar]}
    if len(szoveg) > max_kar:
        mezok["body_hossz"] = len(szoveg)
        mezok["body_levagva"] = f"a levél {len(szoveg)} karakter, itt az első {max_kar}"
    erk = erkezett_utc(internal_date)
    if erk:
        mezok["erkezett_utc"] = erk
    return mezok


def tartalom(nev: str, eredmeny) -> bool:
    """A `gmail_search` levelet hozott-e — ettől a kör védett (csak Claude-dal megy tovább). Sosem dob."""
    if nev != ESZKOZ or not isinstance(eredmeny, str) or '"messages"' not in eredmeny:
        return False
    try:
        d = json.loads(eredmeny)
    except (TypeError, ValueError):
        return False
    return isinstance(d, dict) and any(isinstance(m, dict) for m in (d.get("messages") or []))
