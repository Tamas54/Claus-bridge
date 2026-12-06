"""SZÁLLÁSKÉPEK (12-01 este, Bari-próba). A Kommandant: „na meg látni kéne képeket” — és a Telegramra ment
ügynök-üzenetről: „értékelhetetlen”. A Trivago-válasz (57 ezer karakter, 15 ezres sapka) tömörítve, képpel és rövid
linkkel megy az ügynöknek; a jelentés Markdown-képeit a kabin a saját továbbítóján át mutatja, a Telegram albumként
kapja. A továbbító csak engedett kép-CDN-ről tölt (nem nyitott proxy)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import kepek
import kulso_mcp
from tests.test_ui_kabin import db  # noqa: F401 — pytest-fixture

ADAT = Path(__file__).parent / "adat" / "utazas"
KEP = ("https://imgcy.trivago.com/c_fill,d_dummy.jpeg,e_sharpen:60,f_auto,h_533,q_70,w_800/partner-images/d3/4f/"
       "6f6499b722e8fd7100a5870b037f3d92b3a7716da698b22532463b56a5a9")


def test_trivago_valasz_tomoren_kepekkel_es_rovid_linkkel():
    sc = json.loads((ADAT / "trivago_bari_0305.json").read_text(encoding="utf-8"))
    nyers = json.dumps(sc, ensure_ascii=False)
    t = kulso_mcp.trivago_tomor(sc)
    j = json.loads(t)
    assert j["talalat"] == 25 and len(j["szallasok"]) == 25 and "levagva" not in j
    assert len(t) <= kulso_mcp.TRIVAGO_MAX_KAR and len(t) < len(nyers) * 0.6
    assert "system_message" not in t and "Do NOT add a markdown image" not in t
    elso = j["szallasok"][0]
    assert elso["kep"].startswith("https://imgcy.trivago.com/") and "w_800" in elso["kep"]
    link = elso["ajanlatok"][0]["link"]
    assert "cds=" not in link and "dr-20270305-20270310" in link and len(link) < 220
    # az ajánlatok ár szerint, a legolcsóbbnál link, a többinél nincs
    for s in j["szallasok"]:
        arak = [kulso_mcp._ar_szam(a["teljes_ar"]) for a in s["ajanlatok"]]
        assert arak == sorted(arak)
        assert all("link" not in a for a in s["ajanlatok"][1:])
    assert "[![" in j["megjegyzes"] and "Booking" in j["megjegyzes"]


def test_trivago_tomor_a_hosszt_tartja():
    sc = json.loads((ADAT / "trivago_bari_0305.json").read_text(encoding="utf-8"))
    j = json.loads(kulso_mcp.trivago_tomor(sc, max_kar=6000))
    assert 0 < len(j["szallasok"]) < 25 and "lemaradt" in j["levagva"]


def test_kepek_ki_csak_engedett_cdn_rol_sorrendben():
    md = (f"Ajánlat\n[![Apulia 35 · 9,1 (692) · 117 288 Ft]({KEP})](https://www.trivago.hu/hu/lm/x?search=1)\n"
          f"![Másik]({KEP})\n"                                     # ismétlés: kimarad
          "![Booking](https://cf.bstatic.com/xdata/images/hotel/max500/1.jpg?k=a)\n"
          "![Rossz](https://evil.example.com/kep.jpg)\n"
          "![Belső](https://169.254.169.254/latest/meta-data)\n"
          "![http](http://imgcy.trivago.com/x.jpg)\n")
    k = kepek.kepek_ki(md)
    assert [x["alt"] for x in k] == ["Apulia 35 · 9,1 (692) · 117 288 Ft", "Booking"]
    assert k[0]["link"] == "https://www.trivago.hu/hu/lm/x?search=1" and k[1]["link"] == ""
    assert kepek.felirat(k[0]).startswith('<a href="https://www.trivago.hu/') and kepek.felirat(k[1]) == "Booking"
    assert kepek.felirat({"alt": "<b>x</b>", "link": "javascript:alert(1)"}) == "&lt;b&gt;x&lt;/b&gt;"


@pytest.mark.parametrize("url,ok", [
    (KEP, True), ("https://cf.bstatic.com/x.jpg", True), ("https://a0.muscache.com/im/x.jpg", True),
    ("https://imgcy.trivago.com.evil.com/x.jpg", False), ("https://evilbstatic.com/x.jpg", False),
    ("http://cf.bstatic.com/x.jpg", False), ("https://cf.bstatic.com:8443/x.jpg", False),
    ("https://user@cf.bstatic.com/x.jpg", False), ("file:///etc/passwd", False), ("", False)])
def test_engedett_host(url, ok):
    assert kepek.engedett(url) is ok


def test_letolt_nem_engedett_hostot_meg_sem_probal(monkeypatch):
    import httpx

    def tilos(*_a, **_k):
        raise AssertionError("nem engedett hostra nem mehet kérés")
    monkeypatch.setattr(httpx, "AsyncClient", tilos)
    assert asyncio.run(kepek.letolt("https://evil.example.com/x.jpg")) is None


def test_kabin_kep_tovabbito(db, monkeypatch):
    from tests.test_ui_kabin import _app, _keres
    kert = []

    async def letolt(u):
        kert.append(u)
        return b"\xff\xd8\xff kep", "image/jpeg"
    monkeypatch.setattr(kepek, "letolt", letolt)
    app, _ = _app(db)
    r = asyncio.run(_keres(app, "GET", f"/api/ui/kep?u={KEP}"))
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content.startswith(b"\xff\xd8")
    assert "max-age" in r.headers["cache-control"] and kert == [KEP]
    assert asyncio.run(_keres(app, "GET", "/api/ui/kep?u=https://evil.example.com/x.jpg")).status_code == 400
    assert asyncio.run(_keres(app, "GET", f"/api/ui/kep?u={KEP}", suti=False)).status_code == 401
    assert kert == [KEP]


def test_kabin_md_kep_a_tovabbiton_at():
    js = (Path(__file__).parent.parent / "static" / "app" / "app.js").read_text(encoding="utf-8")
    assert "/api/ui/kep?u=${encodeURIComponent(" in js and 'class="md-kep"' in js
    css = (Path(__file__).parent.parent / "static" / "app" / "app.css").read_text(encoding="utf-8")
    assert ".md-kep " in css or ".md-kep{" in css


def test_feladat_ugynok_a_kepeket_a_telegramra_kuldi():
    import inspect

    import feladat_ugynok
    import server
    assert "telegram_kepek" in inspect.signature(feladat_ugynok._futas_egy).parameters   # 12-06: a futás törzse
    forras = inspect.getsource(server._feladat_ugynok_bekot)
    assert "telegram_kepek=_telegram_kepek" in forras
    assert "[![" in feladat_ugynok.SZABALYOK and "Telegram" in feladat_ugynok.SZABALYOK


def test_telegram_album_letoltott_kepekkel(monkeypatch):
    import server
    hivasok = []

    class Valasz:
        status_code = 200
        text = "ok"

    class Kliens:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, files=None, **_):
            hivasok.append((url.rsplit("/", 1)[-1], data, sorted(files or {})))
            return Valasz()

    async def letolt(u):
        return (b"jpg", "image/jpeg") if "jo" in u else None
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", Kliens)
    monkeypatch.setattr(kepek, "letolt", letolt)
    monkeypatch.setattr(server, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", "1")
    db_ = asyncio.run(server._telegram_kepek([
        {"alt": "A · 9,1", "kep": "https://cf.bstatic.com/jo1.jpg", "link": "https://www.booking.com/a"},
        {"alt": "B", "kep": "https://cf.bstatic.com/rossz.jpg", "link": ""},
        {"alt": "C", "kep": "https://cf.bstatic.com/jo2.jpg", "link": ""}]))
    assert db_ == 2 and hivasok[0][0] == "sendMediaGroup" and hivasok[0][2] == ["k0", "k1"]
    media = json.loads(hivasok[0][1]["media"])
    assert media[0]["caption"] == '<a href="https://www.booking.com/a">A · 9,1</a>' and media[1]["caption"] == "C"
    assert asyncio.run(server._telegram_kepek([])) == 0


def test_a_szintezis_eszkozzel_fut_es_a_szandek_utan_zaro_kor(monkeypatch):
    """#622 (Bari, Pyramid): a Kimi szintézise a körök végén szándék volt („Most … indítom a radius-szálláskeresést”).
    A Kommandant: „de miért fut eszköz nélkül PUPÁK???” — a szintézis eszközt kap (a hiányt pótolja), több kört, és ha
    a vége szándék maradt, egy záró kört eszköz nélkül, az eddigi eszköz-eredményekkel."""
    import server
    assert server.SZINTEZIS_KOROK >= 4 and "PÓTOLD" in server.SYNTHESIS_NO_TOOLS_DIRECTIVE
    assert "TILTVA" not in server.SYNTHESIS_NO_TOOLS_DIRECTIVE
    kimi = ("A repjegyek megerősítve mindkét forrásból: márc. 5→9. = 17 754 Ft/fő. Most Barinak a belvárosi "
            "koordinátáit lekérve indítom a radius-szálláskeresést a 4 és a 7 éjszakás variánsra.\n\n---\n"
            "_[A FELADAT ÖSSZESEN: 13 modellhívás]_")
    assert server.csak_szandek(kimi)
    assert not server.csak_szandek("## Javaslat\nMárc. 5–9., Ryanair 17 755 Ft/fő, JR Oriente 203 890 Ft. " * 40)
    assert not server.csak_szandek("Javaslat: márc. 5–9., 2 főre 239 398 Ft. A szállást Bookingon ellenőriztem.")
    hivasok = []

    async def futtat(model_id, messages, max_rounds=4, max_tokens=8000):
        hivasok.append((max_rounds, messages[-1]["content"][:40]))
        messages.append({"role": "user", "content": "Tool eredmények: szállás X 9,1"})
        return kimi if len(hivasok) == 1 else "## Végleges szintézis\nMárc. 5–9., X szállás, 239 398 Ft."
    monkeypatch.setattr(server, "_run_agent_with_tools", futtat)
    ki = asyncio.run(server._szintezis_futtat("kimi", [{"role": "user", "content": "FELADAT"}]))
    assert ki.startswith("## Végleges") and hivasok[0][0] == server.SZINTEZIS_KOROK and hivasok[1][0] == 1
    assert hivasok[1][1].startswith("Az eszközköreid elfogytak")
    src = __import__("inspect").getsource(server)
    assert src.count("_szintezis_futtat(") == 3            # definíció + broadcast + dispatch


def test_szandek_es_engedelykeres_felismerese_623():
    """#623: a Kimi al-agent „Jó így, ha folytatom? … Kérlek jelezd, hogy folytathatjam-e” — a szintézis „Nincs
    arbitrazs lehetőség … Még egy fontos dolgot leellenőrzök” (150 jel). Mindkettő záró kört kap."""
    import server
    kimi = (Path(__file__).parent / "adat" / "utazas" / "kimi_engedelykeres_623.txt").read_text(encoding="utf-8")
    assert server.csak_szandek(kimi)
    assert server.csak_szandek("Nincs arbitrazs lehetőség erre a szállásra. Még egy fontos dolgot leellenőrzök: a "
                               "korábbi Trivago-árakat.\n\n---\n_[A FELADAT ÖSSZESEN: 15 modellhívás]_")
    hosszu_jo = ("## Javaslat\nMárc. 5–9., Ryanair 17 754 Ft/fő, Barirooms – Crisanzio Suites 117 503 Ft, összesen "
                 "153 011 Ft 2 főre. ") * 30 + "A repülőtér ~8 km a központtól, busszal 15–20 perc."
    assert not server.csak_szandek(hosszu_jo)


def test_rovid_szintezis_zaro_kort_kap(monkeypatch):
    import server
    hivasok = []

    async def futtat(model_id, messages, max_rounds=4, max_tokens=8000):
        hivasok.append(max_rounds)
        return "Rendben." if len(hivasok) == 1 else "## Szintézis\n" + "Márc. 5–9., 153 011 Ft. " * 40
    monkeypatch.setattr(server, "_run_agent_with_tools", futtat)
    ki = asyncio.run(server._szintezis_futtat("kimi", [{"role": "user", "content": "FELADAT"}]))
    assert ki.startswith("## Szintézis") and hivasok == [server.SZINTEZIS_KOROK, 1]


def test_broadcast_al_agent_tobb_eszkozkort_kap():
    import inspect

    import server
    src = inspect.getsource(server)
    assert server.BROADCAST_ESZKOZ_KOROK >= 4
    assert "for kor in range(2, BROADCAST_ESZKOZ_KOROK + 1):" in src
    assert "ne kérj engedélyt, ne kérdezd meg, folytathatod-e" in src


def test_gondolkodas_szivargas_624():
    """#624: a szintézis a Kimi angol gondolkodása lett („Kimi needs to respond with a final Hungarian synthesis…”)."""
    import server
    ADAT2 = Path(__file__).parent / "adat"
    szivarog = (ADAT2 / "szintezis_gondolkodas_szivargas_624.txt").read_text(encoding="utf-8")
    jo = (ADAT2 / "szintezis_jo_magyar_624.txt").read_text(encoding="utf-8")
    assert server.gondolkodas_szivargas(szivarog) and not server.gondolkodas_szivargas(jo)
    assert server._classify_agent_result(szivarog)[0] != "ok" and server._classify_agent_result(jo)[0] == "ok"


def test_szivargas_utan_zaro_kor_es_ha_az_is_az_akkor_kovetkezo_modell(monkeypatch):
    import server
    ADAT2 = Path(__file__).parent / "adat"
    szivarog = (ADAT2 / "szintezis_gondolkodas_szivargas_624.txt").read_text(encoding="utf-8")
    jo = (ADAT2 / "szintezis_jo_magyar_624.txt").read_text(encoding="utf-8")
    hivasok = []

    async def futtat(model_id, messages, max_rounds=4, max_tokens=8000):
        hivasok.append((max_rounds, max_tokens, messages[-1]["content"][-60:]))
        return szivarog if len(hivasok) == 1 else jo
    monkeypatch.setattr(server, "_run_agent_with_tools", futtat)
    assert asyncio.run(server._szintezis_futtat("kimi", [{"role": "user", "content": "F"}])) == jo
    assert hivasok[1][0] == 1 and hivasok[1][1] == server.SZINTEZIS_ZARO_TOKEN and "NE írd ki" in hivasok[1][2]

    hivasok.clear()

    async def mindig_szivarog(model_id, messages, max_rounds=4, max_tokens=8000):
        hivasok.append(1)
        return szivarog
    monkeypatch.setattr(server, "_run_agent_with_tools", mindig_szivarog)
    assert asyncio.run(server._szintezis_futtat("kimi", [{"role": "user", "content": "F"}])) == ""
    assert len(hivasok) == 2
