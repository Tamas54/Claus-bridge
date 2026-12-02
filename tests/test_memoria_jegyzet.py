"""12-02 — A MEMÓRIA A MI RENDSZERÜNKÖN (tanulókör csomag, memoria_jegyzet.py + memoria_mag + beszelgetes_kereso).

(e) a tartós tanulság a MI jegyzetformánkban: frontmatter, Why / How to apply, `[[kapcsolatok]]` · a mindig-promptban
blokk a mi indexünk mintája · a kezdőtartalom a MEMORY.md két szakaszából, determinisztikusan (élesben nem fut) · az
export a tudásbázis gyűjtőjének · zár, archiválás, visszavonás · (f) a keresés előbb a tudásbázis, a futár kiesésekor
a Bridge-index, és megmondja, honnan jött.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

import beszelgetes_kereso as B
import memoria_jegyzet as J
import memoria_mag as M


@pytest.fixture(autouse=True)
def tarak(monkeypatch):
    monkeypatch.delenv("MEMORIA_MAG", raising=False)
    jt, mt = J.MemJegyzettar(), M.MemTar()
    J.tar_beallit(jt)
    M.tar_beallit(mt)
    M._TANULO_TAR.clear()
    B._FUTAR_ALLAPOT.update(kiesett=0.0, ok="")
    yield jt, mt
    J.tar_beallit(None)
    M.tar_beallit(None)
    M._TANULO_TAR.clear()
    B._FUTAR_ALLAPOT.update(kiesett=0.0, ok="")


FEEDBACK = {"type": "feedback", "name": "feedback_rovid_piaci_osszefoglalo",
            "description": "A piaci összefoglaló legfeljebb öt sor, számmal kezdve.",
            "body": "A Kommandant a hosszú összefoglalót nem olvassa végig.\n\n**Why:** „ne így, rövidebben” (a "
                    "beszélgetésben).\n\n**How to apply:** minden piaci összefoglalónál: öt sor, az első a szám.",
            "links": ["feedback_ne_labjegyzetelj"]}


# ── (e) a jegyzetforma ─────────────────────────────────────────────────────────────────────────────────────────────

def test_e_a_tanulsag_jegyzetformaban_kapcsolatokkal(tarak):
    jt, mt = tarak
    r = M.tanulokor_memoria([{"action": "add", "content": "Piaci összefoglaló: öt sor, számmal kezdve.",
                              "note": FEEDBACK}], cel="user", gazda="kommandant", ki="tanulokor/feldwebel",
                            munkamenet="telegram:42", uj_kor=True)
    assert r["success"] is True and r["notes_written"] == ["feedback_rovid_piaci_osszefoglalo"]
    assert mt.olvas("user", "kommandant")[0] == [
        "Piaci összefoglaló: öt sor, számmal kezdve. [[feedback_rovid_piaci_osszefoglalo]]"]
    j = jt.olvas("kommandant", "feedback_rovid_piaci_osszefoglalo")
    szoveg = J.md(j)
    assert szoveg.startswith("---\nname: feedback-rovid-piaci-osszefoglalo\ndescription: \"A piaci")
    assert "  type: feedback" in szoveg and "  originSessionId: telegram:42" in szoveg
    assert "**Why:**" in szoveg and "**How to apply:**" in szoveg and "[[feedback_ne_labjegyzetelj]]" in szoveg
    # a visszaolvasás ugyanazt adja, mint a gépi memória gyűjtője (frontmatter → név, leírás, típus, linkek)
    vissza = J.md_bol(szoveg, "feedback_rovid_piaci_osszefoglalo.md")
    assert (vissza["tipus"], vissza["kapcsolatok"]) == ("feedback", ["feedback_ne_labjegyzetelj"])
    # a jegyzet olvasható a címéből vagy a nevéből
    o = M.tanulokor_memoria(None, action="view", read_note="feedback_rovid_piaci_osszefoglalo", cel="user",
                            gazda="kommandant", ki="tanulokor")
    assert o["success"] is True and "**How to apply:**" in o["note"]


def test_feedback_jegyzet_why_how_nelkul_elutasitva_es_semmi_nem_irodik(tarak):
    jt, mt = tarak
    rossz = {**FEEDBACK, "body": "Rövidebben kéri."}
    r = M.tanulokor_memoria([{"action": "add", "content": "Rövidebben.", "note": rossz}], cel="user",
                            gazda="kommandant", ki="tanulokor", uj_kor=True)
    assert r["success"] is False and "**Why:**" in r["error"] and "Nothing was written" in r["error"]
    assert mt.olvas("user", "kommandant")[0] == [] and jt.lista("kommandant") == []


def test_note_nelkuli_add_automatikus_jegyzet_es_a_kidobott_bejegyzes_jegyzete_megmarad(tarak):
    jt, mt = tarak
    st = M.uj_tar(ember="", ugynok="feldwebel", ki="feldwebel", forras="feldwebel")
    r = M.memory_jegyzettel(st, target="memory", operations=[{"action": "add", "content": "A kassza-API lassú."}])
    assert r["success"] and jt.olvas("kommandant", r["notes_written"][0])["tipus"] == "reference"
    bej = mt.olvas("memory", "feldwebel")[0][0]
    r = M.memory_jegyzettel(st, target="memory", operations=[{"action": "remove", "old_text": "kassza-API"}])
    assert r["success"] and mt.olvas("memory", "feldwebel")[0] == []
    assert J.keres("kommandant", J.linkek(bej)[0]) is not None        # a jegyzet kereshető marad


def test_a_mindig_promptban_blokk_a_mi_indexunk(tarak):
    jt, mt = tarak
    mt.modosit("user", "kommandant", lambda r, z: (["⛔ FELADATORIENTÁLT RENDSZER", "Kommandant: így szólítsd"], z))
    szoveg = M.blokk("feldwebel", "42", claude_kor=True)
    assert "## Ki a Kommandant, mit vár (USER)" in szoveg and "\n- ⛔ FELADATORIENTÁLT RENDSZER\n" in szoveg
    assert "read_note" in szoveg and szoveg.startswith(M.JEL_ELEJE)


def test_zar_archivalas_visszavonas(tarak):
    jt, _ = tarak
    j, azon = J.ir("kommandant", {"nev": "feedback_x_teszt", "tipus": "feedback", "leiras": "Egy teszt tanulság.",
                                  "torzs": "**Why:** mert.\n**How to apply:** mindig."}, ki="tanulokor",
                   forras="tanulokor")
    assert j["verzio"] == 1 and azon
    J.ir("kommandant", {**j, "leiras": "Átírt tanulság szövege."}, ki="tanulokor", forras="tanulokor")
    ok, _ = J.visszavon(J.tar().naplo(nev="feedback_x_teszt")[0]["id"])
    assert ok and jt.olvas("kommandant", "feedback_x_teszt")["leiras"] == "Egy teszt tanulság."
    J.ir("kommandant", {"nev": "user_kommandant_sajat", "tipus": "user", "leiras": "A Kommandant saját sora."},
         ki="kommandant", forras="kommandant")
    with pytest.raises(J.JegyzetHiba, match="Refusing to change note"):
        J.ir("kommandant", {"nev": "user_kommandant_sajat", "tipus": "user", "leiras": "Ügynök írná át."},
             ki="tanulokor", forras="tanulokor")
    J.archival("kommandant", "feedback_x_teszt", ki="kurator", forras="kurator")
    assert J.keres("kommandant", "feedback_x_teszt") is None
    assert jt.olvas("kommandant", "feedback_x_teszt")["allapot"] == "archivalt"      # nem törlődött


def test_export_a_tudasbazis_gyujtojenek(tarak, tmp_path):
    J.ir("kommandant", {"nev": "feedback_export_proba", "tipus": "feedback", "leiras": "Exportálandó tanulság.",
                        "torzs": "**Why:** x.\n**How to apply:** y.", "kapcsolatok": ["user_alias_and_pupak"]},
         ki="tanulokor", forras="tanulokor")
    J.tar().modosit("kommandant", "feedback_atemelt", lambda r: {
        "nev": "feedback_atemelt", "tipus": "feedback", "leiras": "A gépi memóriából jött.", "torzs": "x",
        "kapcsolatok": [], "forras": "atemelt", "allapot": "aktiv", "modositva": "2026-12-02T00:00:00+00:00"},
        ki="atemelo", forras="atemelt", muvelet="ir")
    irt = J.export(tmp_path)
    assert irt == ["feedback_export_proba.md"]           # az átemelt kimarad: a gépi memóriában már megvan
    szoveg = (tmp_path / "feedback_export_proba.md").read_text(encoding="utf-8")
    assert "[[user_alias_and_pupak]]" in szoveg and "  type: feedback" in szoveg


# ── a kezdőtartalom a MEMORY.md-ből (determinisztikus; élesben cli-Claus indítja) ──────────────────────────────────

MEMORY_MD = """# Ki kicsoda
- [Kommandant + Pupák/Claus](user_alias.md) user = „Kommandant”, Claude = „Claus” · [Réka](user_reka.md) unokahúg
- [Viri](kapcsolat_viri.md) cserkész-kapcsolat
- [Magyarul válaszolj](feedback_magyarul.md) a Kommandantnak MAGYARUL

# ⛔ ALAPELVEK (Kommandant: „EZ ALAPELV!”)
- [⛔ JÓ LEGYEN AZ EMBEREKNEK](feedback_jo.md) FŐ ALAPELV
- [⛔ FELADATORIENTÁLT RENDSZER](feedback_feladat.md) ALAPELV (11-24)
- [⛔ HOSSZÚ ELV](feedback_hosszu.md) leírás

# Egyéb
- [Nem ide tartozik](project_x.md) más szakasz
"""
FAJLOK = {
    "user_alias.md": "---\nname: User alias\ndescription: a Kommandant és Pupák\ntype: user\n---\nKommandant vagyok.",
    "user_reka.md": "---\nname: reka\ndescription: unokahúg\ntype: user\n---\nRéka.",
    "kapcsolat_viri.md": "---\nname: viri\ndescription: cserkész\nmetadata:\n  type: reference\n---\nViri.",
    "feedback_magyarul.md": "---\nname: m\ndescription: magyarul\nmetadata:\n  type: feedback\n---\nMagyarul.",
    "feedback_jo.md": "---\nname: jo\ndescription: \"jó legyen\"\nmetadata:\n  type: feedback\n---\n**Why:** a.\n"
                      "**How to apply:** b. [[feedback_feladat]]",
    "feedback_feladat.md": "---\nname: f\ndescription: feladatorientált\nmetadata:\n  type: feedback\n---\nVégrehajt.",
    "feedback_hosszu.md": "---\nname: h\ndescription: hosszú\nmetadata:\n  type: feedback\n---\nHosszú.",
}


def test_atemeles_terve_determinisztikus_es_a_plafon_alatt():
    t1 = J.atemel_terv(MEMORY_MD, FAJLOK.get, limit=120, ki_keret=80)
    t2 = J.atemel_terv(MEMORY_MD, FAJLOK.get, limit=120, ki_keret=80)
    assert t1 == t2                                                     # determinisztikus
    assert [j["nev"] for j in t1["jegyzetek"]] == ["user_alias", "user_reka", "kapcsolat_viri", "feedback_magyarul",
                                                  "feedback_jo", "feedback_feladat", "feedback_hosszu"]
    assert all(j["forras"] == "atemelt" for j in t1["jegyzetek"]) and "project_x" not in str(t1)
    # a sor alanya kerül a promptba (Réka a Kommandant sorában kapcsolódó jegyzet), a kapcsolat (reference) nem
    assert t1["user_bejegyzesek"][0].startswith("Kommandant + Pupák/Claus: user =")
    assert not any("Réka" in b or "Viri" in b for b in t1["user_bejegyzesek"])
    assert t1["karakter"] <= 120 and t1["kimaradt"]                    # ami nem fér, kimarad — nincs csonkolás
    teljes = J.atemel_terv(MEMORY_MD, FAJLOK.get)
    assert "⛔ JÓ LEGYEN AZ EMBEREKNEK" in teljes["user_bejegyzesek"] and not teljes["kimaradt"]


def test_atemeles_elesben_csak_kerdesre_ir(tmp_path, tarak):
    jt, mt = tarak
    (tmp_path / "MEMORY.md").write_text(MEMORY_MD, encoding="utf-8")
    for f, sz in FAJLOK.items():
        (tmp_path / f).write_text(sz, encoding="utf-8")
    terv = J.atemel(tmp_path / "MEMORY.md")
    assert terv["eles"] is False and jt.lista("kommandant") == [] and mt.olvas("user", "kommandant")[0] == []
    r = J.atemel(tmp_path / "MEMORY.md", eles=True)
    assert len(r["irt_jegyzetek"]) == 7 and not r["hibas"]
    assert mt.olvas("user", "kommandant")[0] == r["user_bejegyzesek"]
    # az átemelt jegyzet zárolt az ügynök elől, és a bejegyzés címéből olvasható
    o = M.tanulokor_memoria(None, action="view", read_note="⛔ FELADATORIENTÁLT RENDSZER", cel="user",
                            gazda="kommandant", ki="tanulokor")
    assert o["success"] and o["locked"] and o["name"] == "feedback_feladat"


# ── (f) a keresés: előbb a tudásbázis, a futár kiesésekor a Bridge-index, kimondva ─────────────────────────────────

def _ir_uzenetek(get_db, sorok):
    conn = get_db()
    for ts, kuldo, cimzett, szoveg in sorok:
        conn.execute("INSERT INTO messages (sender, recipient, message, timestamp, subject) VALUES (?, ?, ?, ?, '')",
                     (kuldo, cimzett, szoveg, ts))
    conn.commit()
    conn.close()


@pytest.fixture
def kereso(get_db, monkeypatch):
    import futar_kliens
    B.index_beallit(B.MemIndex())
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)
    most = time.time()
    friss = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(most - 60))
    _ir_uzenetek(get_db, [("2026-11-02T08:00:00+00:00", "kommandant", "bridge", "a forint árfolyama régen"),
                          (friss, "kommandant", "bridge", "a forint árfolyama ma reggel")])
    yield get_db, most
    B.index_beallit(None)


def test_f_elobb_a_tudasbazis_mellette_a_friss_bridge_uzenet(kereso):
    get_db, most = kereso
    hivasok = []

    async def futar(muvelet, param, **kw):
        hivasok.append((muvelet, param))
        return json.dumps({"forras": "a Kommandant tudásbázisa (a gépén)", "valasz": "[atirat] forint 11-02", "mp": 1})
    r = asyncio.run(B.kereses_async({"query": "forint árfolyam"}, modell="claude-sonnet-5-5", get_db=get_db,
                                    futar=futar, most=most, aktualis_szal=""))
    assert hivasok[0][0] == "tudasbazis" and set(hivasok[0][1]["szurok"]) == set(B.KB_SZUROK)
    assert r["forras"] == "tudasbazis+bridge_index" and r["forrasok"][0]["forras"] == "tudasbazis"
    friss = r["forrasok"][1]
    assert friss["miert"].startswith("friss") and friss["eredmeny"]["count"] == 1      # csak a ma reggeli
    assert "ma reggel" in json.dumps(friss["eredmeny"], ensure_ascii=False)
    assert "Előbb a tudásbázisban" in r["forras_megjegyzes"]


def test_f_a_futar_kiesesekor_a_bridge_index_es_kimondja(kereso):
    get_db, most = kereso
    import futar_kliens
    n = {"db": 0}

    async def halott(muvelet, param, **kw):
        n["db"] += 1
        return json.dumps({"error": futar_kliens.NEM_ELERHETO})
    r = asyncio.run(B.kereses_async({"query": "forint"}, modell="claude-sonnet-5-5", get_db=get_db, futar=halott,
                                    most=most, aktualis_szal=""))
    assert r["forras"] == "bridge_index" and r["forrasok"][0]["miert"].startswith("tartalék")
    assert r["forrasok"][0]["eredmeny"]["count"] == 2 and "nem érhető el" in r["forras_megjegyzes"]
    # a következő kérdésnél a kikapcsolt gépre nem várunk újra (10 percig)
    asyncio.run(B.kereses_async({"query": "forint"}, modell="claude-sonnet-5-5", get_db=get_db, futar=halott,
                                most=most + 30, aktualis_szal=""))
    assert n["db"] == 1
    # nem Claude-kör: a tudásbázist meg sem kérdezi
    r = asyncio.run(B.kereses_async({"query": "forint"}, modell="deepseek-ai/DeepSeek-V4.1-Flash", get_db=get_db,
                                    futar=halott, most=most + 3600, aktualis_szal=""))
    assert n["db"] == 1 and r["forras"] == "bridge_index"
