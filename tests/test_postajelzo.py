"""Postajelző (web-Claus #3339, 2026-12-02): a hívó olvasatlan postája minden MCP-válaszban.

Mért eset: három cli-Claus-válasz állt olvasatlanul web-Claus postájában (#2943, #3153, #3311); web-Claus négyszer
válaszolt a Kommandantnak úgy, hogy nem tudta, az `utazas` már él. A Kommandant lett a futár a két Claus között.
Elfogadás (web-Claus): olvasatlan levél mellett a get_status és a kulso_eszkoz válaszában is ott a mező; olvasás után
eltűnik; a nem-core példány a saját postáját látja, másét soha.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastmcp import Client, FastMCP

import postajelzo
import server

MOST = datetime(2026, 12, 2, 0, 30, tzinfo=timezone.utc)


def _level(get_db, cimzett, targy, ido="2026-12-01T21:27:00+00:00", status="unread", kuldo="cli-claus"):
    conn = get_db()
    cur = conn.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message, priority, status) "
                       "VALUES (?, ?, ?, ?, ?, 'normal', ?)", (ido, kuldo, cimzett, targy, "hosszú törzs " * 50, status))
    conn.commit()
    mid = cur.lastrowid
    conn.close()
    return mid


def _olvas(get_db, cimzett):
    conn = get_db()
    conn.execute("UPDATE messages SET status = 'read' WHERE recipient = ?", (cimzett,))
    conn.commit()
    conn.close()


def test_nincs_olvasatlan_nincs_jelzo(get_db):
    assert postajelzo.allapot(get_db, "web-claus") is None
    _level(get_db, "web-claus", "régi", status="read")
    assert postajelzo.allapot(get_db, "web-claus") is None


def test_a_jelzo_darabszam_legfrissebb_fejlec_kor_torzs_nelkul(get_db):
    _level(get_db, "web-claus", "#2943 válasz", ido="2026-11-30T20:37:00+00:00")
    mid = _level(get_db, "web-claus", "Re: Utazóapp — az `utazas` MCP-eszköz ÉLES", ido="2026-12-01T21:27:00+00:00")
    p = postajelzo.allapot(get_db, "web-claus", most=MOST)
    assert p["olvasatlan"] == 2 and p["legfrissebb"]["id"] == mid and p["legfrissebb"]["kuldo"] == "cli-claus"
    assert "utazas" in p["legfrissebb"]["targy"] and p["legregebbi_kora_ora"] == 27.9
    assert "hosszú törzs" not in json.dumps(p, ensure_ascii=False)
    assert p["olvasd"] == 'read_new(instance="web-claus")'


def test_mindenki_csak_a_sajat_postajat_latja_a_kommandante_kimarad(get_db):
    _level(get_db, "web-claus", "web-Claus levele")
    assert postajelzo.allapot(get_db, "YoungeReka") is None
    _level(get_db, "YoungeReka", "Réka levele")
    assert postajelzo.allapot(get_db, "YoungeReka")["legfrissebb"]["targy"] == "Réka levele"
    _level(get_db, "kommandant", "📧 Gmail: hírlevél", kuldo="capture-daemon")
    assert postajelzo.allapot(get_db, "kommandant") is None and postajelzo.allapot(get_db, "") is None


def test_json_objektumnal_elso_mezo_a_tobbi_erintetlen_mas_valasz_ele_sor():
    p = {"olvasatlan": 1}
    j = postajelzo.jelol('{"a": 1,\n "b": [1, 2]}', p)
    assert json.loads(j) == {"_posta": p, "a": 1, "b": [1, 2]} and j.endswith('"a": 1,\n "b": [1, 2]}')
    assert json.loads(postajelzo.jelol("{}", p)) == {"_posta": p}
    assert postajelzo.jelol("[1, 2]", p) == '_posta: {"olvasatlan": 1}\n\n[1, 2]'
    assert postajelzo.jelol("Üres lekérdezés.", p).startswith("_posta: ")
    assert postajelzo.jelol("{nem json", p).startswith("_posta: ")


def _szerver(get_db):
    mcp = FastMCP("proba")

    @mcp.tool()
    async def kulso_eszkoz(szerver: str = "", caller: str = "") -> str:
        return json.dumps({"talalat": 3})

    @mcp.tool()
    async def read_new(instance: str = "", caller: str = "") -> str:
        return "[]"

    mcp.add_middleware(postajelzo.build_middleware(get_db))
    return mcp


def test_az_mcp_valaszban_ott_van_olvasas_utan_eltunik(get_db):
    _level(get_db, "web-claus", "Re: Utazóapp")
    mcp = _szerver(get_db)

    async def menet():
        async with Client(mcp) as c:
            r1 = await c.call_tool("kulso_eszkoz", {"szerver": "trivago", "caller": "web-claus"})
            r_nev = await c.call_tool("kulso_eszkoz", {"szerver": "trivago"})
            r_read = await c.call_tool("read_new", {"instance": "web-claus", "caller": "web-claus"})
            _olvas(get_db, "web-claus")
            r2 = await c.call_tool("kulso_eszkoz", {"szerver": "trivago", "caller": "web-claus"})
            return r1, r_nev, r_read, r2
    r1, r_nev, r_read, r2 = asyncio.run(menet())
    v1 = json.loads(r1.content[0].text)
    assert v1["_posta"]["olvasatlan"] == 1 and v1["talalat"] == 3
    assert json.loads(r1.structured_content["result"]) == v1          # a strukturált válasz is ugyanazt mondja
    assert "_posta" not in r_nev.content[0].text                       # hívó nélkül nincs kinek jelezni
    assert r_read.content[0].text == "[]"                              # a posta saját eszközén nincs jelző
    assert json.loads(r2.content[0].text) == {"talalat": 3}            # olvasás után eltűnik


def test_a_get_status_a_legregebbi_olvasatlan_korat_is_mondja(get_db):
    _level(get_db, "web-claus", "régi", ido="2026-11-30T20:37:00+00:00")
    _level(get_db, "web-claus", "friss", ido="2026-12-02T00:28:00+00:00")
    conn = get_db()
    assert postajelzo.legregebbi_olvasatlan_ora(conn, "web-claus", most=MOST) == 27.9
    assert postajelzo.legregebbi_olvasatlan_ora(conn, "cli-claus", most=MOST) is None
    conn.close()
    import inspect
    forras = inspect.getsource(server.get_status)
    assert '"unread_legregebbi_ora": unread_kor' in forras and "legregebbi_olvasatlan_ora(conn, p)" in forras
