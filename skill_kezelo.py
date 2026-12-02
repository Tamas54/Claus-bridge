# Forrás: hermes-agent tools/skill_manager_tool.py, tools/skill_manager_batch.py, tools/skill_manager_scan.py, tools/skill_manager_guards.py, tools/skills_tool.py, tools/skill_usage.py, tools/skill_ledger.py, tools/skills_hub_github.py, agent/skill_utils.py @ 90f5ed2 (MIT) — a mappás skill-tár helyett Postgres-sorok (skilltar.py), hatókörök, a Bridge eljárás-szabályai (tisztítás, adatblokk, irhat) és két csak olvasható útmutató-gyökér; a műveletek, őrök, hibaüzenetek és a napló szemantikája a Hermesé.
"""SKILL-KEZELŐ (2026-12-02, Hermes-átvétel 1. hullám, web-Claus #3382) — a Hermes skill-gépezete a Bridge eljárás-
rendszerébe építve: `skills_list`, `skill_view`, `skill_manage`, skill-napló egylépéses visszavonással, használati
számlálók, telepítés linkről, hatókörös (botonkénti) tár.

MIÉRT
-----
A Kommandant (12-02): „VEGYÜK ÁT MÁSOLVA — tehát másoljuk és építsük be.” A Bridge skill-szerű tudása eddig két helyen
élt: kézi útmutatók (`utmutatok/`, a Nodból) és a „megtanult eljárások” (egy kulcs–érték dokumentum). A Hermes ennél
sokkal többet tud: a skill egy CSOMAG (SKILL.md + references/ templates/ scripts/ assets/), az ügynök maga hozza létre és
javítja (`skill_manage` create/patch/edit/write_file/remove_file/delete), minden módosítás naplózva és egy lépésben
visszavonható, az írás előtt kötelező az olvasás, a gyanús tartalmat szkenner állítja meg, a használat számlálva van
(a kurátor ebből archivál). Ez a modul a Hermes szemantikáját adja a Bridge EGY skill-rendszerében — nem mellé: az
`eljaras.Eljarastar` is erre épül.

HOGYAN
------
* TÁR: `skilltar.py` (Postgres; teszt alatt memória). Egy skill = a `skill_fajl` sorai egy (hatókör, név) alatt.
* KÉT CSAK OLVASHATÓ GYÖKÉR a repóban: `utmutatok/<név>/SKILL.md` (a Nod útmutatói, Apache-2.0) és
  `utmutatok_hermes/<kategória>/<név>/SKILL.md` (az átvett Hermes-skillek, MIT). Ezek „útmutatók”: megbízható szövegként
  mennek a modellnek. A Postgresben élő skillt (ügynök írta, telepítve, vagy egy útmutató átírt változata) a modell
  ADATBLOKKBAN kapja (`eljaras.adatkent`): útmutatás, soha nem engedély.
* ÚTMUTATÓ ÍRÁSA = MÁSOLAT ÍRÁSKOR. A Hermes a meglévő skillt helyben javítja; nálunk a repó fájlja nem írható (a Railway
  fájlrendszere el is vész), ezért az útmutató első módosítása a csomagot az író hatókörébe másolja (`alap` mező), és
  onnan ez a változat látszik. A visszavonása (a napló első bejegyzése) visszahozza az eredetit.
* HATÓKÖR (a Hermes „bots”: saját skill, saját memória): `kozos` (mindenkinek), `kommandant` (a Kommandant Bridge-e: a
  Feldwebel, a Leutnant, a feladat-ügynökök, a tanulókör — ide kerülnek a megtanult eljárások), `peldany:<név>` (pl. a
  YoungeReka- vagy AnnaKatheder-példány). Egy hatókör a sajátját és a közöset látja; a `kommandant`-ét más SOHA. Írni a
  saját hatókörbe lehet; a közös skill módosítása a saját hatókörbe másol (csak a `kozos` hatókörű író — a Kommandant —
  írja helyben).
* A KÉT SZABÁLYKÉSZLET UNIÓJA:
    - Bridge: a tartalom tisztítva (`eljaras.tisztit`: titok, kártyaszám, kulcs, jelszavas link → elutasítva; e-mail,
      telefon, hosszú azonosító → helyőrző); a törzs adatként megy; a Kommandant szerkesztése ZÁR (`locked`); háttérben
      induló kör nem ír (`irhat`) — KIVÉVE a tanulókört (a Kommandant 12-02-i döntése: a tanulókör szabadon ír skillt);
      verzió = a napló.
    - Hermes: név- és frontmatter-szabályok, méretkorlátok, leírás-keret (nálunk 200 karakter: `eljaras.LEIRAS_MAX`),
      OLVASÁS ÍRÁS ELŐTT (minden ügynöki írásra kikényszerítve, nem csak a háttérkörre), a zárolt skillhez semmilyen
      ügynök nem nyúl, kitűzött skill nem archiválható, a tanulókör csak `absorbed_into`-val archivál, a szkenner minden
      ügynöki írás után fut (csak az ÚJ lelet állít meg), az ügynöki törlés ARCHIVÁLÁS (soha nem töröl), a köteg atomi.
* KI ÍR (`kor()` / `IrasKor.forras`): `kommandant` (a Kommandant keze — a kabin; a napló „user”), `tanulokor` (a Hermes
  background review; „curator”), `kurator` (az éjszakai kurátor), `telepites` (link), minden más (feldwebel, leutnant,
  `ugynok:<id>`) előtérbeli ügynök („agent”), ami csak `irhat` körben írhat.
* TELEPÍTÉS LINKRŐL (`telepit`): GitHub-URL (`/tree/<ref>/<út>`, `/blob/…/SKILL.md`, a repó gyökere) vagy skills.sh-link →
  a hivatkozott ág RÖGZÍTETT COMMIT-azonosítóra oldva, a fa abból a commitból, a fájlok a raw.githubusercontent.com-ról
  ugyanarról a commitról; a szkenner (`skills_guard`, közösségi bizalmi szint: „caution” is megállít) UTÁN, naplózva.
  Csak a Kommandant kérésére (élő viselkedés; kapcsoló: `SKILL_TELEPITES=ki` tiltja).

MIT AD
------
`Konyvtar` (egy tár + a gyökerek): `bejegyzesek`, `keres`, `skills_list`, `skill_view`, `skill_manage`, `telepit`,
`naplo`, `visszavon`, `utolso_visszavonasa`, `archival`, `visszahoz`, `kituz`, `zarol`, `torol_vegleg`; a modul szintjén
ugyanezek az alapértelmezett könyvtárral; `kor()`, `tanulokor()` — az író környezete.

API A TANULÓKÖRNEK
------------------
A háttér-felülvizsgálat (a későbbi tanulókör-ügynök) Python-függvényként hív, a Hermes eszköz-szerződésével; minden hívás
a Hermes-féle JSON-szöveget adja vissza (`{"success": true, …}` vagy `{"success": false, "error": "…"}`; a hibaüzenetek a
Hermes szövegei, ahol volt ilyen — a review-promptok ezekre építenek):

    import skill_kezelo as SK
    with SK.tanulokor(hatokor=SK.KOMMANDANT):          # forras="tanulokor": háttér-felülvizsgálat, írhat
        SK.skills_list(category=None)                   # → JSON: skills[], categories[], sajat_leirasok (adatblokk)
        SK.skill_view("nev")                            # → JSON: content (+ linked_files); ez JELÖLI olvasottnak
        SK.skill_view("nev", file_path="references/x.md")
        SK.skill_manage(operations=[                     # atomi köteg (≤ 20 művelet), vagy egy művelet lapos alakban
            {"action": "patch", "name": "nev", "old_string": "…", "new_string": "…"},
            {"action": "create", "name": "uj-nev", "category": "kat", "content": "---\\nname: uj-nev\\n…"},
            {"action": "write_file", "name": "nev", "file_path": "references/x.md", "file_content": "…"},
            {"action": "remove_file", "name": "nev", "file_path": "references/x.md"}])
        SK.skill_manage(action="delete", name="regi", absorbed_into="ernyo")   # = ARCHIVÁLÁS; egyedül a hívásban

Műveletek: create, patch (old_string/new_string, vagy content = teljes átírás), edit (régi név: teljes átírás),
write_file, remove_file, delete (archivál). A tanulókörre érvényes őrök: írás előtt `skill_view` ugyanarra a fájlra
(„Refusing background curator patch for skill …: the current SKILL.md content has not been loaded in this review turn.
Call skill_view(name) …”); zárolt skill → „Refusing patch: Skill '…' is locked by the user …”; törlés csak
`absorbed_into=<létező ernyő>`-vel, csak a kurátor-kezelt (ügynök írta) skillre, kitűzöttre soha; a szkenner kötelező, és
csak a most bevitt lelet állít meg („Security scan blocked this skill (…)”). Más hatókör: `tanulokor(hatokor=
SK.peldany("youngereka"))`. A Kommandant-tartalmú beszélgetés tanulóköre csak Claude-on fusson — ezt a hívó (a tanulókör)
biztosítja; ez a modul modellt nem hív.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import tempfile
import time
import uuid
from collections import Counter
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import eljaras as E
import skilltar as ST

logger = logging.getLogger("skill_kezelo")

# ══ 0. ÁLLANDÓK ═════════════════════════════════════════════════════════════════════════════════════════════════

KOZOS = "kozos"
KOMMANDANT = "kommandant"
UTMUTATO_TELEMETRIA = "utmutato"          # az útmutatók használati sorainak hatóköre (a kurátor nem nyúl hozzájuk)


def peldany(nev: str) -> str:
    """Egy bot-példány saját hatóköre (pl. `peldany:youngereka`)."""
    return f"peldany:{re.sub(r'[^a-z0-9_-]+', '-', str(nev).lower()).strip('-')}"


FORRAS_KOMMANDANT = "kommandant"
FORRAS_TANULOKOR = "tanulokor"
FORRAS_KURATOR = "kurator"
FORRAS_TELEPITES = "telepites"

# Hermes tools/skill_manager_tool.py — változatlan korlátok és név-szabály
MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_SKILL_CONTENT_CHARS = 100_000   # ~36k tokens at 2.75 chars/token
MAX_SKILL_FILE_BYTES = 1_048_576    # 1 MiB per supporting file
VALID_NAME_RE = re.compile(r'^[a-z0-9][a-z0-9._-]*$')  # filesystem-safe, URL-friendly
ALLOWED_SUBDIRS = {"references", "templates", "scripts", "assets"}  # for write_file/remove_file
_FRONTMATTER_END_RE = re.compile(r'\n---\s*\n')
_NAME_RULE = "Use lowercase letters, numbers, hyphens, dots, and underscores."
#: a skill-index leírás-kerete (Hermes: skills.index_desc_limit, 60..1024) — nálunk az eljárások 200 karaktere
SKILL_DESC_LIMIT = E.LEIRAS_MAX
BATCH_MAX_OPS = 20
_BATCH_OP_ACTIONS = {"create", "patch", "write_file", "remove_file"}

# Hermes agent/skill_utils.py
EXCLUDED_SKILL_DIRS = frozenset((
    ".git", ".github", ".hub", ".archive", ".curator_backups", ".locks", ".hermes-dist",
    ".venv", "venv", "node_modules", "site-packages", "__pycache__",
    ".tox", ".nox", ".pytest_cache", ".mypy_cache", ".ruff_cache",
))
SKILL_SUPPORT_DIRS = frozenset(("references", "templates", "assets", "scripts"))

STATE_ACTIVE, STATE_STALE, STATE_ARCHIVED = "active", "stale", "archived"
#: a tartalmat változtató naplóbejegyzések (az eljárás „előző verziója” ezekből)
TARTALMI = frozenset({"create", "edit", "patch", "write_file", "remove_file", "rollback", "install", "migrate"})

UTMUTATO_MAPPA = E.UTMUTATO_MAPPA
HERMES_MAPPA = Path(__file__).resolve().parent / "utmutatok_hermes"


def _most_iso(most: float | None = None) -> str:
    return (datetime.fromtimestamp(most, UTC) if most else datetime.now(UTC)).isoformat()


def iso_epoch(ertek) -> float:
    try:
        d = datetime.fromisoformat(str(ertek)) if ertek else None
    except (TypeError, ValueError):
        return 0.0
    if d is None:
        return 0.0
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).timestamp()


def _json(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False)


def _err(message: str, **extra: Any) -> dict:
    """Hermes `_refusal`/`tool_error`: {"success": false, "error": …}."""
    return {"success": False, "error": message, **extra}


# ══ 1. FRONTMATTER ÉS ÉRVÉNYESSÉG (Hermes agent/skill_utils.py, tools/skill_manager_tool.py) ═══════════════════════

def parse_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter from markdown; returns (frontmatter_dict, body).
    Malformed YAML falls back to key:value line splitting. A leading UTF-8 BOM
    (Windows editors) is stripped first or it would defeat the ``---`` fence check."""
    content = str(content or "").removeprefix("﻿")
    end_match = re.search(r"\n---\s*\n", content[3:]) if content.startswith("---") else None
    if not end_match:
        return {}, content
    yaml_content = content[3: end_match.start() + 3]
    body = content[end_match.end() + 3:]
    frontmatter: dict[str, Any] = {}
    try:
        import yaml
        parsed = yaml.safe_load(yaml_content)
        if isinstance(parsed, dict):
            frontmatter = parsed
    except Exception:
        for line in yaml_content.strip().split("\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                frontmatter[key.strip()] = value.strip()
    return frontmatter, body


_LAST_WHITESPACE_RE = re.compile(r"\s\S*$")
_CLIP_TRAIL_RE = re.compile(r"[\s.,;:\-–—(/]+$")


def clip_skill_description(desc: str, limit: int | None = None) -> str:
    """*desc* fitted to *limit*, cut at a word boundary so the index never shows a half word."""
    max_len = limit if limit is not None else SKILL_DESC_LIMIT
    if len(desc) <= max_len:
        return desc
    head = desc[:max_len - 2]
    boundary = _LAST_WHITESPACE_RE.search(head)
    if not boundary or boundary.start() == 0:
        return desc[:max_len - 3] + "..."
    return _CLIP_TRAIL_RE.sub("", head[:boundary.start()]) + "..."


def _check_identifier(value: str, label: str, invalid: str) -> str | None:
    if len(value) > MAX_NAME_LENGTH:
        return f"{label} exceeds {MAX_NAME_LENGTH} characters."
    return None if VALID_NAME_RE.match(value) else invalid


def _validate_name(name: str) -> str | None:
    if not name:
        return "Skill name is required."
    return _check_identifier(
        name, "Skill name", f"Invalid skill name '{name}'. {_NAME_RULE} Must start with a letter or digit.")


def _validate_category(category) -> str | None:
    if category is None or (isinstance(category, str) and not category.strip()):
        return None
    if not isinstance(category, str):
        return "Category must be a string."
    category = category.strip()
    invalid = (f"Invalid category '{category}'. {_NAME_RULE} "
               "Categories must be a single directory name.")
    if "/" in category or "\\" in category:
        return invalid
    return _check_identifier(category, "Category", invalid)


def _validate_frontmatter(content: str) -> str | None:
    """Validate frontmatter (name + description) and a non-empty body."""
    if not content.strip():
        return "Content cannot be empty."
    content = content.lstrip("﻿")
    if not content.startswith("---"):
        return "SKILL.md must start with YAML frontmatter (---). See existing skills for format."
    end_match = _FRONTMATTER_END_RE.search(content[3:])
    if not end_match:
        return "SKILL.md frontmatter is not closed. Ensure you have a closing '---' line."
    try:
        import yaml
        parsed = yaml.safe_load(content[3:end_match.start() + 3])
    except Exception as e:
        return f"YAML frontmatter parse error: {e}"
    if not isinstance(parsed, dict):
        return "Frontmatter must be a YAML mapping (key: value pairs)."
    for f in ("name", "description"):
        if f not in parsed:
            return f"Frontmatter must include '{f}' field."
    if len(str(parsed["description"])) > MAX_DESCRIPTION_LENGTH:
        return f"Description exceeds {MAX_DESCRIPTION_LENGTH} characters."
    if not content[end_match.end() + 3:].strip():
        return "SKILL.md must have content after the frontmatter (instructions, procedures, etc.)."
    return None


def _description_of(content: str | None) -> str | None:
    with suppress(Exception):
        return str(parse_frontmatter(content or "")[0]["description"]).strip().strip("'\"")
    return None


def _description_budget_error(content: str, before: str | None = None) -> str | None:
    """A description written by this call must fit the skill index width; an unchanged legacy one stays editable."""
    desc = _description_of(content) or ""
    if len(desc) <= SKILL_DESC_LIMIT or (before is not None and desc == _description_of(before)):
        return None
    return (
        f"Description is {len(desc)} chars; a skill description must fit the "
        f"{SKILL_DESC_LIMIT}-char skill index (one sentence, trigger first, ends with a "
        f"period, without repeating the category name). The index clips anything longer. "
        f"Move detail into the skill body.")


def _validate_content_size(content: str, label: str = "SKILL.md") -> str | None:
    if len(content) > MAX_SKILL_CONTENT_CHARS:
        return (
            f"{label} content is {len(content):,} characters (limit: {MAX_SKILL_CONTENT_CHARS:,}). "
            f"Consider splitting into a smaller SKILL.md with supporting files in references/ "
            f"or templates/.")
    return None


def _has_traversal(file_path: str) -> bool:
    return any(p == ".." for p in re.split(r"[\\/]", str(file_path or "")))


def _validate_file_path(file_path: str) -> str | None:
    """Validate a write_file/remove_file path: under an allowed subdir, no escape."""
    if not file_path:
        return "file_path is required."
    if _has_traversal(file_path):
        return "Path traversal ('..') is not allowed."
    if str(file_path).startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", str(file_path)):
        return "Path traversal ('..') is not allowed."
    parts = PurePosixPath(str(file_path).replace("\\", "/")).parts
    if parts and parts[-1] == "SKILL.md" and len(parts) in (1, 2):
        return None
    if not parts or parts[0] not in ALLOWED_SUBDIRS:
        allowed = ", ".join(sorted(ALLOWED_SUBDIRS))
        return f"File must be under one of: {allowed}. Got: '{file_path}'"
    if len(parts) < 2:
        return f"Provide a file path, not just a directory. Example: '{parts[0]}/myfile.md'"
    return None


def _norm_ut(file_path: str | None) -> str:
    """A tárolt út: `SKILL.md` vagy `references/x.md` (a `<skill>/SKILL.md` alak is SKILL.md)."""
    if not file_path:
        return "SKILL.md"
    parts = PurePosixPath(str(file_path).replace("\\", "/")).parts
    if parts and parts[-1] == "SKILL.md" and len(parts) in (1, 2):
        return "SKILL.md"
    return "/".join(parts)


# Hermes tools/skill_manager_batch.py — az argumentum-alak hibái (változatlan szöveggel)
_MISSING, _IS_NONE = (lambda v: not v), (lambda v: v is None)
_REQUIRED_ARGS = {
    "create": [("content", _MISSING,
                "content is required for 'create'. Provide the full SKILL.md text (frontmatter + body).")],
    "edit": [("content", _MISSING,
              "content is required for a full rewrite. Provide the full updated SKILL.md text.")],
    "write_file": [
        ("file_path", _MISSING, "file_path is required for 'write_file'. Example: 'references/api-guide.md'"),
        ("file_content", _IS_NONE, "file_content is required for 'write_file'.")],
    "remove_file": [("file_path", _MISSING, "file_path is required for 'remove_file'.")]}
_PATCH_NEEDS_OLD_STRING = (
    "old_string is required for 'patch' and must be the EXACT text currently in the file. "
    "Read the target file first (skill_view on the skill's SKILL.md, or the file named by "
    "file_path) and copy the snippet verbatim, then retry 'patch'. Do NOT fall back to "
    "action='write_file' — that rewrites the entire file and destroys unrelated content.")
_PATCH_NEEDS_NEW_STRING = "new_string is required for 'patch'. Use an empty string to delete matched text."
_PATCH_EITHER_OR = ("Pass EITHER content (full SKILL.md rewrite) OR old_string/new_string "
                    "(targeted replacement), not both.")
_TEXT_SLOT_OWNER = {"content": "create (and a full-rewrite patch)",
                    "new_string": "a targeted patch (with old_string)",
                    "file_content": "write_file"}
_TEXT_SLOT_FOR = {
    "create": (("content",), "'content'"),
    "edit": (("content",), "'content'"),
    "patch": (("content", "new_string"), "old_string/new_string (targeted) or 'content' (full rewrite, last resort)"),
    "write_file": (("file_content",), "'file_content'")}
IDENTICAL_STRINGS_ERROR = (
    "No edit was applied because old_string and new_string are identical. "
    "Provide the existing text to replace in old_string and the changed "
    "replacement text in new_string.")


def _misplaced_text_hint(action: str, args: dict) -> str:
    if action not in _TEXT_SLOT_FOR:
        return ""
    reads, destination = _TEXT_SLOT_FOR[action]
    stray = [k for k in _TEXT_SLOT_OWNER if k not in reads and args.get(k) is not None]
    if not stray:
        return ""
    carried = " and ".join(f"'{k}' (that key is for {_TEXT_SLOT_OWNER[k]})" for k in stray)
    return f" Note: this op carries {carried} — move that text to {destination}."


def _op_shape_error(action: str, args: dict) -> str | None:
    for arg, missing, message in _REQUIRED_ARGS.get(action, ()):
        if missing(args.get(arg)):
            return message + _misplaced_text_hint(action, args)
    if action == "patch":
        if args.get("content") and (args.get("old_string") or args.get("new_string") is not None):
            return _PATCH_EITHER_OR
        if not args.get("old_string") and not args.get("content"):
            return _PATCH_NEEDS_OLD_STRING + _misplaced_text_hint(action, args)
        if not args.get("content") and args.get("new_string") is None:
            return _PATCH_NEEDS_NEW_STRING
    return None


def _clip(text: str, n: int, ellipsis: str) -> str:
    return text[:n] + (ellipsis if len(text) > n else "")


def _description_preview(content: str) -> str:
    with suppress(Exception):
        return str(parse_frontmatter(content)[0].get("description", ""))[:120]
    return ""


# ══ 2. AZ ÍRÓ KÖRNYEZETE (Hermes tools/skill_provenance.py + a Bridge `irhat`-ja) ═══════════════════════════════

@dataclass
class IrasKor:
    forras: str = "feldwebel"
    hatokor: str = KOMMANDANT
    irhat: bool = False
    titkok: list = field(default_factory=list)
    olvasott: set = field(default_factory=set)        # (név, út) — olvasás írás előtt
    lat_faber: bool = False                           # 12-02: a Faber-futás tanulóköre a „faber” útmutatókat is látja

    @property
    def hatter(self) -> bool:
        """Hermes `is_background_review()`: a tanulókör."""
        return self.forras == FORRAS_TANULOKOR

    @property
    def kommandant(self) -> bool:
        return self.forras == FORRAS_KOMMANDANT

    @property
    def ugynok(self) -> bool:
        """Ügynöki író (az olvasás-írás-előtt és a szkenner rá vonatkozik)."""
        return self.forras not in (FORRAS_KOMMANDANT, FORRAS_TELEPITES, FORRAS_KURATOR)

    @property
    def actor(self) -> str:
        return {FORRAS_KOMMANDANT: "user", FORRAS_TELEPITES: "user", FORRAS_TANULOKOR: "curator",
                FORRAS_KURATOR: "curator"}.get(self.forras, "agent")

    def lathato(self) -> list[str]:
        return list(dict.fromkeys([self.hatokor, KOZOS]))

    @property
    def vegrehajto(self) -> str:
        """A Faber (forrás: `faber…`) a „faber” jelölésű útmutatókat is látja; mindenki más csak a Bridge-éit."""
        return "faber" if self.forras.startswith("faber") or self.lat_faber else "bridge"


_KOR: contextvars.ContextVar[IrasKor | None] = contextvars.ContextVar("skill_iras_kor", default=None)


@contextmanager
def kor(*, forras: str = "feldwebel", hatokor: str = KOMMANDANT, irhat: bool = False, titkok=(),
        lat_faber: bool = False):
    """Az író környezete (contextvar). A `tanulokor`, a `kommandant`, a `kurator` és a `telepites` forrás `irhat`
    nélkül is írhat; minden más (előtérbeli ügynök) csak `irhat=True` körben."""
    k = IrasKor(forras=str(forras or "feldwebel"), hatokor=str(hatokor or KOMMANDANT), irhat=bool(irhat),
                titkok=list(titkok or ()), lat_faber=bool(lat_faber))
    tok = _KOR.set(k)
    try:
        yield k
    finally:
        _KOR.reset(tok)


def tanulokor(*, hatokor: str = KOMMANDANT, titkok=(), faber: bool = False):
    """A tanulókör (Hermes background review) környezete: szabadon ír skillt (a Kommandant 12-02-i döntése), az
    őrökkel (olvasás írás előtt, zár, archiválás `absorbed_into`-val, kötelező szkenner). `faber`: a Faber-futás
    tanulóköre a „faber” végrehajtójú útmutatókat is látja (tanulokor.py)."""
    return kor(forras=FORRAS_TANULOKOR, hatokor=hatokor, irhat=True, titkok=titkok, lat_faber=faber)


def aktiv() -> IrasKor:
    """A futó író; környezet nélkül előtérbeli, csak olvasó ügynök (`kommandant` hatókör)."""
    return _KOR.get() or IrasKor()


def jelol_olvasva(nev: str, ut: str = "SKILL.md", k: IrasKor | None = None) -> None:
    """Hermes `mark_background_review_skill_read`: a kör beolvasta a fájlt — írhat bele."""
    k = k or _KOR.get()
    if k is not None:
        k.olvasott.add((str(nev), _norm_ut(ut)))


def _olvasta(k: IrasKor, nevek, ut: str) -> bool:
    return any((n, ut) in k.olvasott for n in nevek if n)


# ══ 3. BEJEGYZÉSEK: a két útmutató-gyökér és a Postgres-skillek ══════════════════════════════════════════════════

@dataclass
class Bejegyzes:
    nev: str
    leiras: str
    fajta: str                       # "utmutato" (megbízható) | "tanult" (Postgres: adatként)
    gyoker: str                      # "utmutatok" | "utmutatok_hermes" | "pg"
    kategoria: str | None = None
    hatokor: str | None = None       # Postgres-skillnél
    mappa: Path | None = None        # útmutatónál
    meta: dict = field(default_factory=dict)
    kulcsszavak: list = field(default_factory=list)
    kimaradt: str = ""
    rekord: dict | None = None
    vegrehajto: str = "bridge"       # „faber”: Claude Code-eszközneveket használ — csak a Faber látja

    @property
    def pg(self) -> bool:
        return self.gyoker == "pg"

    @property
    def elavult(self) -> bool:
        return bool((self.rekord or {}).get("elavult"))

    @property
    def archivalt(self) -> bool:
        return (self.rekord or {}).get("state") == STATE_ARCHIVED

    @property
    def zarolt(self) -> bool:
        return bool((self.rekord or {}).get("locked"))

    @property
    def kituzott(self) -> bool:
        return bool((self.rekord or {}).get("pinned"))

    @property
    def utvonal(self) -> str:
        if self.pg:
            return "/".join(x for x in (self.hatokor, self.kategoria, self.nev) if x)
        return "/".join(x for x in (self.gyoker, self.kategoria, self.nev) if x)


def _kulcsszavak(ertek) -> list[str]:
    if isinstance(ertek, (list, tuple)):
        ertek = ",".join(str(x) for x in ertek)
    return [k for k in (E._ekezet_nelkul(x).strip() for x in str(ertek or "").split(",")) if len(k.lstrip("!")) >= 4]


def iter_skill_md(mappa: Path):
    """Hermes `iter_skill_index_files`: SKILL.md-k rendezve; a kizárt mappák és egy skill támogató mappái kimaradnak;
    szimbolikus linket nem követ."""
    talalt: list[str] = []
    for root, dirs, files in os.walk(str(mappa), followlinks=False):
        has_skill_md = "SKILL.md" in files
        dirs[:] = [d for d in dirs if d not in EXCLUDED_SKILL_DIRS and not d.startswith(".")
                   and not (has_skill_md and d in SKILL_SUPPORT_DIRS)]
        if has_skill_md:
            talalt.append(os.path.join(root, "SKILL.md"))
    yield from map(Path, sorted(talalt))


_FA_GYORSTAR: dict = {}


def _fa_alairas(mappa: Path) -> tuple:
    try:
        return tuple((str(p), p.stat().st_mtime_ns) for p in iter_skill_md(mappa))
    except OSError:
        return ()


def hermes_utmutatok(mappa: Path) -> dict[str, Bejegyzes]:
    """A `utmutatok_hermes/<kategória>/<név>/SKILL.md` fa (mélyebb fészkelés is): név → bejegyzés. A szimbolikus link, a
    rejtett mappa és a hibás fejléc kimarad; a `disable-model-invocation: true` a `kimaradt` mezőben. Az aláírás (a
    SKILL.md-k útja és ideje) változatlan → gyorstárból."""
    if not mappa or not Path(mappa).is_dir():
        return {}
    mappa = Path(mappa)
    alairas = _fa_alairas(mappa)
    g = _FA_GYORSTAR.get(str(mappa))
    if g is not None and g[0] == alairas:
        return {n: replace(b) for n, b in g[1].items()}
    ki: dict[str, Bejegyzes] = {}
    for skill_md in iter_skill_md(mappa):
        d = skill_md.parent
        if d.is_symlink() or skill_md.is_symlink() or d == mappa:
            continue
        try:
            fm, body = parse_frontmatter(skill_md.read_text(encoding="utf-8-sig", errors="replace")[:20000])
        except OSError:
            continue
        nev = str(fm.get("name") or d.name)[:MAX_NAME_LENGTH]
        leiras = str(fm.get("description") or "").strip()
        if not leiras:
            leiras = next((ln for ln in map(str.strip, body.strip().split("\n")) if ln and not ln.startswith("#")), "")
        if not nev or not leiras or not VALID_NAME_RE.match(nev):
            logger.warning("skill: a Hermes-útmutató fejléce hibás, kimarad: %s", d)
            continue
        if nev in ki:
            logger.warning("skill: két Hermes-útmutató azonos névvel (%s) — az első marad", nev)
            continue
        resz = d.relative_to(mappa).parts
        kat = resz[0] if len(resz) >= 2 else None
        b = Bejegyzes(nev=nev, leiras=leiras, fajta="utmutato", gyoker="utmutatok_hermes", kategoria=kat, mappa=d,
                      meta=fm, kulcsszavak=_kulcsszavak(fm.get("kulcsszavak")),
                      vegrehajto=str(fm.get("vegrehajto") or "bridge").strip().lower())
        if str(fm.get("disable-model-invocation", "")).lower() == "true":
            b.kimaradt = str(fm.get("kimaradt") or "kikapcsolva")
        elif str(fm.get("allapot") or "").strip().lower() == "alvo":
            # a skill-átvétel (12-02) jelölése: a külső program vagy fiók, amit vár, nálunk nincs meg — a modell nem
            # látja és nem tölti be; a kabin az okkal mutatja
            b.kimaradt = "alvó: " + str(fm.get("alvo_ok") or "a szükséges külső program vagy fiók nincs meg")
        ki[nev] = b
    _FA_GYORSTAR[str(mappa)] = (alairas, {n: replace(b) for n, b in ki.items()})
    return ki


def nod_utmutatok(mappa: Path) -> dict[str, Bejegyzes]:
    """A `utmutatok/<név>/SKILL.md` (Nod-formátum, `eljaras.utmutatok` szabályaival)."""
    ki = {}
    for nev, m in E.utmutatok(mappa, kimaradtak=True).items():
        meta, _ = E._fejlec(m["ut"].read_text(encoding="utf-8"))
        ki[nev] = Bejegyzes(nev=nev, leiras=m["leiras"], fajta="utmutato", gyoker="utmutatok", mappa=m["ut"].parent,
                            meta=meta, kulcsszavak=list(m.get("kulcsszavak") or []), kimaradt=m.get("kimaradt") or "")
    return ki


def _pg_bejegyzes(h: str, n: str, skill_md: str, rekord: dict | None) -> Bejegyzes:
    fm, _ = parse_frontmatter(skill_md)
    rek = _backfilled(rekord)
    return Bejegyzes(nev=n, leiras=str(fm.get("description") or "").strip().strip("'\""), fajta="tanult", gyoker="pg",
                     kategoria=rek.get("kategoria"), hatokor=h, meta=fm, kulcsszavak=_kulcsszavak(fm.get("kulcsszavak")),
                     rekord=rek)


# ══ 4. HASZNÁLATI REKORD (Hermes tools/skill_usage.py, sorokban) ══════════════════════════════════════════════════

def _empty_record(most: float | None = None) -> dict[str, Any]:
    return {"created_by": None, "use_count": 0, "view_count": 0, "last_used_at": None, "last_viewed_at": None,
            "patch_count": 0, "patch_generation": 0, "last_reused_patch_generation": 0, "last_patched_at": None,
            "created_at": _most_iso(most), "state": STATE_ACTIVE, "pinned": False, "archived_at": None,
            "first_seen_at": None, "locked": False,
            # a Bridge mezői
            "kategoria": None, "forras": "", "kudarc_sor": 0, "elavult": False, "elavult_ido": 0.0, "alap": None,
            "telepites": None, "regi_verziok": []}


def _backfilled(rec: Any) -> dict[str, Any]:
    if not isinstance(rec, dict):
        return _empty_record()
    return {**rec, **{k: v for k, v in _empty_record().items() if k not in rec}}


def _nonneg(v) -> int:
    try:
        return 0 if isinstance(v, bool) else max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def latest_activity_at(record: dict[str, Any]) -> str | None:
    """Newest use/view/patch timestamp; ``created_at`` is excluded so never-active skills stay distinguishable."""
    stamps = [(iso_epoch(r), str(r)) for r in (record.get(k) for k in ("last_used_at", "last_viewed_at",
                                                                       "last_patched_at")) if iso_epoch(r)]
    return max(stamps)[1] if stamps else None


def _is_curator_managed_record(record: Any) -> bool:
    return isinstance(record, dict) and (record.get("created_by") == "agent" or record.get("agent_created") is True)


# ══ 5. A KÖNYVTÁR ════════════════════════════════════════════════════════════════════════════════════════════════

class _Visszagorget(Exception):
    """Egy írás-tranzakció hibás eredménye: a tranzakció visszagörget, a hívó az eredményt adja vissza."""

    def __init__(self, eredmeny: dict):
        super().__init__(eredmeny.get("error", ""))
        self.eredmeny = eredmeny


class Konyvtar:
    """Egy skill-tár (`skilltar`) és az útmutató-gyökerek. `gyokerek`: [(név, mappa)] — „utmutatok” (Nod-formátum)
    és „utmutatok_hermes” (kategóriás fa); tesztben bármelyik elhagyható."""

    def __init__(self, tar=None, *, gyokerek=None):
        self.tar = tar if tar is not None else ST.tar()
        self.gyokerek = list(gyokerek) if gyokerek is not None else [("utmutatok", UTMUTATO_MAPPA),
                                                                       ("utmutatok_hermes", HERMES_MAPPA)]

    # ── katalógus ──
    def utmutatok(self) -> dict[str, Bejegyzes]:
        """Az útmutatók (a kimaradtak is, jelölve). Névütközésnél az első gyökér nyer (a Nod a kézi, gondozott)."""
        ki: dict[str, Bejegyzes] = {}
        for nev, mappa in self.gyokerek:
            if mappa is None:
                continue
            resz = nod_utmutatok(Path(mappa)) if nev == "utmutatok" else hermes_utmutatok(Path(mappa))
            for n, b in resz.items():
                ki.setdefault(n, b)
        return ki

    def pg_bejegyzesek(self, hatokorok, *, archivalt: bool = False, tx=None) -> dict[str, Bejegyzes]:
        """A Postgres-skillek a megadott hatókörökben (a lista elején álló hatókör nyer)."""
        def fut(t):
            rek = t.allapotok(hatokorok)
            ki: dict[str, Bejegyzes] = {}
            for h in reversed(list(hatokorok)):
                for hh, n in t.skillek([h]):
                    r = rek.get((hh, n))
                    if not archivalt and (r or {}).get("state") == STATE_ARCHIVED:
                        continue
                    ki[n] = _pg_bejegyzes(hh, n, t.fajl(hh, n, "SKILL.md") or "", r)
            return ki
        if tx is not None:
            return fut(tx)
        with self.tar.tranzakcio() as t:
            return fut(t)

    def bejegyzesek(self, hatokor: str = KOMMANDANT, *, archivalt: bool = False, tx=None,
                    vegrehajto: str | None = "bridge") -> dict[str, Bejegyzes]:
        """Név → bejegyzés egy hatókör szemével: az útmutatók (a telemetria-rekordjukkal: zár, kitűzés), és rájuk a
        saját + közös Postgres-skillek (az útmutató átírt változata az eredetit takarja). A kimaradt útmutató és az
        elavult eljárás is benne van (jelölve). `vegrehajto`: a „faber” jelölésű útmutató (Claude Code-eszköznevek) csak
        a Faber olvasónak látszik; None = minden (a névütközés vizsgálata)."""
        def fut(t):
            ki = {n: b for n, b in self.utmutatok().items()
                  if vegrehajto is None or vegrehajto == "faber" or b.vegrehajto != "faber"}
            if ki:
                tel = t.allapotok([UTMUTATO_TELEMETRIA])
                for n, b in ki.items():
                    if (UTMUTATO_TELEMETRIA, n) in tel:
                        b.rekord = _backfilled(tel[(UTMUTATO_TELEMETRIA, n)])
            ki.update(self.pg_bejegyzesek(list(dict.fromkeys([hatokor, KOZOS])), archivalt=archivalt, tx=t))
            return ki
        if tx is not None:
            return fut(tx)
        with self.tar.tranzakcio() as t:
            return fut(t)

    def keres(self, nev: str, hatokor: str = KOMMANDANT, *, archivalt: bool = False, tx=None,
              vegrehajto: str | None = "bridge") -> Bejegyzes | None:
        """Név szerint (a puszta név, a `kategória/név` alak, végül a frontmatter `name` mezője, ha egyértelmű)."""
        nev = str(nev or "").strip()
        b = self.bejegyzesek(hatokor, archivalt=archivalt, tx=tx, vegrehajto=vegrehajto)
        if nev in b:
            return b[nev]
        for e in b.values():
            if e.kategoria and f"{e.kategoria}/{e.nev}" == nev:
                return e
        alias = [e for e in b.values() if str(e.meta.get("name") or "") == nev]
        return alias[0] if len(alias) == 1 else None

    def fajlok(self, b: Bejegyzes, tx=None) -> dict[str, str]:
        """A csomag fájljai (út → szöveg). Útmutatónál a mappából: SKILL.md és a támogató mappák szöveges fájljai
        (szimbolikus link és bináris kimarad)."""
        if b.pg:
            if tx is not None:
                return tx.fajlok(b.hatokor, b.nev)
            with self.tar.tranzakcio() as t:
                return t.fajlok(b.hatokor, b.nev)
        ki = {}
        gy = b.mappa.resolve()
        for p in sorted(b.mappa.rglob("*")):
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(b.mappa)
            if rel.as_posix() != "SKILL.md" and (not rel.parts or rel.parts[0] not in ALLOWED_SUBDIRS):
                continue
            if gy not in p.resolve().parents:
                continue
            try:
                ki[rel.as_posix()] = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
        return ki

    # ── használat ──
    def _rekord_mod(self, t, h: str, n: str, fv) -> dict:
        rek = _backfilled(t.allapot(h, n))
        fv(rek)
        t.allapot_ir(h, n, rek)
        return rek

    def hasznalat(self, b: Bejegyzes, *, view: bool = True, most: float | None = None) -> None:
        """Hermes `bump_view` + `bump_use` (a betöltés használat). Útmutatónál a telemetria-hatókörben. SOHA nem dob."""
        h = b.hatokor if b.pg else UTMUTATO_TELEMETRIA
        iso = _most_iso(most)

        def fv(rec):
            if view:
                rec["view_count"] = _nonneg(rec.get("view_count")) + 1
                rec["last_viewed_at"] = iso
            uses, gen = _nonneg(rec.get("use_count")), _nonneg(rec.get("patch_generation"))
            last = min(_nonneg(rec.get("last_reused_patch_generation")), gen)
            rec.update(use_count=uses + 1, last_used_at=iso,
                       last_reused_patch_generation=gen if (uses > 0 and gen > last) else last)
        try:
            with self.tar.tranzakcio(ir=True) as t:
                if b.pg and t.fajl(h, b.nev, "SKILL.md") is None:
                    return
                self._rekord_mod(t, h, b.nev, fv)
        except Exception as e:  # noqa: BLE001 — telemetria, nem kapu
            logger.debug("skill: a használat nem íródott (%s): %s", b.nev, e)

    # ── napló (Hermes tools/skill_ledger.py) ──
    @staticmethod
    def _pillanat(t, h: str, n: str) -> list[dict]:
        return [{"path": ut, "sha256": t.blob_ir(c)} for ut, c in t.fajlok(h, n).items()]

    @staticmethod
    def _delta(before: list[dict], after: list[dict]) -> tuple[list[dict], list[dict]]:
        b_sha = {str(i.get("path")): i.get("sha256") for i in before}
        a_sha = {str(i.get("path")): i.get("sha256") for i in after}
        same = {p for p, s in b_sha.items() if a_sha.get(p) == s}
        return ([i for i in before if str(i.get("path")) not in same],
                [i for i in after if str(i.get("path")) not in same])

    def _naploz(self, t, action: str, h: str, n: str, before: list[dict], after: list[dict], *, k: IrasKor,
                evidence: dict | None = None) -> str:
        if action != "pre-rollback":
            before, after = self._delta(before or [], after or [])
        e = {"id": uuid.uuid4().hex[:12], "ts": _most_iso(), "hatokor": h, "skill": n, "actor": k.actor,
             "forras": k.forras, "action": action, "evidence": evidence or {}, "before": before or [],
             "after": after or []}
        t.naplo_ir(e)
        return e["id"]

    def naplo(self, *, hatokor: str | None = None, skill: str | None = None, limit: int | None = None) -> list[dict]:
        """A skill-napló, a legújabb elöl."""
        with self.tar.tranzakcio() as t:
            return t.naplo_lista(hatokor=hatokor, skill=skill, limit=limit)

    def regi_verziok(self, h: str, n: str, *, limit: int = E.VERZIO_MAX) -> list[dict]:
        """Az eljárás korábbi változatai a naplóból (a SKILL.md előtte-állapota), a legújabb elöl: {torzs, leiras,
        modositva}. A régi (kulcs–érték) tárból hozott verziók a végén."""
        ki = []
        with self.tar.tranzakcio() as t:
            for e in t.naplo_lista(hatokor=h, skill=n):
                if e.get("action") == "pre-rollback":
                    continue
                s = next((i.get("sha256") for i in e.get("before") or [] if i.get("path") == "SKILL.md"), None)
                c = t.blob(s) if s else None
                if c is None:
                    continue
                fm, body = parse_frontmatter(c)
                ki.append({"torzs": body.strip(), "leiras": str(fm.get("description") or ""),
                           "modositva": iso_epoch(e.get("ts"))})
            ki += list((_backfilled(t.allapot(h, n)).get("regi_verziok") or []))
        return ki[:limit]

    def verzio_szam(self, h: str, n: str, *, tx=None) -> int:
        """A korábbi változatok száma (mint `regi_verziok`, de a tartalom olvasása nélkül — a kabin listájához)."""
        def fut(t):
            db = sum(1 for e in t.naplo_lista(hatokor=h, skill=n) if e.get("action") != "pre-rollback"
                     and any(i.get("path") == "SKILL.md" for i in e.get("before") or []))
            return min(E.VERZIO_MAX, db + len(_backfilled(t.allapot(h, n)).get("regi_verziok") or []))
        if tx is not None:
            return fut(tx)
        with self.tar.tranzakcio() as t:
            return fut(t)

    def visszavon(self, azon: str, *, k: IrasKor | None = None) -> tuple[bool, str]:
        """Hermes `rollback_entry`: a bejegyzés ELŐTTE-állapotának visszaállítása, egy tranzakcióban. Előbb minden
        szükséges blob megvan-e (különben semmi nem változik), aztán egy „pre-rollback” biztonsági bejegyzés a mostani
        állapotról (így a visszavonás maga is visszavonható), végül a „rollback” bejegyzés. A zárolt skillt csak a
        Kommandant vonhatja vissza."""
        k = k or aktiv()
        try:
            with self.tar.tranzakcio(ir=True) as t:
                e = t.naplo_egy(azon)
                if e is None:
                    return False, f"no ledger entry with id '{azon}'"
                h, n = e.get("hatokor") or "", e.get("skill") or ""
                rek = t.allapot(h, n)
                if (rek or {}).get("locked") and not k.kommandant:
                    return False, f"Refusing rollback: {_lock_refusal(n)}"
                before, after = list(e.get("before") or []), list(e.get("after") or [])
                for item in before:
                    if t.blob(str(item.get("sha256", ""))) is None:
                        return False, (f"missing blob {item.get('sha256')} for {item.get('path')}; "
                                       "rollback aborted, nothing was changed")
                touched = {str(i["path"]) for i in before + after if i.get("path")}
                safety_before = [{"path": p, "sha256": t.blob_ir(c)} for p in sorted(touched)
                                 if (c := t.fajl(h, n, p)) is not None]
                safety_id = self._naploz(t, "pre-rollback", h, n, safety_before, safety_before, k=k,
                                         evidence={"rollback_target": azon})
                before_paths = {str(i["path"]) for i in before}
                for item in before:
                    t.fajl_ir(h, n, str(item["path"]), t.blob(str(item["sha256"])))
                restored, removed = len(before), 0
                for item in after:
                    p = str(item.get("path", ""))
                    if p and p not in before_paths and t.fajl_torol(h, n, p):
                        removed += 1
                allapot = (e.get("evidence") or {}).get("allapot") or {}
                if t.fajl(h, n, "SKILL.md") is None:
                    t.skill_fajlok_torol(h, n)
                    t.allapot_torol(h, n)
                else:
                    elotte_rek = (e.get("evidence") or {}).get("rekord")
                    rec = _backfilled(rek if rek is not None else elotte_rek)
                    if allapot.get("elotte"):
                        rec["state"] = allapot["elotte"]
                        rec["archived_at"] = _most_iso() if rec["state"] == STATE_ARCHIVED else None
                    rec.update(elavult=False, kudarc_sor=0, elavult_ido=0.0)
                    t.allapot_ir(h, n, rec)
                self._naploz(t, "rollback", h, n, safety_before, before, k=k,
                             evidence={"rollback_target": azon, "restored": restored, "removed": removed})
        except Exception as ex:  # noqa: BLE001
            return False, (f"pre-rollback safety capture failed ({ex}); rollback aborted and "
                           "current skills were not changed")
        return True, (f"rolled back entry {azon} ({e.get('action')} on '{n}'): {restored} file(s) restored, "
                      f"{removed} removed. Safety entry {safety_id} captured the pre-rollback state.")

    def utolso_bejegyzes(self, nev: str, hatokor: str = KOMMANDANT, *, tartalmi: bool = True) -> dict | None:
        """Egy skill legutóbbi naplóbejegyzése (a „pre-rollback” nem); `tartalmi`: csak amelyiknek van SKILL.md
        előtte-állapota (azaz visszavonható tartalmi változás)."""
        for e in self.naplo(hatokor=hatokor, skill=nev):
            if e.get("action") == "pre-rollback":
                continue
            if not tartalmi or any(i.get("path") == "SKILL.md" for i in e.get("before") or []):
                return e
        return None

    def utolso_visszavonasa(self, nev: str, hatokor: str = KOMMANDANT, *, k: IrasKor | None = None) -> tuple[bool, str]:
        """Egylépéses visszavonás: a skill legutóbbi módosításának visszavonása (a visszavonás visszavonása = újra)."""
        e = self.utolso_bejegyzes(nev, hatokor, tartalmi=False)
        if e is None:
            return False, f"no ledger entry for skill '{nev}'"
        return self.visszavon(e["id"], k=k)

    # ── olvasás (Hermes tools/skills_tool.py) ──
    def skills_list(self, category: str | None = None, *, k: IrasKor | None = None) -> str:
        """Tier 1: név + leírás (+ kategória). Az útmutatók leírása megbízható szöveg; a Postgres-skilleké (ügynök írta)
        egy adatblokkban (`sajat_leirasok`), a listában csak a nevük."""
        k = k or aktiv()
        try:
            b = self.bejegyzesek(k.hatokor, vegrehajto=k.vegrehajto)
            sorok, sajat = [], []
            for e in b.values():
                if e.kimaradt or e.elavult:
                    continue
                if category and e.kategoria != category:
                    continue
                if e.pg:
                    sorok.append({"name": e.nev, "description": "", "category": e.kategoria, "sajat": True})
                    sajat.append(f"- {e.nev}: {clip_skill_description(e.leiras)}")
                else:
                    sorok.append({"name": e.nev, "description": clip_skill_description(e.leiras),
                                  "category": e.kategoria})
            if not sorok:
                return _json({"success": True, "skills": [], "categories": [], "message": "No skills found."})
            sorok.sort(key=lambda s: (s.get("category") or "", s["name"]))
            ki = {"success": True, "skills": sorok,
                  "categories": sorted({s["category"] for s in sorok if s.get("category")}), "count": len(sorok),
                  "hint": "Use skill_view(name) to see full content, tags, and linked files"}
            if sajat:
                ki["sajat_leirasok"] = E.adatkent("\n".join(sajat), "a Bridge saját skilljei")
            return _json(ki)
        except Exception as e:  # noqa: BLE001
            return _json(_err(str(e)))

    def skill_view(self, name: str, file_path: str | None = None, *, k: IrasKor | None = None,
                   most: float | None = None) -> str:
        """A SKILL.md (vagy egy támogató fájl) JSON-ban. A Postgres-skill tartalma ADATBLOKKBAN. Jelöli olvasottnak
        (olvasás írás előtt), és használatnak számít."""
        k = k or aktiv()
        try:
            nev = str(name or "").strip()
            if (PurePosixPath(nev).is_absolute() or re.match(r"^[A-Za-z]:", nev)) and nev:
                return _json(_err("Skill name must be a relative path within the skills directory.",
                                  hint="Use a skill name or relative path within the skills directory."))
            if _has_traversal(nev):
                return _json(_err("Skill name cannot contain '..' path traversal components.",
                                  hint="Use a skill name or relative path within the skills directory."))
            b = self.keres(nev, k.hatokor, vegrehajto=k.vegrehajto)
            if b is None:
                return _json(_err(f"Skill '{nev}' not found.", hint="Use skills_list to see available skills."))
            if b.kimaradt:
                return _json(_err(f"Skill '{b.nev}' is disabled ({b.kimaradt}). Do the task without it."))
            fajlok = self.fajlok(b)
            if file_path:
                if _has_traversal(file_path):
                    return _json(_err("Path traversal ('..') is not allowed.",
                                      hint="Use a relative path within the skill directory"))
                ut = _norm_ut(file_path)
                if ut not in fajlok:
                    return _json(_err(f"File '{file_path}' not found in skill '{b.nev}'.",
                                      available_files=_linked_files(fajlok) or None,
                                      hint="Use one of the available file paths listed above"))
                tartalom = fajlok[ut]
                jelol_olvasva(b.nev, ut, k)
                self.hasznalat(b, most=most)
                return _json({"success": True, "name": b.nev, "file": ut,
                              "content": E.adatkent(tartalom, f"{b.nev}/{ut}") if b.pg else tartalom,
                              "file_type": PurePosixPath(ut).suffix})
            content = fajlok.get("SKILL.md", "")
            fm, _ = parse_frontmatter(content)
            meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
            hmeta = (meta.get("hermes") or {}) if isinstance(meta, dict) else {}
            linked = _linked_files(fajlok)
            jelol_olvasva(b.nev, "SKILL.md", k)
            self.hasznalat(b, most=most)
            ki = {"success": True, "name": b.nev, "description": b.leiras if not b.pg else "",
                  "tags": _parse_tags(hmeta.get("tags") or fm.get("tags", "")),
                  "related_skills": _parse_tags(hmeta.get("related_skills") or fm.get("related_skills", "")),
                  "content": E.adatkent(content, b.nev) if b.pg else content,
                  "path": b.utvonal, "category": b.kategoria, "linked_files": linked or None,
                  "usage_hint": ("To view linked files, call skill_view(name, file_path) where file_path is e.g. "
                                 "'references/api.md' or 'assets/config.yaml'") if linked else None}
            if b.pg:
                ki["sajat"] = True
            return _json(ki)
        except Exception as e:  # noqa: BLE001
            return _json(_err(str(e)))

    # ── írás: őrök (Hermes tools/skill_manager_guards.py) ──
    @staticmethod
    def _iras_kapu(k: IrasKor) -> dict | None:
        """A Bridge szabálya: háttérben induló kör nem ír — kivéve a tanulókört (12-02) és a saját írókat."""
        if k.forras in (FORRAS_KOMMANDANT, FORRAS_TANULOKOR, FORRAS_KURATOR, FORRAS_TELEPITES) or k.irhat:
            return None
        return _err("háttérben induló kör nem írhat eljárást (csak olvashat)")

    def _preflight(self, t, action: str, name: str, k: IrasKor) -> dict | None:
        """A zár (minden módosító műveletre) és a háttér törlés-őre."""
        if action != "create" and name:
            b = self.keres(name, k.hatokor, archivalt=True, tx=t)
            if b is not None and b.zarolt and not k.kommandant:
                return _err(f"Refusing {action}: {_lock_refusal(b.nev)}", _locked=True)
            if action == "delete" and b is not None:
                return self._hatter_torles_or(b, k)
        return None

    @staticmethod
    def _hatter_torles_or(b: Bejegyzes, k: IrasKor) -> dict | None:
        """Hermes `_background_review_delete_guard`: a tanulókör csak a kurátor-kezelt (ügynök írta) skillt archiválja."""
        if not k.hatter:
            return None
        refuse = "Refusing background curator delete for"
        if b.kituzott:
            return _err(f"{refuse} pinned skill '{b.nev}': pinned skills "
                        f"are off-limits to autonomous maintenance. Leave it as it is.")
        if not b.pg:
            return _err(f"{refuse} bundled skill '{b.nev}'.")
        if (b.rekord or {}).get("created_by") == "installed":
            return _err(f"{refuse} hub-installed skill '{b.nev}'.")
        if not _is_curator_managed_record(b.rekord):
            detail = f"created_by={(b.rekord or {}).get('created_by')!r}"
            return _err(f"{refuse} skill '{b.nev}': the skill is not "
                        f"curator-managed ({detail}). Only curator-managed skills may be archived "
                        f"autonomously.")
        return None

    @staticmethod
    def _olvasas_or(k: IrasKor, b: Bejegyzes, ut: str, action: str, label: str) -> dict | None:
        """OLVASÁS ÍRÁS ELŐTT (Hermes `_background_review_read_before_write_guard`) — nálunk minden ügynöki írásra."""
        if not k.ugynok or _olvasta(k, (b.nev, b.meta.get("name")), ut):
            return None
        if k.hatter:
            return _err(
                f"Refusing background curator {action} for skill '{b.nev}': the current {label} "
                f"content has not been loaded in this review turn. Call skill_view(name) for SKILL.md, or "
                f"skill_view(name, file_path=...) for a supporting file, then retry the write using the "
                f"content just returned.", _read_before_write_required=True)
        return _err(
            f"Refusing {action} for skill '{b.nev}': the current {label} content has not been loaded in this "
            f"turn. Call skill_view(name) for SKILL.md, or skill_view(name, file_path=...) for a supporting file, "
            f"then retry the write using the content just returned.", _read_before_write_required=True)

    def _tisztit(self, k: IrasKor, szoveg: str) -> str:
        """A Bridge tisztítása (titok → elutasítás, személyes adat → helyőrző) minden nem-telepítési írásra."""
        if k.forras == FORRAS_TELEPITES:
            return szoveg
        return E.tisztit(szoveg, titkok=k.titkok)

    def _szkenner(self, k: IrasKor, nev: str, elotte: dict[str, str], utana: dict[str, str],
                  erintett: set[str]) -> str | None:
        """Hermes `_security_scan_skill` + `_scan_baseline`: ügynöki írás után kötelező; csak a most BEVITT lelet
        állít meg (az előtte-állapot leletei kioltódnak). → hibaüzenet vagy None."""
        if not k.ugynok:
            return None
        try:
            from atvett.hermes_agent.tools import skills_guard as G
            alap = Counter()
            if elotte:
                _, kulcsok = _szkennel(elotte, nev, source="agent-created", csak={u for u in erintett if u in elotte})
                alap = Counter(kulcsok)
            r, kulcsok = _szkennel(utana, nev, source="agent-created", csak={u for u in erintett if u in utana})
            maradt, uj = Counter(alap), []
            for f, kulcs in zip(r.findings, kulcsok):
                if maradt[kulcs] > 0:
                    maradt[kulcs] -= 1
                else:
                    uj.append(f)
            r = replace(r, findings=uj, verdict=G._determine_verdict(uj))
            allowed, reason = G.should_allow_install(r)
            if allowed is None:
                logger.warning("Agent-created skill blocked (dangerous findings): %s", reason)
            if allowed is not True:
                return f"Security scan blocked this skill ({reason}):\n{G.format_scan_report(r)}"
        except Exception as e:  # noqa: BLE001 — a kötelező szkenner hibája nem engedheti át az írást
            logger.warning("Security scan failed for %s: %s", nev, e)
            return f"Security scan could not complete, so this skill was blocked: {e}"
        return None

    # ── írás: a célhely (saját hatókör; útmutató és közös skill → másolat íráskor) ──
    def _iras_hely(self, t, b: Bejegyzes, k: IrasKor) -> tuple[str, dict[str, str], bool]:
        """(hatókör, a csomag mostani fájljai, másolat-e). Útmutatónál és más hatókörű skillnél a csomag a saját
        hatókörbe másolódik (még nincs kiírva: a hívó írja ki a módosítással együtt)."""
        if b.pg and b.hatokor == k.hatokor:
            return b.hatokor, t.fajlok(b.hatokor, b.nev), False
        return k.hatokor, self.fajlok(b, tx=t), True

    def _masolat_ki(self, t, h: str, b: Bejegyzes, fajlok: dict[str, str], k: IrasKor) -> None:
        for ut, c in fajlok.items():
            t.fajl_ir(h, b.nev, ut, c)
        alap = f"{b.gyoker}:{b.utvonal}" if not b.pg else f"pg:{b.hatokor}/{b.nev}"
        rec = _backfilled(None)
        rec.update(created_by="agent" if k.ugynok else ("kommandant" if k.kommandant else None),
                   kategoria=b.kategoria, alap=alap, forras=k.forras, first_seen_at=_most_iso())
        t.allapot_ir(h, b.nev, rec)

    def _patch_utan(self, t, h: str, n: str, action: str) -> None:
        def fv(rec):
            rec["patch_count"] = _nonneg(rec.get("patch_count")) + 1
            rec["last_patched_at"] = _most_iso()
            rec["patch_generation"] = _nonneg(rec.get("patch_generation")) + 1
        self._rekord_mod(t, h, n, fv)

    # ── írás: a műveletek ──
    def _create(self, t, name: str, content: str, category: str | None, k: IrasKor) -> dict:
        if err := (_validate_name(name) or _validate_category(category)
                   or _validate_frontmatter(content) or _validate_content_size(content)):
            return _err(err)
        if (b := self.keres(name, k.hatokor, archivalt=True, tx=t, vegrehajto=None)) is not None:
            return _err(f"A skill named '{name}' already exists at {b.utvonal}.")
        try:
            content = self._tisztit(k, content)
        except E.EljarasElutasit as e:
            return _err(str(e))
        if err := (_description_budget_error(content) or _validate_frontmatter(content)):
            return _err(err)
        h = k.hatokor
        if err := self._szkenner(k, name, {}, {"SKILL.md": content}, {"SKILL.md"}):
            return _err(err)
        t.fajl_ir(h, name, "SKILL.md", content)
        rec = _backfilled(None)
        rec.update(created_by="agent" if k.ugynok else ("kommandant" if k.kommandant else k.forras),
                   kategoria=(category or "").strip() or None, forras=k.forras, first_seen_at=_most_iso(),
                   locked=k.kommandant)            # a Kommandant szövege ZÁR (az eljárás-szabály)
        t.allapot_ir(h, name, rec)
        self._naploz(t, "create", h, name, [], self._pillanat(t, h, name), k=k)
        ki = {"success": True, "message": f"Skill '{name}' created.",
              "path": "/".join(x for x in (h, category, name) if x), "_change": {"description":
                                                                                 _description_preview(content)},
              "hint": "To add reference files, templates, or scripts, use "
                      f"skill_manage(action='write_file', name='{name}', file_path='references/example.md', "
                      "file_content='...')"}
        if category:
            ki["category"] = category
        return ki

    def _irasra(self, t, name: str, k: IrasKor):
        """A módosítandó skill → (bejegyzés, hatókör, fájlok, másolat) | hibaszótár."""
        b = self.keres(name, k.hatokor, tx=t, vegrehajto=k.vegrehajto)
        if b is not None and b.kimaradt:
            return _err(f"Skill '{b.nev}' is disabled ({b.kimaradt}); it cannot be changed by an agent.")
        if b is None:
            return _err(f"Skill '{name}' not found. Use skills_list() to see available skills.")
        h, fajlok, masolat = self._iras_hely(t, b, k)
        return b, h, fajlok, masolat

    def _irj(self, t, b: Bejegyzes, h: str, regi: dict[str, str], uj: dict[str, str], masolat: bool, action: str,
             k: IrasKor, erintett: set[str], evidence: dict | None = None) -> dict | None:
        """A közös írás-út: szkenner, a sorok kiírása, a napló, a használat. → hiba vagy None."""
        if err := self._szkenner(k, b.nev, regi, uj, erintett):
            return _err(err)
        elotte = [] if masolat else self._pillanat(t, h, b.nev)
        if masolat:
            self._masolat_ki(t, h, b, regi, k)
        for ut in set(regi) - set(uj):
            t.fajl_torol(h, b.nev, ut)
        for ut, c in uj.items():
            if regi.get(ut) != c or masolat:
                t.fajl_ir(h, b.nev, ut, c)
        self._patch_utan(t, h, b.nev, action)
        if k.kommandant:                    # a Kommandant szerkesztése ZÁR (az eljárás-szabály)
            self._rekord_mod(t, h, b.nev, lambda rec: rec.update(locked=True))
        ev = dict(evidence or {})
        if masolat:
            ev["masolat_innen"] = b.utvonal
        self._naploz(t, action, h, b.nev, elotte, self._pillanat(t, h, b.nev), k=k, evidence=ev)
        return None

    def _edit(self, t, name: str, content: str, k: IrasKor) -> dict:
        if err := _validate_frontmatter(content) or _validate_content_size(content):
            return _err(err)
        r = self._irasra(t, name, k)
        if isinstance(r, dict):
            return r
        b, h, fajlok, masolat = r
        if g := self._olvasas_or(k, b, "SKILL.md", "edit", "SKILL.md"):
            return g
        try:
            content = self._tisztit(k, content)
        except E.EljarasElutasit as e:
            return _err(str(e))
        if err := (_description_budget_error(content, before=fajlok.get("SKILL.md")) or _validate_frontmatter(content)):
            return _err(err)
        if err := self._irj(t, b, h, fajlok, {**fajlok, "SKILL.md": content}, masolat, "edit", k, {"SKILL.md"}):
            return err
        return {"success": True, "message": f"Skill '{b.nev}' updated (full rewrite).",
                "path": "/".join(x for x in (h, b.kategoria, b.nev) if x),
                "_change": {"description": _description_preview(content)}}

    def _patch(self, t, name: str, old_string, new_string, file_path, replace_all: bool, k: IrasKor) -> dict:
        if not old_string:
            return _err(_PATCH_NEEDS_OLD_STRING)
        if new_string is None:
            return _err(_PATCH_NEEDS_NEW_STRING)
        if file_path and (err := _validate_file_path(file_path)):
            return _err(err)
        r = self._irasra(t, name, k)
        if isinstance(r, dict):
            return r
        b, h, fajlok, masolat = r
        ut = _norm_ut(file_path)
        label = file_path or "SKILL.md"
        if ut not in fajlok:
            return _err(f"File not found: {ut}")
        if g := self._olvasas_or(k, b, ut, "patch", label):
            return g
        content = fajlok[ut]
        if not str(old_string).strip():
            return _err("old_string is only whitespace — provide non-blank text to match. Set it "
                        "to the exact existing text the replacement should replace (read the file "
                        "first if unsure). Do not re-send this call unchanged.")
        if old_string == new_string:
            return _err(IDENTICAL_STRINGS_ERROR)
        db = content.count(old_string)
        if db == 0:
            return _err("Could not find a match for old_string in the file",
                        file_preview=_clip(content, 500, "..."))
        if db > 1 and not replace_all:
            return _err(f"Found {db} matches for old_string. Provide more context to make it unique, or use "
                        f"replace_all=True.", file_preview=_clip(content, 500, "..."))
        uj = content.replace(old_string, new_string) if replace_all else content.replace(old_string, new_string, 1)
        n_csere = db if replace_all else 1
        if err := _validate_content_size(uj, label=label):
            return _err(err)
        if ut == "SKILL.md" and (err := _validate_frontmatter(uj)):
            return _err(f"Patch would break SKILL.md structure: {err}")
        try:
            uj = self._tisztit(k, uj)
        except E.EljarasElutasit as e:
            return _err(str(e))
        if ut == "SKILL.md" and (err := _description_budget_error(uj, before=content)):
            return _err(err)
        if err := self._irj(t, b, h, fajlok, {**fajlok, ut: uj}, masolat, "patch", k, {ut},
                            evidence={"file_path": file_path} if file_path else None):
            return err
        return {"success": True,
                "message": f"Patched {label} in skill '{b.nev}' ({n_csere} replacement{'s' if n_csere > 1 else ''}).",
                "_change": {"old": _clip(str(old_string), 200, "…"), "new": _clip(str(new_string), 200, "…")}}

    def _write_file(self, t, name: str, file_path: str, file_content, k: IrasKor) -> dict:
        if err := _validate_file_path(file_path):
            return _err(err)
        if file_content is None:
            return _err("file_content is required.")
        if (n_bajt := len(str(file_content).encode("utf-8"))) > MAX_SKILL_FILE_BYTES:
            return _err(f"File content is {n_bajt:,} bytes (limit: {MAX_SKILL_FILE_BYTES:,} "
                        f"bytes / 1 MiB). Consider splitting into smaller files.")
        if err := _validate_content_size(str(file_content), label=file_path):
            return _err(err)
        b = self.keres(name, k.hatokor, tx=t, vegrehajto=k.vegrehajto)
        if b is None or b.kimaradt:
            return _err(f"Skill '{name}' not found. Use skills_list() to see available skills. "
                        "Create it first with action='create'.")
        h, fajlok, masolat = self._iras_hely(t, b, k)
        ut = _norm_ut(file_path)
        if ut in fajlok and (g := self._olvasas_or(k, b, ut, "write_file", file_path)):
            return g
        try:
            tartalom = self._tisztit(k, str(file_content))
        except E.EljarasElutasit as e:
            return _err(str(e))
        if ut == "SKILL.md":
            if err := (_validate_frontmatter(tartalom)
                       or _description_budget_error(tartalom, before=fajlok.get("SKILL.md"))):
                return _err(err)
        if err := self._irj(t, b, h, fajlok, {**fajlok, ut: tartalom}, masolat, "write_file", k, {ut},
                            evidence={"file_path": file_path}):
            return err
        return {"success": True, "message": f"File '{file_path}' written to skill '{b.nev}'.",
                "path": "/".join(x for x in (h, b.kategoria, b.nev, ut) if x)}

    def _remove_file(self, t, name: str, file_path: str, k: IrasKor) -> dict:
        if err := _validate_file_path(file_path):
            return _err(err)
        b = self.keres(name, k.hatokor, tx=t)
        if b is None:
            return _err(f"Skill '{name}' not found. Use skills_list() to see available skills.")
        h, fajlok, masolat = self._iras_hely(t, b, k)
        ut = _norm_ut(file_path)
        if ut == "SKILL.md" or ut not in fajlok:
            return _err(f"File '{file_path}' not found in skill '{b.nev}'.",
                        available_files=[u for u in fajlok if u != "SKILL.md"] or None)
        if g := self._olvasas_or(k, b, ut, "remove_file", file_path):
            return g
        uj = {u: c for u, c in fajlok.items() if u != ut}
        if err := self._irj(t, b, h, fajlok, uj, masolat, "remove_file", k, set(),
                            evidence={"file_path": file_path}):
            return err
        return {"success": True, "message": f"File '{file_path}' removed from skill '{b.nev}'."}

    def _delete(self, t, name: str, absorbed_into, k: IrasKor) -> dict:
        """Ügynöki törlés = ARCHIVÁLÁS (soha nem töröl); a Kommandant törlése végleges, de naplózott (visszavonható)."""
        b = self.keres(name, k.hatokor, tx=t)
        if b is None:
            return _err(f"Skill '{name}' not found. Use skills_list() to see available skills.")
        if k.hatter and not (isinstance(absorbed_into, str) and absorbed_into.strip()):
            return _err(
                f"Refusing background curator delete of skill '{b.nev}': the consolidation pass may only "
                f"archive a skill it has absorbed into an umbrella. Pass absorbed_into=<umbrella> (the "
                f"umbrella must already exist) to record a verified consolidation. Pruning a skill with no "
                f"forwarding target is not permitted here — the deterministic inactivity prune handles "
                f"staleness archival separately. Keeping '{b.nev}' active.", _fail_closed=True)
        if b.kituzott and not k.kommandant:
            return _err(f"Skill '{b.nev}' is pinned and cannot be deleted by skill_manage. Patches and edits "
                        f"are allowed on pinned skills; only deletion is blocked.")
        if not b.pg:
            return _err(f"Skill '{b.nev}' is a built-in guide ({b.gyoker}) and cannot be deleted. Patches and edits "
                        "are still allowed (they create the Bridge's own version).")
        if b.hatokor != k.hatokor:
            return _err(f"Skill '{b.nev}' belongs to scope '{b.hatokor}'; only a writer of that scope can delete it.")
        target = absorbed_into.strip() if isinstance(absorbed_into, str) else ""
        if target:
            if target == b.nev:
                return _err(f"absorbed_into='{target}' cannot equal the skill being deleted.")
            if self.keres(target, k.hatokor, tx=t) is None:
                return _err(f"absorbed_into='{target}' does not exist. "
                            f"Create or patch the umbrella skill first, then retry the delete.")
        note = f" Content absorbed into '{target}'." if target else ""
        if not k.kommandant:
            ok, msg = self._archival_tx(t, b.hatokor, b.nev, k, evidence={"absorbed_into": absorbed_into})
            if not ok:
                return _err(msg)
            return {"success": True, "message": f"Skill '{b.nev}' archived ({msg}).{note}", "_archived": True}
        self._torol_tx(t, b.hatokor, b.nev, k, evidence={"absorbed_into": absorbed_into})
        return {"success": True, "message": f"Skill '{b.nev}' deleted.{note}"}

    # ── archiválás, visszahozás, végleges törlés (a kurátor is ezeket hívja) ──
    def _archival_tx(self, t, h: str, n: str, k: IrasKor, *, evidence: dict | None = None) -> tuple[bool, str]:
        rek = t.allapot(h, n)
        if t.fajl(h, n, "SKILL.md") is None:
            return False, f"skill '{n}' not found"
        rec = _backfilled(rek)
        if rec.get("state") == STATE_ARCHIVED:
            return True, "already archived"
        elotte = rec.get("state") or STATE_ACTIVE
        rec.update(state=STATE_ARCHIVED, archived_at=_most_iso())
        t.allapot_ir(h, n, rec)
        pill = self._pillanat(t, h, n)
        self._naploz(t, "archive", h, n, pill, pill, k=k,
                     evidence={**(evidence or {}), "allapot": {"elotte": elotte, "utana": STATE_ARCHIVED}})
        return True, f"archived in scope '{h}'"

    def archival(self, nev: str, hatokor: str = KOMMANDANT, *, k: IrasKor | None = None) -> tuple[bool, str]:
        k = k or aktiv()
        with self.tar.tranzakcio(ir=True) as t:
            rek = t.allapot(hatokor, nev)
            if (rek or {}).get("locked") and not k.kommandant:
                return False, _lock_refusal(nev)
            return self._archival_tx(t, hatokor, nev, k)

    def visszahoz(self, nev: str, hatokor: str = KOMMANDANT, *, k: IrasKor | None = None) -> tuple[bool, str]:
        """Hermes `restore_skill`: archivált → aktív (naplózva)."""
        k = k or aktiv()
        with self.tar.tranzakcio(ir=True) as t:
            if t.fajl(hatokor, nev, "SKILL.md") is None:
                return False, f"skill '{nev}' not found in archive"
            rec = _backfilled(t.allapot(hatokor, nev))
            if rec.get("state") != STATE_ARCHIVED:
                return False, f"skill '{nev}' not found in archive"
            if nev in self.utmutatok() and not rec.get("alap"):
                return False, f"skill '{nev}' is now bundled; restore would shadow the upstream version"
            rec.update(state=STATE_ACTIVE, archived_at=None, first_seen_at=_most_iso(), created_at=_most_iso())
            t.allapot_ir(hatokor, nev, rec)
            pill = self._pillanat(t, hatokor, nev)
            self._naploz(t, "restore", hatokor, nev, pill, pill, k=k,
                         evidence={"allapot": {"elotte": STATE_ARCHIVED, "utana": STATE_ACTIVE}})
        return True, f"restored to scope '{hatokor}'"

    def _torol_tx(self, t, h: str, n: str, k: IrasKor, *, evidence: dict | None = None) -> None:
        elotte = self._pillanat(t, h, n)
        rek = t.allapot(h, n)
        t.skill_fajlok_torol(h, n)
        t.allapot_torol(h, n)
        self._naploz(t, "delete", h, n, elotte, [], k=k, evidence={**(evidence or {}), "rekord": rek})

    def torol_vegleg(self, nev: str, hatokor: str = KOMMANDANT) -> bool:
        """A Kommandant törlése (a kabin): a sorok törlődnek, a napló megőrzi őket (visszavonható)."""
        with self.tar.tranzakcio(ir=True) as t:
            if t.fajl(hatokor, nev, "SKILL.md") is None:
                return False
            self._torol_tx(t, hatokor, nev, IrasKor(forras=FORRAS_KOMMANDANT, hatokor=hatokor, irhat=True))
        return True

    def _jelzo(self, nev: str, hatokor: str, mezo: str, ertek: bool) -> bool:
        with self.tar.tranzakcio(ir=True) as t:
            b = self.keres(nev, hatokor, archivalt=True, tx=t)
            if b is None:
                return False
            h = b.hatokor if b.pg else UTMUTATO_TELEMETRIA
            self._rekord_mod(t, h, b.nev, lambda rec: rec.update({mezo: bool(ertek)}))
        return True

    def kituz(self, nev: str, ertek: bool = True, hatokor: str = KOMMANDANT) -> bool:
        """Hermes `set_pinned`: a kitűzött skillt a kurátor nem archiválja, és ügynök nem törli (a Kommandant kérése)."""
        return self._jelzo(nev, hatokor, "pinned", ertek)

    def zarol(self, nev: str, ertek: bool = True, hatokor: str = KOMMANDANT) -> bool:
        """Hermes `set_locked`: a zárolt skillhez semmilyen ügynök nem nyúl (a Kommandant döntése; csak ő old fel)."""
        return self._jelzo(nev, hatokor, "locked", ertek)

    # ── skill_manage ──
    def skill_manage(self, action: str = "", name: str = "", content: str | None = None, category: str | None = None,
                     file_path: str | None = None, file_content: str | None = None, old_string: str | None = None,
                     new_string: str | None = None, replace_all: bool = False, absorbed_into: str | None = None,
                     operations=None, *, k: IrasKor | None = None, **_kw) -> str:
        """Hermes `skill_manage`: a műveletek egy tranzakcióban; `operations` = atomi köteg. → JSON-szöveg."""
        k = k or aktiv()
        if (kapu := self._iras_kapu(k)) is not None:
            return _json(kapu)
        if operations is not None:
            return self._batch(operations, default_name=name or None, k=k)
        args = dict(content=content, category=category, file_path=file_path, file_content=file_content,
                    old_string=old_string, new_string=new_string, replace_all=replace_all,
                    absorbed_into=absorbed_into)
        try:
            with self.tar.tranzakcio(ir=True) as t:
                ki = self._egy(t, action, name, args, k)
                if not ki.get("success"):
                    raise _Visszagorget(ki)
        except _Visszagorget as v:
            ki = v.eredmeny
        except Exception as e:  # noqa: BLE001 — a tár hibája ne vigye el a kört
            logger.warning("skill_manage hibával (%s: %s)", type(e).__name__, str(e)[:200])
            ki = _err(f"a skill-tár most nem elérhető ({type(e).__name__})")
        return _json(ki)

    def _egy(self, t, action: str, name: str, a: dict, k: IrasKor) -> dict:
        if (pre := self._preflight(t, action, name, k)) is not None:
            return pre
        if (shape := _op_shape_error(action, a)) is not None:
            return _err(shape)
        if (name_err := _validate_name(name if action == "create" or not name else PurePosixPath(name).name)):
            return _err(name_err)
        if action == "create":
            return self._create(t, name, a["content"], a["category"], k)
        if action == "edit":
            return self._edit(t, name, a["content"], k)
        if action == "patch":
            if a["content"] and (a["old_string"] or a["new_string"] is not None):
                return _err(_PATCH_EITHER_OR)
            if a["content"]:
                return self._edit(t, name, a["content"], k)
            return self._patch(t, name, a["old_string"], a["new_string"], a["file_path"], bool(a["replace_all"]), k)
        if action == "delete":
            return self._delete(t, name, a["absorbed_into"], k)
        if action == "write_file":
            return self._write_file(t, name, a["file_path"], a["file_content"], k)
        if action == "remove_file":
            return self._remove_file(t, name, a["file_path"], k)
        return _err(f"Unknown action '{action}'. Use: create, edit, patch, delete, write_file, remove_file")

    def _batch(self, operations, default_name: str | None, k: IrasKor) -> str:
        """Hermes `_skill_manage_batch`: minden művelet egy tranzakcióban — bármelyik kudarca MINDEN érintett skillt
        visszagörget. A `delete` csak egyedül állhat."""
        if not isinstance(operations, list) or not operations:
            return _json(_err("operations must be a non-empty array."))
        if len(operations) > BATCH_MAX_OPS:
            return _json(_err(f"operations is capped at {BATCH_MAX_OPS} ops per call."))
        if any(isinstance(op, dict) and op.get("action") == "delete" for op in operations):
            if len(operations) != 1:
                return _json(_err("delete must be the SOLE op in its call — it doesn't "
                                  "compose with other ops' rollback."))
            nm = operations[0].get("name") or default_name
            if not nm:
                return _json(_err("operations[0] (delete) needs a 'name'."))
            return self.skill_manage(action="delete", name=nm, absorbed_into=operations[0].get("absorbed_into"), k=k)
        try:
            with self.tar.tranzakcio(ir=True) as t:
                names, err = self._batch_ervenyes(t, operations, default_name, k)
                if err is not None:
                    raise _Visszagorget(err)
                results = []
                for i, op in enumerate(operations):
                    a = {x: op.get(x) for x in ("content", "category", "file_path", "file_content", "old_string",
                                                "new_string", "absorbed_into")}
                    a["replace_all"] = bool(op.get("replace_all", False))
                    parsed = self._egy(t, op["action"], names[i], a, k)
                    if not parsed.get("success"):
                        fail = {"success": False,
                                "error": (f"operations[{i}] ({op['action']} on '{names[i]}') failed: "
                                          f"{parsed.get('error', 'unknown error')} — batch aborted, "
                                          f"all touched skills rolled back."),
                                "failed_index": i, "completed_before_failure": i}
                        for kk, v in parsed.items():
                            if kk not in ("success", "error") and v is not None:
                                fail.setdefault(kk, v)
                        raise _Visszagorget(fail)
                    results.append({"name": names[i], "action": op["action"], "file_path": op.get("file_path"),
                                    "success": True})
        except _Visszagorget as v:
            return _json(v.eredmeny)
        except Exception as e:  # noqa: BLE001
            logger.warning("skill_manage köteg hibával (%s: %s)", type(e).__name__, str(e)[:200])
            return _json(_err(f"a skill-tár most nem elérhető ({type(e).__name__}) — batch aborted, "
                              f"all touched skills rolled back."))
        return _json({"success": True, "operations_applied": len(results), "results": results})

    def _batch_ervenyes(self, t, operations, default_name, k: IrasKor):
        def fail(i, msg):
            return None, _err(f"operations[{i}]{msg}")
        names = []
        for i, op in enumerate(operations):
            if not isinstance(op, dict) or not op.get("action"):
                return fail(i, " needs an 'action'.")
            act = op["action"]
            if act not in _BATCH_OP_ACTIONS:
                return fail(i, f": unknown action '{act}'. Batchable: "
                               f"{', '.join(sorted(_BATCH_OP_ACTIONS))}; delete must be sole.")
            nm = op.get("name") or default_name
            if not nm:
                return fail(i, " needs a 'name' (the skill it targets).")
            if (shape_err := _op_shape_error(act, op)) is not None:
                return fail(i, f" ({act} on '{nm}'): {shape_err}")
            if act == "create" and (cat_err := _validate_category(op.get("category"))) is not None:
                return fail(i, f" ({act} on '{nm}'): {cat_err}")
            names.append(nm)
            if act == "create" and nm in names[:-1]:
                return fail(i, f": create for '{nm}' must precede that skill's other ops.")
            if (pre := self._preflight(t, act, nm, k)) is not None:
                return None, pre
        touched = set()
        for i, op in enumerate(operations):
            act, nm = op["action"], names[i]
            full_rewrite = act == "patch" and bool(op.get("content"))
            fp = (op.get("file_path") or "").strip()
            target = "SKILL.md" if (act == "create" or full_rewrite or not fp) else _norm_ut(fp.lstrip("/"))
            key = (nm, target)
            if (act in ("create", "write_file", "remove_file") or full_rewrite) and key in touched:
                return fail(i, f": {act} on '{target}' of skill '{nm}' — an earlier op in this "
                               f"batch already touched that file, and this op would silently discard its work. "
                               f"One destructive op (write_file/remove_file/full rewrite) per file per batch; put "
                               f"it first, or fold the change in. Patch chains are fine.")
            touched.add(key)
        return names, None

    # ── telepítés linkről ──
    def telepit(self, url: str, *, hatokor: str | None = None, kategoria: str | None = None, eroltet: bool = False,
                letolto=None, k: IrasKor | None = None) -> dict:
        """Egy GitHub- vagy skills.sh-linkről skill felvétele, rögzített commiton, a szkenner és a napló után.
        → {"success", "message", "name", "commit", "verdict", "files", "skipped"} | {"success": False, "error"}."""
        k = k or aktiv()
        if os.environ.get("SKILL_TELEPITES", "").strip().lower() in ("ki", "0", "off", "false"):
            return _err("a skill-telepítés ki van kapcsolva (SKILL_TELEPITES=ki)")
        if not (k.kommandant or k.forras == FORRAS_TELEPITES or (k.irhat and not k.hatter and k.ugynok)):
            return _err("skill telepítése linkről csak a Kommandant kérésére megy")
        h = hatokor or k.hatokor
        letolto = letolto or _http_letolto
        try:
            link = link_ertelmez(url)
            csomag = _github_csomag(link, letolto)
        except (ValueError, RuntimeError, KeyError, json.JSONDecodeError) as e:
            return _err(f"a skill nem tölthető le: {e}")
        fajlok, commit, mappa = csomag["fajlok"], csomag["commit"], csomag["mappa"]
        skill_md = fajlok.get("SKILL.md") or ""
        if err := _validate_frontmatter(skill_md):
            return _err(err)
        fm, _ = parse_frontmatter(skill_md)
        nev = str(fm.get("name") or (mappa.rsplit("/", 1)[-1] if mappa else link["repo"].split("/")[1])).strip()
        if err := _validate_name(nev):
            return _err(err)
        if err := _validate_category(kategoria):
            return _err(err)
        from atvett.hermes_agent.tools import skills_guard as G
        forras_id = f"{link['repo']}/{mappa}".rstrip("/")
        r, _ = _szkennel(fajlok, nev, source=forras_id)
        allowed, reason = G.should_allow_install(r, force=eroltet)
        if allowed is not True:
            return _err(f"Security scan blocked this skill ({reason}):\n{G.format_scan_report(r)}",
                        verdict=r.verdict, trust_level=r.trust_level)
        tk = IrasKor(forras=FORRAS_TELEPITES, hatokor=h, irhat=True)
        try:
            with self.tar.tranzakcio(ir=True) as t:
                if (b := self.keres(nev, h, archivalt=True, tx=t, vegrehajto=None)) is not None:
                    raise _Visszagorget(_err(f"A skill named '{nev}' already exists at {b.utvonal}."))
                for ut, c in fajlok.items():
                    t.fajl_ir(h, nev, ut, c)
                rec = _backfilled(None)
                telep = {"url": url, "repo": link["repo"], "commit": commit, "ut": mappa, "verdict": r.verdict,
                         "trust_level": r.trust_level, "ido": _most_iso(), "forras": link["forras"]}
                rec.update(created_by="installed", kategoria=kategoria or fm.get("category") or None,
                           forras="telepites", telepites=telep, first_seen_at=_most_iso())
                t.allapot_ir(h, nev, rec)
                self._naploz(t, "install", h, nev, [], self._pillanat(t, h, nev), k=tk,
                             evidence={**telep, "kero": k.forras})
        except _Visszagorget as v:
            return v.eredmeny
        return {"success": True, "message": f"Skill '{nev}' installed from {link['repo']}@{commit[:12]}.",
                "name": nev, "commit": commit, "repo": link["repo"], "path": mappa, "verdict": r.verdict,
                "trust_level": r.trust_level, "files": sorted(fajlok), "skipped": csomag["kihagyva"]}


def _lock_refusal(name: str) -> str:
    """Hermes `tools/skill_lock.skill_refusal` — az eleje szó szerint (a review-promptok erre építenek). A vége a
    SIABOT-elv szerint átírva: a Hermes „mondd meg a usernek, ő oldja fel” helyett a munka megy tovább a skill
    nélkül, és a jelentés egy sorban mondja, mit változtatna (a Kommandantot nem küldjük a kabinba)."""
    return (f"Skill '{name}' is locked by the user, so the agent cannot change it: skill_manage, "
            f"write_file, patch and terminal all refuse. Don't retry or work around it (no copying it "
            f"under another name). Finish the task without changing this skill, and say in one line of your "
            f"report what you would change in it.")


def _parse_tags(tags_value) -> list[str]:
    if not tags_value:
        return []
    if isinstance(tags_value, list):
        return [str(t).strip() for t in tags_value if t]
    tags_value = str(tags_value).strip()
    if tags_value.startswith("[") and tags_value.endswith("]"):
        tags_value = tags_value[1:-1]
    return [t.strip().strip("\"'") for t in tags_value.split(",") if t.strip()]


def _linked_files(fajlok: dict[str, str]) -> dict:
    ki: dict[str, list] = {}
    for ut in sorted(fajlok):
        resz = ut.split("/", 1)
        if len(resz) == 2 and resz[0] in ALLOWED_SUBDIRS:
            ki.setdefault(resz[0], []).append(ut)
    return ki


def _finding_keys(skill_dir: Path, findings) -> list[tuple[str, str, str, str]]:
    """Hermes `tools/skill_manager_scan._finding_keys`: (fájl, minta, súlyosság, a teljes forrássor sha256-ja)."""
    import hashlib
    lines: dict[str, list[bytes]] = {}
    keys = []
    for f in findings:
        if f.line > 0 and f.file not in lines:
            try:
                lines[f.file] = re.split(rb"\r\n|\r|\n", (skill_dir / f.file).read_bytes())
            except OSError:
                lines[f.file] = []
        src = lines.get(f.file, [])
        text = src[f.line - 1].strip() if 0 < f.line <= len(src) else f.match.encode("utf-8", "replace")
        keys.append((f.file, f.pattern_id, f.severity, hashlib.sha256(text).hexdigest()))
    return keys


def _szkennel(fajlok: dict[str, str], nev: str, *, source: str, csak: set[str] | None = None):
    """A csomag ideiglenes mappába írva (a Hermes-szkenner mappát vár), szkennelve. → (ScanResult, a leletek kulcsai).
    `csak`: a soronkénti minta-szkennelés ezekre a fájlokra (a szerkezeti ellenőrzés az egész csomagra fut)."""
    from atvett.hermes_agent.tools import skills_guard as G
    with tempfile.TemporaryDirectory(prefix="skill_szken_") as d:
        gy = Path(d) / (VALID_NAME_RE.match(nev) and nev or "skill")
        gy.mkdir()
        for ut, c in fajlok.items():
            p = gy / ut
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(c, encoding="utf-8")
        files = [gy / u for u in sorted(csak)] if csak is not None else None
        r = G.scan_skill(gy, source=source, files=files)
        return r, _finding_keys(gy, r.findings)


# ══ 6. TELEPÍTÉS: a link értelmezése és a letöltés (Hermes tools/skills_hub_github.py, skills_hub_skillssh.py) ═══

GITHUB_API = "https://api.github.com"
GITHUB_RAW = "https://raw.githubusercontent.com"
TELEPITES_MAX_FAJL = 60
TELEPITES_MAX_OSSZ = 4 * MAX_SKILL_FILE_BYTES
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_REPO_RESZ = re.compile(r"^[A-Za-z0-9_.-]+$")
_STANDARD_BASE_PATHS = ("skills/", ".agents/skills/", ".claude/skills/")


def link_ertelmez(url: str) -> dict:
    """GitHub-URL, skills.sh-link vagy `owner/repo/út` azonosító → {repo, ref, ut, skill, forras}."""
    s = str(url or "").strip()
    m = re.match(r"^https?://(?:www\.)?skills\.sh/(?P<o>[^/]+)/(?P<r>[^/]+)/(?P<s>[^/?#]+)/?(?:[?#].*)?$", s, re.I)
    if m:
        return _link(m["o"], m["r"], None, None, m["s"], "skills-sh")
    m = re.match(r"^https?://(?:www\.)?github\.com/(?P<o>[^/]+)/(?P<r>[^/?#]+?)(?:\.git)?"
                 r"(?:/(?P<kind>tree|blob)/(?P<rest>[^?#]+?))?/?(?:[?#].*)?$", s, re.I)
    if m:
        ref = ut = None
        if m["rest"]:
            ref, _, ut = m["rest"].partition("/")
            ut = ut.strip("/") or ""
            if m["kind"] == "blob":
                if not ut.endswith("SKILL.md"):
                    raise ValueError("a blob-link a SKILL.md-re mutasson")
                ut = ut[: -len("SKILL.md")].rstrip("/")
        return _link(m["o"], m["r"], ref, ut, None, "github")
    for elotag in ("skills-sh/", "skills.sh/"):
        if s.startswith(elotag):
            resz = s[len(elotag):].split("/")
            if len(resz) == 3:
                return _link(resz[0], resz[1], None, None, resz[2], "skills-sh")
    resz = s.strip("/").split("/", 2)
    if len(resz) >= 2 and "://" not in s and all(_REPO_RESZ.match(x) for x in resz[:2]):
        return _link(resz[0], resz[1], None, resz[2] if len(resz) == 3 else None, None, "github")
    raise ValueError("nem GitHub- vagy skills.sh-link")


def _link(o: str, r: str, ref, ut, skill, forras: str) -> dict:
    if not (_REPO_RESZ.match(o) and _REPO_RESZ.match(r)):
        raise ValueError("érvénytelen repó-név")
    if ut and (_has_traversal(ut) or ut.startswith("/")):
        raise ValueError("érvénytelen út")
    if skill and not _REPO_RESZ.match(skill):
        raise ValueError("érvénytelen skill-név")
    return {"repo": f"{o}/{r}", "ref": ref, "ut": ut, "skill": skill, "forras": forras}


def _http_letolto(url: str) -> bytes:
    """A valódi letöltés (csak api.github.com és raw.githubusercontent.com). Általános User-Agent: a Kommandant
    adatai nem mennek ki. A `GITHUB_TOKEN`, ha van, csak az API-hoz."""
    import httpx
    from urllib.parse import urlparse
    host = urlparse(url).hostname or ""
    if host not in ("api.github.com", "raw.githubusercontent.com"):
        raise RuntimeError(f"tiltott cím: {host}")
    fej = {"User-Agent": "claus-bridge-skill-telepito", "Accept": "application/vnd.github+json"}
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok and host == "api.github.com":
        fej["Authorization"] = f"Bearer {tok}"
    v = httpx.get(url, headers=fej, timeout=20.0, follow_redirects=False)
    if v.status_code != 200:
        raise RuntimeError(f"HTTP {v.status_code}: {url}")
    return v.content


def _github_json(letolto, url: str):
    return json.loads(letolto(url).decode("utf-8"))


def _github_csomag(link: dict, letolto) -> dict:
    """A link → {fajlok, commit, mappa, kihagyva}. A ref RÖGZÍTETT commitra oldva; a fa és minden fájl abból a
    commitból. Szimbolikus link a csomagban → elutasítva (Hermes: ez a forma szökési kísérlet)."""
    from urllib.parse import quote
    repo = link["repo"]
    ref = link.get("ref")
    if ref and _SHA40.match(ref):
        commit = ref
    else:
        commit = str(_github_json(letolto, f"{GITHUB_API}/repos/{repo}/commits/{quote(ref or 'HEAD', safe='')}")["sha"])
    if not _SHA40.match(commit):
        raise RuntimeError("a commit-azonosító nem oldható fel")
    fa = _github_json(letolto, f"{GITHUB_API}/repos/{repo}/git/trees/{commit}?recursive=1")
    elemek = [e for e in (fa.get("tree") or []) if isinstance(e, dict)]
    skill_mdk = [e["path"] for e in elemek if e.get("type") == "blob" and e.get("mode") != "120000"
                 and (e.get("path") == "SKILL.md" or str(e.get("path", "")).endswith("/SKILL.md"))]
    mappa = link.get("ut")
    if mappa is None and link.get("skill"):
        nev = link["skill"]
        jelolt = [p for p in skill_mdk if p == f"{nev}/SKILL.md" or p.endswith(f"/{nev}/SKILL.md")]
        jelolt.sort(key=lambda p: (not any(p.startswith(b) for b in _STANDARD_BASE_PATHS), len(p)))
        if not jelolt:
            raise RuntimeError(f"a(z) '{nev}' skill nincs a repóban ({repo}@{commit[:12]})")
        mappa = jelolt[0][: -len("SKILL.md")].rstrip("/")
    elif mappa is None:
        if len(skill_mdk) != 1:
            minta = ", ".join(sorted(p[: -len("/SKILL.md")] or "." for p in skill_mdk)[:10])
            raise RuntimeError(f"a repóban {len(skill_mdk)} skill van — adj meg egyet a linkben ({minta})")
        mappa = skill_mdk[0][: -len("SKILL.md")].rstrip("/")
    elotag = f"{mappa}/" if mappa else ""
    if f"{elotag}SKILL.md" not in skill_mdk:
        raise RuntimeError(f"nincs SKILL.md itt: {repo}/{elotag or '.'}")
    fajlok, kihagyva, ossz = {}, [], 0
    for e in elemek:
        p = str(e.get("path", ""))
        if not p.startswith(elotag) or e.get("type") == "tree":
            continue
        rel = p[len(elotag):]
        if e.get("mode") == "120000" or e.get("type") != "blob":
            raise RuntimeError(f"szimbolikus link vagy nem-fájl a csomagban: {rel}")
        base = rel.rsplit("/", 1)[-1]
        if base.startswith(".") or base.endswith(".pyc") or "__pycache__" in rel.split("/"):
            continue
        if rel != "SKILL.md" and rel.split("/", 1)[0] not in ALLOWED_SUBDIRS:
            kihagyva.append(rel)
            continue
        if len(fajlok) >= TELEPITES_MAX_FAJL:
            raise RuntimeError(f"túl sok fájl a csomagban (legfeljebb {TELEPITES_MAX_FAJL})")
        adat = letolto(f"{GITHUB_RAW}/{repo}/{commit}/{quote(p, safe='/')}")
        if len(adat) > MAX_SKILL_FILE_BYTES:
            raise RuntimeError(f"túl nagy fájl: {rel}")
        ossz += len(adat)
        if ossz > TELEPITES_MAX_OSSZ:
            raise RuntimeError("a csomag túl nagy")
        try:
            fajlok[rel] = adat.decode("utf-8")
        except UnicodeDecodeError:
            kihagyva.append(f"{rel} (bináris)")
    if "SKILL.md" not in fajlok:
        raise RuntimeError("a SKILL.md nem tölthető le")
    return {"fajlok": fajlok, "commit": commit, "mappa": mappa, "kihagyva": kihagyva}


# ══ 7. A MODUL SZINTJÉN: az alapértelmezett könyvtár ═════════════════════════════════════════════════════════════

_KONYVTAR: dict = {"k": None}


def konyvtar() -> Konyvtar:
    """A folyamat könyvtára: az eljárástár könyvtára (`eljaras_bekotes.tar_()`), így a modell, a kabin és a tanulókör
    ugyanazt látja; az eljárás-bekötés nélkül egy saját."""
    if _KONYVTAR["k"] is not None:
        return _KONYVTAR["k"]
    try:
        import eljaras_bekotes
        return eljaras_bekotes.tar_().konyvtar
    except Exception:  # noqa: BLE001
        _KONYVTAR["k"] = Konyvtar()
        return _KONYVTAR["k"]


def beallit(k: Konyvtar | None = None) -> None:
    """Tesztekhez: a modul-szintű függvények könyvtára (None: vissza az eljárástáréhoz)."""
    _KONYVTAR["k"] = k


def skills_list(category: str | None = None) -> str:
    return konyvtar().skills_list(category)


def skill_view(name: str, file_path: str | None = None) -> str:
    return konyvtar().skill_view(name, file_path)


def skill_manage(action: str = "", name: str = "", **kw) -> str:
    return konyvtar().skill_manage(action, name, **kw)


def telepit(url: str, **kw) -> dict:
    return konyvtar().telepit(url, **kw)


def naplo(**kw) -> list[dict]:
    return konyvtar().naplo(**kw)


def visszavon(azon: str) -> tuple[bool, str]:
    return konyvtar().visszavon(azon)
