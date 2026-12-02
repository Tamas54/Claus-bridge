"""A HERMES-SKILLEK (web-Claus #3382, 3. pont; 2026-12-02) — a 44 bemásolt skill őre. Hálózat nincs, csak fájlok.

MIT ŐRIZ
--------
  * pontosan a 44 kért skill van bent, `utmutatok_hermes/<kategória>/<név>/` alatt, a Hermes-szerkezetben;
  * a SKILL.md frontmattere a 0. bájton áll, az `eljaras` olvasója és a YAML is ugyanazt olvassa (név = mappanév,
    leírás, `kulcsszavak`, `vegrehajto`); az alvó skill jelölve (`allapot: alvo`, `alvo_ok`);
  * tiltott (godmode, obliteratus, sherlock, web-pentest, scrapling) és Apache-2.0-s skill nincs bent, minden skill MIT;
  * minden átvett fájl elején a forrás-megjegyzés (SKILL.md-nél a frontmatter UTÁNI első sor), a LICENSE és az
    UPSTREAM megvan;
  * a kifelé ható skillek elején a Bridge-kapu, az OSINT-skillekén a „magánszemélyről dossziét nem” sor;
  * a házi szabály: nincs SQLite-kód; a darwinian-evolver AGPL-es felső eszközét a Bridge nem importálja;
  * az eszköznevek a megfeleltető tábla szerint cserélve; a kulcsszavak illesztése (az `eljaras` algoritmusával) a
    jellemző kérésre betölt, a hétköznapi üzenetre nem.
A katalógusba kötés (hogy az `eljaras` a `utmutatok_hermes/`-t is lássa) a h1-skill ága; itt csak a fájlok.
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil

import pytest

import eljaras as E
import pgtar

GYOKER = pathlib.Path(__file__).resolve().parent.parent
MAPPA = GYOKER / "utmutatok_hermes"
COMMIT = "90f5ed2c426c6eb41f8975d243e4f697033ee760"

#: a 44 skill (web-Claus #3382, 3. pont) — (kategória, név)
LISTA = {
    ("autonomous-ai-agents", "dynamic-workflow"), ("autonomous-ai-agents", "agent-merge-conflict-arbiter"),
    ("software-development", "subagent-driven-development"), ("research", "darwinian-evolver"),
    ("devops", "sdlc-review"), ("creative", "kanban-video-orchestrator"),
    ("software-development", "simplify-code"), ("software-development", "spike"),
    ("software-development", "systematic-debugging"), ("software-development", "test-driven-development"),
    ("software-development", "requesting-code-review"), ("software-development", "dogfood"),
    ("dogfood", "adversarial-ux-test"), ("software-development", "grill-me"),
    ("autonomous-ai-agents", "claude-code"), ("autonomous-ai-agents", "codex"),
    ("productivity", "weekly-review-planning"), ("productivity", "document-to-action-items"),
    ("productivity", "meeting-action-items"), ("email", "email-inbox-triage"),
    ("productivity", "product-price-monitor"), ("research", "competitor-news-monitor"),
    ("devops", "watchers"), ("research", "rss-feeds"), ("research", "blogwatcher"),
    ("social-media", "reddit-reading"), ("web", "blocked-page-recovery"), ("productivity", "live-dashboard"),
    ("communication", "one-three-one-rule"), ("productivity", "decision-questionnaire"),
    ("research", "grounded-citations"), ("creative", "creative-ideation"), ("creative", "humanizer"),
    ("productivity", "telephony"), ("email", "agentmail"), ("payments", "stripe-link-cli"),
    ("web-development", "publish-site"), ("web-development", "cloudflare-temporary-deploy"),
    ("creative", "sketch"), ("mcp", "fastmcp"), ("creative", "social-media-content-calendar"),
    ("research", "osint-investigation"), ("research", "domain-intel"), ("productivity", "property-listings"),
}
#: közös brief 7. pont + az ATVETEL-index: ezek SOHA
TILTOTT = {"godmode", "obliteratus", "sherlock", "web-pentest", "scrapling"}
APACHE = {"3-statement-model", "comps-analysis", "dcf-model", "excel-author", "lbo-model", "merger-model",
          "pptx-author", "hyperframes", "impeccable", "security-guidance"}
ALVO = {"darwinian-evolver", "sdlc-review", "kanban-video-orchestrator", "watchers", "rss-feeds", "blogwatcher",
        "reddit-reading", "live-dashboard", "telephony", "agentmail", "stripe-link-cli", "osint-investigation",
        "domain-intel"}
KIFELE = {"telephony", "agentmail", "stripe-link-cli", "social-media-content-calendar", "email-inbox-triage",
          "meeting-action-items", "document-to-action-items", "weekly-review-planning", "publish-site",
          "cloudflare-temporary-deploy", "fastmcp", "claude-code", "codex", "agent-merge-conflict-arbiter"}
OSINT = {"osint-investigation", "domain-intel", "property-listings"}
#: ezek elején áll SIABOT-szabály (kifelé ható, OSINT, AGPL / nem-Claude modell, SQLite, és ami a usert kérdezi a
#: végrehajtás helyett, vagy magánszemélyről gyűjt)
SIABOT = KIFELE | OSINT | {"darwinian-evolver", "blogwatcher", "grill-me", "decision-questionnaire",
                           "one-three-one-rule", "systematic-debugging", "test-driven-development",
                           "creative-ideation", "reddit-reading"}
#: a gyökér saját fájljai (nem a Hermesből másolt skill-fájl)
SAJAT = {"LICENSE", "UPSTREAM", "MEGFELELTETES.md", "FUGGOSEGEK.md"}

#: a MEGFELELTETES.md csere-oszlopai: a végrehajtónál MEGLÉVŐ megfelelő → a Hermes-név nem maradhat a szövegben
#: (egyesítés 12-02: a `todo` → `teendo`, a `kanban_*` → `munkasor:<művelet>` mindkét végrehajtónál)
KANBAN = ("kanban_create", "kanban_show", "kanban_list", "kanban_complete", "kanban_block", "kanban_comment",
          "kanban_heartbeat", "kanban_request_changes", "kanban_request_review", "kanban_unblock", "kanban_link")
CSERELT = {
    "bridge": ("web_extract", "browser_exec", "browser_cdp", "browser_dialog", "browser_vault", "vision_analyze",
               "read_file", "cronjob", "cronjob_manage", "execute_code", "todo", *KANBAN),
    "faber": ("terminal", "read_file", "write_file", "patch", "search_files", "delegate_task", "web_search",
              "web_extract", "vision_analyze", "todo", *KANBAN),
}
#: a 44 skillben gépi kereséssel talált Hermes-eszköznevek — mind szerepel a táblában
HERMES_ESZKOZOK = ("terminal", "delegate_task", "web_extract", "read_file", "web_search", "search_files",
                   "browser_exec", "write_file", "kanban_create", "vision_analyze", "kanban_show", "cronjob", "process",
                   "kanban_request_changes", "kanban_complete", "kanban_comment", "kanban_block", "text_to_speech",
                   "execute_code", "patch", "memory", "cronjob_manage", "kanban_heartbeat", "video_analyze",
                   "kanban_list", "skill_view", "send_message", "todo", "image_generate", "clarify",
                   "session_search", "skills_list", "skill_manage", "browser_vault")


def _skillek() -> list[pathlib.Path]:
    return sorted(MAPPA.glob("*/*/SKILL.md"))


def _fm_torzs(szoveg: str) -> tuple[str, str]:
    assert szoveg.startswith("---\n")
    fm, sep, torzs = szoveg[4:].partition("\n---\n")
    assert sep
    return fm, torzs


def _sajat_fajlok():
    """A skill-mappák fájljai (a gyökér saját fájljai és a skillek saját LICENSE-a nélkül)."""
    for f in sorted(MAPPA.rglob("*")):
        if f.is_file() and f.parent != MAPPA and f.name != "LICENSE" and "__pycache__" not in f.parts:
            yield f


# ── 1. a lista és a szerkezet ──────────────────────────────────────────────────────────────────────────────────

def test_pontosan_a_44_kert_skill_van_bent():
    bent = {(f.parent.parent.name, f.parent.name) for f in _skillek()}
    assert len(LISTA) == 44 and bent == LISTA, (bent - LISTA, LISTA - bent)
    # a mappában csak kategória-mappák és a saját fájlok
    assert {p.name for p in MAPPA.iterdir() if p.is_file()} == SAJAT


def test_a_frontmatter_olvashato_es_a_nev_a_mappanev():
    for f in _skillek():
        szoveg = f.read_text(encoding="utf-8")
        meta, _ = E._fejlec(szoveg)
        assert meta.get("name") == f.parent.name, f
        assert meta.get("description"), f
        assert meta.get("license") == "MIT", f
        assert meta.get("vegrehajto") in ("bridge", "faber"), f
        kulcs = [k.strip() for k in meta.get("kulcsszavak", "").split(",") if k.strip()]
        assert len(kulcs) >= 2, f
        for k in kulcs:                                   # magyar, ékezet nélküli, kisbetűs szótő (eljaras.py)
            assert k == E._ekezet_nelkul(k) and len(k.lstrip("!")) >= 4, (f, k)


def test_a_yaml_is_ugyanazt_olvassa():
    """A Hermes-formátum változatlan: a frontmatter valódi YAML is (a `!` a kulcsszavakban idézőjelben áll)."""
    yaml = pytest.importorskip("yaml")
    for f in _skillek():
        szoveg = f.read_text(encoding="utf-8")
        d = yaml.safe_load(_fm_torzs(szoveg)[0])
        meta, _ = E._fejlec(szoveg)
        assert d["name"] == meta["name"] and str(d["description"]).strip() == meta["description"], f
        assert d["kulcsszavak"] == meta["kulcsszavak"] and d["vegrehajto"] == meta["vegrehajto"], f


def test_az_eljaras_olvasoja_kategoriankent_latja_oket():
    """A mai `eljaras.utmutatok` egy mappát olvas; kategóriánként átadva mind a 44-et látja (a blogwatchert csak a
    kabin, mert ki van kapcsolva)."""
    latott, rejtett = set(), set()
    for kat in sorted(p for p in MAPPA.iterdir() if p.is_dir()):
        latott |= set(E.utmutatok(kat))
        rejtett |= set(E.utmutatok(kat, kimaradtak=True)) - set(E.utmutatok(kat))
    assert latott | rejtett == {n for _, n in LISTA} and rejtett == {"blogwatcher"}


# ── 2. licenc, tiltólista ──────────────────────────────────────────────────────────────────────────────────────

def test_nincs_tiltott_es_nincs_apache_skill():
    nevek = {p.name for p in MAPPA.rglob("*") if p.is_dir()}
    assert not nevek & TILTOTT and not nevek & APACHE
    for f in MAPPA.rglob("*"):
        if f.is_file() and f.suffix in (".md", ".py", ".tmpl", "") and f.name not in SAJAT:
            t = f.read_text(encoding="utf-8")
            assert "Apache License" not in t and not re.search(r"(?mi)^license:\s*apache", t), f
    for lic in MAPPA.glob("*/*/LICENSE"):                 # a skill saját licence (humanizer): MIT
        assert lic.read_text(encoding="utf-8").startswith("MIT License"), lic


def test_a_licenc_es_az_upstream_megvan():
    lic = (MAPPA / "LICENSE").read_text(encoding="utf-8")
    assert lic.startswith("MIT License") and "Copyright (c) 2025 Nous Research" in lic
    assert lic == (GYOKER / "atvett" / "hermes_agent" / "LICENSE").read_text(encoding="utf-8")
    up = (MAPPA / "UPSTREAM").read_text(encoding="utf-8")
    assert COMMIT in up and "MIT" in up and "hermes-agent" in up


# ── 3. forrás-megjegyzés minden fájl elején ────────────────────────────────────────────────────────────────────

_MD = re.compile(r"^<!-- Forrás: hermes-agent (\S+) @ 90f5ed2 \(MIT\) — (.+) -->$")
_PY = re.compile(r"^# Forrás: hermes-agent (\S+) @ 90f5ed2 \(MIT\) — változatlan$")


def test_minden_fajl_eleje_a_forras_megjegyzes():
    db = 0
    for f in _sajat_fajlok():
        rel = f.relative_to(MAPPA).as_posix()             # <kategória>/<név>/<út a skillben>
        szoveg = f.read_text(encoding="utf-8")
        if f.name == "SKILL.md":
            sor = _fm_torzs(szoveg)[1].split("\n", 1)[0]  # a frontmatter UTÁNI első sor
            m = _MD.match(sor)
        elif f.suffix == ".md" or f.name.endswith(".md.tmpl"):
            m = _MD.match(szoveg.split("\n", 1)[0])
        else:
            sorok = szoveg.split("\n", 2)
            m = _PY.match(sorok[1] if sorok[0].startswith("#!") else sorok[0])
        assert m, f
        assert re.fullmatch(r"(skills|optional-skills)/" + re.escape(rel), m.group(1)), (f, m.group(1))
        db += 1
    assert db >= 140


def test_a_vegrehajthato_szkript_vegrehajthato_maradt():
    """A forrásban végrehajtható hat szkript (a másolás a jogot is viszi; a shebang az első sor maradt)."""
    for ut in ("devops/watchers/scripts/watch_rss.py", "devops/watchers/scripts/watch_github.py",
               "devops/watchers/scripts/watch_http_json.py", "devops/watchers/scripts/_watermark.py",
               "creative/kanban-video-orchestrator/scripts/bootstrap_pipeline.py",
               "creative/kanban-video-orchestrator/scripts/monitor.py"):
        assert os.access(MAPPA / ut, os.X_OK), ut
    for f in MAPPA.rglob("*.py"):                         # a forrás-sor soha nem tolja le a shebangot
        elso, masodik = f.read_text(encoding="utf-8").split("\n", 2)[:2]
        assert not (elso.startswith("# Forrás") and masodik.startswith("#!")), f


# ── 4. alvó, kifelé ható, OSINT ────────────────────────────────────────────────────────────────────────────────

def test_az_alvo_skillek_jelolve_es_a_fuggosegi_listan():
    fugg = (MAPPA / "FUGGOSEGEK.md").read_text(encoding="utf-8")
    for f in _skillek():
        meta, _ = E._fejlec(f.read_text(encoding="utf-8"))
        nev = f.parent.name
        assert (meta.get("allapot") == "alvo") == (nev in ALVO), nev
        assert bool(meta.get("alvo_ok")) == (nev in ALVO), nev
        sor = next((s for s in fugg.splitlines() if f"| {nev} |" in s), "")
        assert sor, f"{nev} hiányzik a FUGGOSEGEK.md-ből"
        assert ("| ALVÓ" in sor) == (nev in ALVO), sor


def _eleje(f: pathlib.Path) -> str:
    """A törzs eleje a SIABOT-szabály blokkig bezárólag (a forrás-komment + az első bekezdés)."""
    return _fm_torzs(f.read_text(encoding="utf-8"))[1].split("\n\n#", 1)[0]


def test_az_alapelvekkel_utkozo_skill_eleje_a_siabot_szabaly():
    """A közös brief „⛔ EZ A SIABOT” szakasza: ahol a skill a mi elveinkkel ütközik (kérdez a végrehajtás helyett,
    kifelé küld tervezet nélkül, magánszemélyről gyűjt, személyes tartalmat nem-Claude modellnek ad), az elején álló
    SIABOT-szabály írja felül; a törzs változatlan."""
    for f in _skillek():
        nev = f.parent.name
        eleje = _eleje(f)
        assert ("SIABOT-SZABÁLY" in eleje) == (nev in SIABOT), nev
        assert ("SIABOT-szabály -->" in eleje) == (nev in SIABOT), nev          # a forrás-komment is mondja
        if nev in KIFELE:
            assert "CSAK TERVEZETIG" in eleje and "Kommandant jóváhagyás" in eleje, nev
        else:
            assert "CSAK TERVEZETIG" not in eleje, nev
        assert ("magánszemélyről dossziét nem" in eleje) == (nev in OSINT), nev
    assert "Magánszemélyről nem gyűjtünk" in _eleje(MAPPA / "social-media/reddit-reading/SKILL.md")
    assert "Személyes tartalom csak Claude-hoz" in _eleje(MAPPA / "research/darwinian-evolver/SKILL.md")
    stripe = (MAPPA / "payments/stripe-link-cli/SKILL.md").read_text(encoding="utf-8")
    assert "PAN) SOHA" in stripe
    codex = (MAPPA / "autonomous-ai-agents/codex/SKILL.md").read_text(encoding="utf-8")
    assert "A Codexet a Kommandant indítja" in codex


# ── 5. házi szabály: SQLite, AGPL ──────────────────────────────────────────────────────────────────────────────

def test_nincs_sqlite_kod_es_a_sablon_kimaradt():
    assert not (MAPPA / "mcp/fastmcp/templates/database_server.py").exists()
    for f in MAPPA.rglob("*.py"):
        assert "import sqlite3" not in f.read_text(encoding="utf-8"), f
    elv = (MAPPA / "creative/creative-ideation/references/methods/first-principles.md").read_text(encoding="utf-8")
    assert "SQLite single file" not in elv
    bw = E._fejlec((MAPPA / "research/blogwatcher/SKILL.md").read_text(encoding="utf-8"))[0]
    assert bw.get("disable-model-invocation") == "true" and "SQLite" in bw.get("kimaradt", "")


def test_a_bridge_nem_importalja_az_agpl_eszkozt():
    """A darwinian_evolver AGPL-3.0: csak külön folyamatként futhat; a Bridge egyetlen modulja sem importálja."""
    kihagy = {".git", ".venv", "venv", "node_modules", "__pycache__", ".claude", "tests", "utmutatok_hermes",
              "recon", "data", "backups", "uploads"}
    minta = re.compile(r"^\s*(from|import)\s+darwinian_evolver\b", re.M)
    for gy, mappak, fajlok in os.walk(GYOKER):
        mappak[:] = [m for m in mappak if m not in kihagy]
        for fn in fajlok:
            if fn.endswith(".py"):
                p = pathlib.Path(gy) / fn
                try:
                    assert not minta.search(p.read_text(encoding="utf-8")), p
                except UnicodeDecodeError:
                    continue


# ── 6. eszköznevek és megfeleltető tábla ───────────────────────────────────────────────────────────────────────

def _szelet_vagy_hivas(nev: str) -> re.Pattern:
    return re.compile(r"`" + re.escape(nev) + r"(`|\()|(?<![A-Za-z0-9_./$@-])" + re.escape(nev) + r"\(")


def test_a_cserelheto_hermes_nevek_nem_maradtak_a_szovegben():
    for f in _skillek():
        meta, _ = E._fejlec(f.read_text(encoding="utf-8"))
        for md in f.parent.rglob("*.md"):
            t = md.read_text(encoding="utf-8")
            for nev in CSERELT[meta["vegrehajto"]]:
                assert not _szelet_vagy_hivas(nev).search(t), (md, nev)


def test_a_megfelelteto_tabla_minden_talalt_nevet_lefed():
    tabla = (MAPPA / "MEGFELELTETES.md").read_text(encoding="utf-8")
    for nev in HERMES_ESZKOZOK:
        assert f"`{nev}`" in tabla or (nev.startswith("kanban_") and "`kanban_create`" in tabla), nev
    for ag in ("h1-memoria", "h1-skill", "h2-munkasor", "h2-kapu"):
        assert ag in tabla, ag


# ── 7. kulcsszó-illesztés (az eljaras algoritmusával) ──────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def tar(tmp_path_factory):
    """A 44 skill laposan (az `eljaras` egy mappát olvas): így a VALÓDI `illok` fut rajtuk."""
    lapos = tmp_path_factory.mktemp("hermes_lapos")
    for f in _skillek():
        shutil.copytree(f.parent, lapos / f.parent.name)
    return E.Eljarastar(pgtar.MemKv(), utmutato_mappa=lapos)


@pytest.mark.parametrize("kerdes,nev", [
    ("Figyeld a laptop árát, és értesíts, ha 300 ezer alá esik", "product-price-monitor"),
    ("Csináljunk heti áttekintést: mit vállaltam, mi akadt el?", "weekly-review-planning"),
    ("Ebből a szerződésből szedd ki a teendőket és a határidőket", "document-to-action-items"),
    ("Itt a tegnapi megbeszélés jegyzőkönyve, ki mit vállalt?", "meeting-action-items"),
    ("Nézd át a beérkező leveleimet, mi sürgős?", "email-inbox-triage"),
    ("Figyeld a versenytársak híreit hetente", "competitor-news-monitor"),
    ("A cikk fizetőfal mögött van, nem tölt be", "blocked-page-recovery"),
    ("Adj 1-3-1 döntési feljegyzést: három lehetőség, egy javaslat", "one-three-one-rule"),
    ("Írd át emberibbre, ne legyen AI-szaga", "humanizer"),
    ("Csinálj tartalomnaptárt a közösségi médiára", "social-media-content-calendar"),
    ("Keress kiadó lakást albérletnek a XI. kerületben", "property-listings"),
    ("Ötleteljünk, brainstorm egy új termékre", "creative-ideation"),
    ("Hibakeresés: a teszt nem működik, mi a hiba oka?", "systematic-debugging"),
    ("Csinálj három mockup változatot a kezdőlapra", "sketch"),
    ("Kérdezz ki a tervemről, mielőtt nekiállunk", "grill-me"),
])
def test_a_jellemzo_keres_betolti_a_skillt(tar, kerdes, nev):
    assert nev in [x["nev"] for x in tar.illok(kerdes, n=5)], tar.illok(kerdes, n=5)


@pytest.mark.parametrize("kerdes", [
    "mi a helyzet a forinttal?", "írj levelet Lacinak, hogy a csütörtöki megbeszélés átkerül péntek 10-re",
    "Kimi, mit gondolsz a forint mai gyengüléséről?", "Mennyi most az euró árfolyam?", "Szia, mi újság?",
    "Holnap 9-kor megbeszélés, írd be a naptárba", "Nézd meg a hírekben, mi történt ma",
    "Küldd el a pptx-et Telegramra", "Nem működik a Bridge, nézd meg mi a baj",
    "Tegyél fel egy tweetet a mai döntésről", "Foglalj szállást Rómában",
])
def test_a_hetkoznapi_uzenet_nem_tolt_be_hermes_skillt(tar, kerdes):
    assert tar.illok(kerdes) == [], tar.illok(kerdes)
