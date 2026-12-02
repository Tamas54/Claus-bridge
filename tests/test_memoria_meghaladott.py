"""A MEGHALADOTT MEMÓRIA HÁTRÉBB (2026-12-02, kepessegek.py): a `shared_memory` régi, „MEGHALADOTT (…) — a mai állapot:
<kulcs>” jelölésű bejegyzése megmarad (a régi gondolat is számít), de a `search_memory` találatai és a `read_memory` /
`list_memory` listái a friss mögé sorolják. Az eset: a Leutnant a 08-29-i SIaBot-leírásból mutatta be a rendszert."""
from __future__ import annotations

import asyncio
import json


def _run(c):
    return asyncio.run(c)


def test_a_meghaladott_bejegyzes_a_keresesben_es_a_listaban_hatrebb(tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(server, "DB_PATH", str(tmp_path / "m.db"))
    server.init_db()
    c = server.get_db()
    # a régi több találatot ad (FTS-rangban elöl lenne), a friss kevesebbet
    server.memoria_ir(c, "regi_siabot", "MEGHALADOTT (12-02) — a mai állapot: uj_siabot\n\nSIaBot siabot siabot "
                                        "siabot: az OpenMausBot forkja, 89 tool", category="decision", updated_by="t")
    server.memoria_ir(c, "uj_siabot", "A mai SIABOT a Claus Bridge (siabot)", category="decision", updated_by="t")
    server.memoria_ir(c, "masik_regi", "siabot siabot siabot siabot — régi, de nem meghaladott", category="decision",
                      updated_by="t")
    c.commit()
    c.close()
    talalat = [r["key"] for r in json.loads(_run(server.search_memory("siabot", caller="cli-claus")))]
    assert talalat[-1] == "regi_siabot" and set(talalat) == {"regi_siabot", "uj_siabot", "masik_regi"}
    lista = [r["key"] for r in json.loads(_run(server.read_memory(caller="cli-claus")))]
    assert lista[-1] == "regi_siabot"
    lista = [r["key"] for r in json.loads(_run(server.list_memory(category="decision", caller="cli-claus")))]
    assert lista[-1] == "regi_siabot"
