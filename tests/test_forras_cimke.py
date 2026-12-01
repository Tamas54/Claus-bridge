"""FORRÁS-CÍMKE (Faber #16, 12-01), hálózat nélkül.

Az eset (11-30 11:22, Bridge-üzenet #2806): „Valaki mondja már meg nekem mi a fasz az a kibaszott heti fitnesz?” A
Feldwebel kétszer azt felelte, hogy sehol nincs ilyen, közben a saját botunk küldte a „Piac-eltérés — heti fitnesz”
jelentést. A szó, a név és az előzmény 11-30-án javult (#13, #14, `_proaktiv_elozmenybe`). Ez a teszt a maradékot
nézi:
  1. A Feldwebel az előzményében a Bridge sora mögött látja, hogy azt nem ő írta, és ki küldte (modul).
  2. A küldő neve a hívási láncból jön, ha a küldő nem nevezte meg magát (a csővezeték, a keret és a teszt kimarad).
  3. A kimenő napló: a Bridge saját sorai a 30 soros vágás után is megmaradnak, a `forraskod` megtalálja őket, a
     csak-Claude sor szövegét csak Claude-modell kapja meg.
  4. A Telegram-üzenet szövege nem változik (nincs lábjegyzet).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import forras_cimke as fc
import forraskod
import futar_kliens
import piac_elteres as pe
import server
from feldwebel import eszkoz_ut
from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS_PLAFON, becsles, kor  # noqa: F401

GYOKER = Path(__file__).resolve().parent.parent
PANASZ = "Valaki mondja már meg nekem mi a fasz az a kibaszott heti fitnesz?"


def _run(c):
    return asyncio.run(c)


def _heti() -> str:
    return pe.heti_szoveg({"most": "2026-11-30T11:05:00+00:00", "ervenytelen": 0, "sorozatok": {}, "fuggo": []})


@pytest.fixture
def kuldott(monkeypatch):
    """A nyers Telegram-küldő hamis (a központi előzmény-írás a valódi `_telegram_push`-ban fut); az előzmény a `kor`
    fixture adatbázisába megy."""
    ki = []

    async def push(t):
        ki.append(t)
        return True
    monkeypatch.setattr(server, "_telegram_kuld", push)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", True)
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", "42")
    return ki


def _sorok():
    from feldwebel import get_ctx
    c = get_ctx().get_db()
    try:
        return [tuple(r) for r in c.execute("SELECT role, agent_id, content FROM telegram_history WHERE chat_id = '42' "
                                            "ORDER BY id").fetchall()]
    finally:
        c.close()


def _repo_fv(fajl: str, nev: str, torzs: str, nevter: dict):
    """Egy függvény, amelynek a kerete a repó `fajl` moduljában futónak látszik (a hívási lánc így a valós küldőt
    mutatja, ahogy élesben egy modul a közös értesítőt hívja)."""
    kod = compile(f"async def {nev}(szoveg):\n{torzs}\n", str(GYOKER / fajl), "exec")
    exec(kod, nevter)
    return nevter[nev]


# ── 1. AZ ESET: a Feldwebel látja, hogy a jelentést a piac-eltérés küldte ─────────────────────────────────────────

def test_a_panaszra_a_feldwebel_latja_ki_kuldte_a_jelentest(kor, kuldott):
    futtat, _ = kor
    heti = _heti()
    _run(server._piac_elteres_kuld(heti))
    assert kuldott == [heti]                                     # a Telegram-szöveg változatlan: nincs lábjegyzet
    p, kw = futtat(PANASZ)
    m = p["messages"]
    i = next(i for i, x in enumerate(m) if x["role"] == "assistant" and x["content"].startswith("Piac-eltérés"))
    jegyzet = m[i + 1]
    assert jegyzet["role"] == "system" and jegyzet["content"].startswith("FORRÁS (rendszer-jegyzet)")
    assert "nem te írtad" in jegyzet["content"] and "piac_elteres.py" in jegyzet["content"]
    assert "heti elszámolás" in jegyzet["content"]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)


def test_a_feldwebel_sajat_valasza_moge_nem_kerul_jegyzet(kor):
    futtat, _ = kor
    p, kw = futtat("mi a helyzet a forinttal?")
    assert not any(str(x.get("content", "")).startswith("FORRÁS (rendszer-jegyzet)") for x in p["messages"])
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON               # a tipikus kör nem drágul


# ── 2. A KÜLDŐ A HÍVÁSI LÁNCBÓL ──────────────────────────────────────────────────────────────────────────────────

def test_a_kozos_ertesitot_hivo_modul_a_kuldo(kor, kuldott, monkeypatch):
    import csatorna_bekotes
    monkeypatch.setattr(csatorna_bekotes, "elsodleges", lambda: "")          # a Telegram-út (a mai alap)
    figyel = _repo_fv("automatizmus.py", "figyel", "    await ertesit_rendes(szoveg)",
                      {"ertesit_rendes": csatorna_bekotes.ertesit_rendes})
    _run(figyel("⚙ Automatizmus: a szabály lefutott."))
    assert kuldott == ["⚙ Automatizmus: a szabály lefutott."]
    sor = _sorok()[-1]
    assert sor[1] == "proaktiv/automatizmus.figyel" + futar_kliens.CLAUDE_CSAK_JEL
    j = fc.jegyzet(sor[1])
    assert "az automatizmus.py figyel() függvénye" in j and "nem te írtad" in j


def test_a_csovezetek_atlepve_a_hivo_a_kuldo():
    nevter: dict = {"kitalal": fc.kitalal}
    _repo_fv("server.py", "_telegram_push", "    return kitalal()", nevter)          # a csővezeték kerete kimarad
    ejszaka = _repo_fv("nachtschicht.py", "ejszaka", "    return await _telegram_push(szoveg)", nevter)
    assert _run(ejszaka("x")) == "nachtschicht.ejszaka"


def test_a_megnevezett_kuldo_elsobb_a_lancnal(kor, kuldott):
    kuld = server.proaktiv_kuldo(lambda t: server._telegram_push(t), felado="kozles-figyelo", nyilvanos=True)
    ertesit = _repo_fv("kozles_figyelo.py", "ertesit", "    await kuld(szoveg)", {"kuld": kuld})
    _run(ertesit("<b>KSH</b>: ipari termelés"))
    assert _sorok()[-1][1] == "proaktiv/kozles-figyelo"


def test_teszt_keret_es_puszta_task_nem_kuldo(kor, kuldott):
    assert fc.kitalal() == ""                                    # a teszt kerete nem küldő

    async def gyoker():
        return await asyncio.get_running_loop().create_task(_kitalal_async())
    assert _run(gyoker()) == ""
    _run(server._telegram_push("jelzés"))                        # küldő nélkül: a régi „bridge” jel marad
    assert _sorok()[-1][1] == "proaktiv/bridge" + futar_kliens.CLAUDE_CSAK_JEL
    assert "nem azonosítható" in fc.jegyzet(_sorok()[-1][1])


async def _kitalal_async():
    return fc.kitalal()


# ── 3. A CÍMKE ÉS A JEGYZET ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("agent_id,modul", [
    ("proaktiv/piac-elteres", "piac_elteres.py"), ("proaktiv/kozles-figyelo:claude-csak", "kozles_figyelo.py"),
    ("proaktiv/piaci-brief", "feldwebel/market_brief.py"), ("nachtschicht:claude-csak", "nachtschicht.py"),
    ("tanulo:claude-csak", "tanulo.py"), ("feladat-ugynok:claude-csak", "feladat_ugynok.py"),
    ("feladat:claude-csak", "feladat_fokonyv.py"), ("reggeli:strategiai", "strategiai.py"),
    ("proaktiv/server._reggeli_briefing", "server.py")])
def test_a_bridge_sorainak_cimkeje(agent_id, modul):
    assert modul in fc.cimke(agent_id) and modul in fc.jegyzet(agent_id)


@pytest.mark.parametrize("agent_id", ["deepseek", "feldwebel", "kimi", "deepseek:strategiai", "deepseek:claude-csak",
                                      "", None, "leutnant"])
def test_a_feldwebel_es_az_ugynok_sora_nem_a_bridge(agent_id):
    assert fc.cimke(agent_id) == "" and fc.jegyzet(agent_id) == ""


@pytest.mark.parametrize("kuldo", sorted(fc.KULDOK))
def test_minden_ismert_kuldo_modulja_el(kuldo):
    modul, leiras = fc.KULDOK[kuldo]
    assert (GYOKER / modul).is_file(), modul
    assert leiras.strip()


def test_a_szerver_megnevezett_kuldoi_ismertek():
    assert server.PIAC_ELTERES_FELADO in fc.KULDOK
    forras = (GYOKER / "server.py").read_text(encoding="utf-8")
    assert 'felado="kozles-figyelo"' in forras and 'felado="piaci-brief"' in forras
    assert server.TANULO_FELADO in fc.SAJAT_IROK
    import nachtschicht
    assert nachtschicht.FELADO in fc.SAJAT_IROK


# ── 4. A KIMENŐ NAPLÓ ────────────────────────────────────────────────────────────────────────────────────────────

def _beir(get_db, sorok):
    """Sorok a `kor` fixture tipikus előzménye (11-22) UTÁN, másodpercenként."""
    c = get_db()
    try:
        for i, (szerep, jel, szoveg) in enumerate(sorok):
            c.execute("INSERT INTO telegram_history (chat_id, role, agent_id, content, timestamp) VALUES "
                      "('42', ?, ?, ?, ?)", (szerep, jel, szoveg, f"2026-11-25T10:00:{i:02d}+00:00"))
        c.commit()
    finally:
        c.close()


def test_a_vagas_a_bridge_sorait_megtartja(kor):
    from feldwebel import get_ctx
    from feldwebel.history import get_history, trim_history
    _beir(get_ctx().get_db, [("assistant", "proaktiv/piac-elteres", "Piac-eltérés — heti fitnesz (árnyék-mód)"),
                             ("assistant", "nachtschicht:claude-csak", "🌙 NACHTSCHICHT — 3 tétel kész")]
          + [("user" if i % 2 else "assistant", "deepseek", f"sor {i}") for i in range(40)])
    trim_history("42", max_entries=30)
    s = _sorok()
    assert len(s) == 32, len(s)                                  # a legutóbbi 30 + a Bridge két régebbi sora
    assert {"proaktiv/piac-elteres", "nachtschicht:claude-csak"} <= {a for _, a, _ in s}
    assert [c for _, _, c in s[2:]] == [f"sor {i}" for i in range(10, 40)]
    ablak = [m["content"] for m in get_history("42", limit=8)]
    assert ablak == [f"sor {i}" for i in range(32, 40)]          # a Feldwebel ablaka nem nő
    trim_history("42", max_entries=30, bridge_megtart=0)          # megtartás nélkül: a régi vágás
    assert [c for _, _, c in _sorok()] == [f"sor {i}" for i in range(10, 40)]


def test_a_naplo_megtalalja_a_regi_jelentest_es_a_kuldot(kor):
    from feldwebel import get_ctx
    get_db = get_ctx().get_db
    _beir(get_db, [("assistant", "proaktiv/piac-elteres", "<b>Piac-eltérés — heti fitnesz</b> (árnyék-mód)"),
                   ("assistant", "proaktiv/bridge:claude-csak", "Laci levele: a heti fitnesz-edzés holnap 10-kor"),
                   ("assistant", "deepseek", "Nem tudom, mi az a heti fitnesz.")])
    r = fc.naplo_keres(get_db, "heti FITNESZ")
    assert r["talalat"] == 2                                     # a Feldwebel saját válasza nem a Bridge kimenő üzenete
    assert "piac_elteres.py" in r["szoveg"] and "„Piac-eltérés — heti fitnesz (árnyék-mód)”" in r["szoveg"]
    assert "Laci levele" not in r["szoveg"] and "csak Claude-modell látja" in r["szoveg"]
    assert "Laci levele" in fc.naplo_keres(get_db, "heti fitnesz", claude=True)["szoveg"]
    assert fc.naplo_keres(get_db, "piac-eltérés")["talalat"] == 1     # a küldő nevére is
    assert fc.naplo_keres(get_db, "kamatdöntés") == {"talalat": 0, "szoveg": ""}
    assert fc.naplo_keres(lambda: (_ for _ in ()).throw(RuntimeError("nincs tábla")), "fitnesz")["talalat"] == 0


def test_a_forraskod_eszkoz_a_kimeno_naplot_is_mutatja(kor, kuldott):
    from feldwebel import get_ctx, responder
    _run(server._piac_elteres_kuld(_heti()))
    r = json.loads(_run(responder._execute_tool_nyers("forraskod", {"kifejezes": "heti elszámolás"}, get_ctx(),
                                                      modell="claude-haiku-5-5")))
    assert r["osszes"] >= 1 and "piac_elteres.py" in r["eredmeny"]
    assert r["kimeno_talalat"] == 1 and "piac_elteres.py" in r["kimeno"] and "UTC — küldő:" in r["kimeno"]
    # csak a naplóban van találat: a kör attól is csak Claude-dal megy
    assert forraskod.tartalom("forraskod", json.dumps({"osszes": 0, "kimeno_talalat": 1}))


def test_a_naplo_hibaja_a_forraskeresest_nem_allitja_meg():
    def hibas(_):
        raise RuntimeError("nincs adatbázis")
    r = json.loads(_run(forraskod.eszkoz({"kifejezes": "heti elszámolás"}, naplo=hibas)))
    assert r["osszes"] >= 1 and "kimeno" not in r


@pytest.mark.parametrize("szoveg", ["ki küldte ezt?", "Ezt meg ki küldte?", "honnan jött ez az üzenet?", PANASZ])
def test_a_ki_kuldte_kerdes_a_forraskodot_tolti_elo(szoveg):
    assert eszkoz_ut.forraskod_szandek(szoveg)
