"""A KÉSZ PISZKOZAT ELKÜLDÉSE a Kommandant szavára (2026-12-26).

MIÉRT
-----
A Kommandant: „Képesnek kell lennie erre, és arra is, h utasításra elküldje az emailt és a kitöltött, »megcsinált« munkát
is.” A kitöltött melléklet eddig a Piszkozatokban várt, a Bridge csak új, melléklet nélküli levelet tudott küldeni.

HOGYAN
------
A `send_email` `draft_id` mezője (nem új eszköz: így a bizalmi kapu `kuld` osztálya és minden tiltólista már fedi).
  1. CSAK a Kommandant élő körében, Claude-modellel. Háttérkör, ügynök, ügy köre: kódból tiltva, a kapu előtt.
  2. Az engedély a Kommandant SAJÁT szava ebben az üzenetben („küldd el Mártának”): az idézett szöveg, a melléklet, a levél
     és az ügynök szövege nem az. Egyértelmű utasításra nem kérdez vissza.
  3. Egyszer kérdez, ha bármi nem egyértelmű (`okok`): más vagy több címzett, több piszkozat, üres vagy elbukott mező,
     hiányzó melléklet. A kérdést a KÓD küldi ki (címzett, tárgy, melléklet, szöveg, hiány), és kapu-javaslatként tárolja;
     a következő „igen” / „küldd” pontosan azt küldi (`igen_kezel`), a tartalom lenyomatával. Ha a piszkozat közben
     változott, újra kérdez.
  4. Egyszer megy el: a küldést egy atomi foglalás előzi meg (`bridge_kv`, sorzár). Bizonytalan hibánál nincs ismétlés: az
     Elküldött mappát nézi meg, és kimondja, mit talált.
  5. „Elküldve” csak a visszaolvasás után: címzett, szál, a melléklet neve és SHA-256-a.

MIT AD
------
`eszkoz` (az eszközhívás), `jovahagyott` (a kabin gombja utáni végrehajtás), `igen_kezel` (az egyszavas válasz),
`feljegyez` (a kitöltés hiányai a piszkozathoz). Kapcsoló: `PISZKOZAT_KULDES` (alap: be).
"""
from __future__ import annotations

import asyncio
import email
import email.policy
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from email.utils import getaddresses
from zoneinfo import ZoneInfo

import bizalom
import pgtar

logger = logging.getLogger("piszkozat_kuldes")

MUVELET = "send_email"
FORRAS = "piszkozat-kuldes"              # a javaslat-sor `forras_kor`-a: csak az itt feltett kérdésre adott igen küld
KERES = "keres"
SZOVEG_KAR = 1500                        # ennyi látszik a levélből a kérdésben
UTASITAS_KAR = 1000                      # hosszabb üzenetben (bemásolt szöveg) a „küldd el” nem egyértelmű
FUT_ELAVUL_S = 600                       # ennyi után a félbeszakadt küldés bizonytalan
KERES_MAX = 20
ELKULDOTT_VAR_S = (2, 5)                 # bizonytalan hibánál ennyit vár az Elküldött mappa két megnézése előtt
HATAROZOTT_HIBA = frozenset({400, 401, 403, 429})      # a Gmail nem vette át; a 404 nem ilyen: az ismételt kérés is azt kap


class Bizonytalan(Exception):
    """A küldés sorsa ismeretlen; a szöveg a Kommandantnak szól."""


def bekapcsolva() -> bool:
    return os.environ.get("PISZKOZAT_KULDES", "1").strip().lower() not in ("0", "ki", "off", "false", "nem")


def piszkozat_e(args) -> bool:
    return isinstance(args, dict) and bool(str(args.get("draft_id") or "").strip())


def _json(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False)


def _hiba(s: str) -> str:
    return _json({"error": s})


# ══ 1. A KOMMANDANT SZAVA ══════════════════════════════════════════════════════════════════════════════════════

_KULD = re.compile(r"\b(el|ki)?kuld(d|jed|heted|jetek|hetitek)\b|\b(mehet|menjen)\s+((vissza|ki|el)\b|neki|nekik|a\s+level|[a-z]{2,}(nak|nek))\b|"
                   r"\bel\s+(kell|lehet)\s+kuldeni\b")
_NE = re.compile(r"\bne\b[^.!?\n]{0,40}\bkuld|\bkuld\w*\s+(meg\s+)?ne\b|\bmeg\s+ne\b|\bnem\s+kell\s+(el)?kuld|\bne\s+menjen\b")
#: feltétel, későbbi idő, másnak a szava, másik csatorna, saját magának: a „küldd” ott van, de nem erre a levélre, most
_FELTETEL = re.compile(r"\bmielott\b|\bmajd\b|\bkesobb\b|\bholnap|\bvarj\b|\bha\b(?!\s+(kesz|megvan|elkeszult|kitoltotted))|"
                       r"\b(irta|irja|kerte|keri|mondta|szerint|uzente)\b[^.!?\n]*\bkuld|"
                       r"\bsignal|\bviber|\btelegram|\bmessenger|\bwhatsapp|\bnekem\b")
_IDEZET = re.compile(r"„[^”“\"]*[”“\"]|\"[^\"]*\"|»[^«]*«|«[^»]*»|“[^”]*”|^\s*>.*$", re.M)
_NAK = re.compile(r"\b[a-z]{2,}(?:nak|nek)\b")
_NEM_NEV = {"annak", "ennek", "kinek", "akinek", "aminek", "minek", "valakinek", "mindenkinek", "masnak", "masiknak", "vannak",
            "legyenek", "levelnek", "cimzettnek", "feladonak", "nincsenek"}
_KULD_SZO = {"kuldd", "elkuldheted", "kuldheted", "kuldjed", "elkuldd"}


def sajat(szoveg: str) -> str:
    """A Kommandant saját szavai: a megválaszolt üzenet, a melléklet és az idézőjelbe tett szöveg nélkül."""
    return _IDEZET.sub(" ", bizalom.sajat_szavak(szoveg)).strip()


def utasitas(szoveg: str) -> str:
    """„kuld” (egyértelmű küldési utasítás) | „ne” | „” (nem derül ki: kérdezni kell). LLM nélkül."""
    s = bizalom.ekezet_nelkul(sajat(szoveg))
    if _NE.search(s):
        return "ne"
    return "kuld" if _KULD.search(s) and len(s) <= UTASITAS_KAR and not _FELTETEL.search(s) else ""


def valasz(szoveg: str) -> str | None:
    """Az egyszavas válasz a feltett kérdésre: „igen” | „nem” | None. A „küldd”, „küldd el” is igen."""
    from feldwebel import jovahagyas
    v = jovahagyas.valasz(szoveg)
    if v:
        return v
    szavak = re.findall(r"[a-z]+", bizalom.ekezet_nelkul(szoveg))
    ismert = {bizalom.ekezet_nelkul(w) for w in jovahagyas.IGEN | jovahagyas.TOLTELEK} | _KULD_SZO
    if szavak and len(szavak) <= jovahagyas.MAX_SZO and _KULD_SZO & set(szavak) and set(szavak) <= ismert:
        return "igen"
    return "nem" if len(szavak) <= jovahagyas.MAX_SZO and utasitas(szoveg) == "ne" else None


def _csatorna_jo() -> bool:
    """E-mailben érkezett szó nem küldési engedély."""
    return bizalom._kor_csatorna() != "email"


# ══ 2. A PISZKOZAT ═════════════════════════════════════════════════════════════════════════════════════════════

def _cimek(uz, fej: str) -> list[str]:
    return [f"{n} <{c}>" if n else c for n, c in getaddresses([str(x) for x in uz.get_all(fej, [])]) if c]


def _csak_cim(lista: list[str]) -> list[str]:
    return sorted({c.lower() for _, c in getaddresses(lista) if c})


def ertelmez(uzenet: dict) -> dict:
    """Egy Gmail-üzenet (format=raw) → címzettek, tárgy, szöveg, mellékletek SHA-256-tal, és az egész lenyomata."""
    raw = uzenet.get("raw") or ""
    import base64
    uz = email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), policy=email.policy.default)
    szovegek, mellek = [], []

    def jar(r):
        if r.get_content_type() == "message/rfc822":
            adat = r.get_payload(0).as_bytes()
            mellek.append({"nev": r.get_filename() or "csatolt levél", "sha256": hashlib.sha256(adat).hexdigest(), "meret": len(adat)})
        elif r.is_multipart():
            for x in r.iter_parts():
                jar(x)
        elif r.get_content_maintype() == "text" and not r.get_filename() and r.get_content_disposition() != "attachment":
            szovegek.append((r.get_content_type(), "\n".join(str(r.get_content()).replace("\r\n", "\n").rstrip().split("\n"))))
        else:
            adat = r.get_payload(decode=True) or b""
            mellek.append({"nev": r.get_filename() or r.get_content_type(), "sha256": hashlib.sha256(adat).hexdigest(),
                           "meret": len(adat), **({"beagyazott": True} if r.get("Content-ID") and
                                                 r.get_content_disposition() != "attachment" else {})})
    jar(uz)
    sima = next((t for k, t in szovegek if k == "text/plain"), "")
    if not sima.strip():
        sima = re.sub(r"<[^>]{1,500}>", " ", next((t for k, t in szovegek if k == "text/html"), ""))
    p = {"to": _cimek(uz, "To"), "cc": _cimek(uz, "Cc"), "bcc": _cimek(uz, "Bcc"), "subject": str(uz.get("Subject") or ""),
         "szoveg": sima.strip(), "mellekletek": mellek, "thread_id": uzenet.get("threadId") or ""}
    p["lenyomat"] = hashlib.sha256(json.dumps(
        [_csak_cim(p["to"]), _csak_cim(p["cc"]), _csak_cim(p["bcc"]), p["subject"], szovegek, p["thread_id"],
         [[m["nev"], m["sha256"]] for m in mellek]], ensure_ascii=False).encode()).hexdigest()
    return p


def olvas(svc, draft_id: str) -> dict:
    d = svc.users().drafts().get(userId="me", id=draft_id, format="raw").execute()
    return {"draft_id": d.get("id") or draft_id, **ertelmez(d.get("message") or {})}


def _statusz(e: Exception) -> int:
    try:
        return int(getattr(getattr(e, "resp", None), "status", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _cz(p: dict) -> list[str]:
    return bizalom.cimzettek(MUVELET, p)


def _piszkozatok(svc, q: str = "") -> list[str]:
    v = svc.users().drafts().list(userId="me", maxResults=KERES_MAX, **({"q": q} if q else {})).execute()
    return [d["id"] for d in v.get("drafts") or [] if d.get("id")]


def keres(svc, szovegek: list[str]) -> list[dict]:
    """A legutóbbi piszkozatok közül azok, amelyeknek a címzettjét a szövegek megnevezik: [{draft_id, to, subject}]."""
    ki = []
    for did in _piszkozatok(svc):
        d = svc.users().drafts().get(userId="me", id=did, format="metadata").execute()
        fej = {h["name"].lower(): h["value"] for h in ((d.get("message") or {}).get("payload") or {}).get("headers") or []}
        cz = bizalom.cimzettek(MUVELET, {"to": fej.get("to")})
        if cz and any(bizalom.nyom_van(c, szovegek) for c in cz):
            ki.append({"draft_id": did, "to": fej.get("to"), "subject": fej.get("subject") or ""})
    return ki


# ══ 3. A KITÖLTÉS HIÁNYAI A PISZKOZATHOZ, ÉS A KÜLDÉS FOGLALÁSA (bridge_kv) ═════════════════════════════════════

def _kulcs(draft_id: str) -> str:
    return f"piszkozat:{draft_id}"


def _atomi(draft_id: str, fv):
    import elokeszites
    return elokeszites.atomikus(pgtar.kv(), _kulcs(draft_id), fv)


def feljegyez(r: dict, adat: bytes) -> None:
    """A kitöltés után: melyik fájl van a piszkozatban, és mi hiányzik belőle (a küldés előtti kérdéshez). Sosem dob."""
    did = str(r.get("draft_id") or "")
    if not did:
        return
    try:
        import nachtschicht
        hianyok = nachtschicht.kitoltes_megjegyzesek({**r, "javasolt_szoveg": None})
        if r.get("figyelem"):
            hianyok.append(str(r["figyelem"])[:400])
        uj = {"csatolmany": r.get("csatolmany"), "sha256": hashlib.sha256(adat).hexdigest(), "hianyok": hianyok}
        _atomi(did, lambda regi: ({**regi, "kitoltes": uj}, None))
    except Exception as e:  # noqa: BLE001 — a piszkozat ettől még kész
        logger.warning("piszkozat-küldés: a kitöltés hiányai nem menthetők (%s)", type(e).__name__)


def _foglal(draft_id: str, lenyomat: str, ujra: bool) -> str:
    """A küldés foglalása EGY lépésben: „” ha a miénk, különben az állapot, ami miatt nem mehet."""
    def fv(d: dict):
        k = d.get("kuldes") or {}
        a = _allapot(k)
        if a in ("fut", "elkuldve") or a == "bizonytalan" and not ujra:
            return d, a
        return {**d, "kuldes": {"allapot": "fut", "ido": time.time(), "lenyomat": lenyomat}}, ""
    return _atomi(draft_id, fv)


def _allapot(k: dict) -> str:
    a = str(k.get("allapot") or "")
    return "bizonytalan" if a == "fut" and time.time() - float(k.get("ido") or 0) > FUT_ELAVUL_S else a


def _lezar(draft_id: str, allapot: str) -> None:
    _atomi(draft_id, lambda d: ({**d, "kuldes": {**(d.get("kuldes") or {}), "allapot": allapot, "ido": time.time()}}, None))


# ══ 4. MIKOR KELL KÉRDEZNI ════════════════════════════════════════════════════════════════════════════════════

def okok(p: dict, szoveg: str, bridge_uzenet: str, jegyzet: dict, masik: int, kert_to: str = "") -> list[str]:
    """Miért nem egyértelmű a küldés — üres lista: mehet kérdés nélkül."""
    ki, s = [], sajat(szoveg)
    cz, norm = _cz(p), bizalom.ekezet_nelkul(s)
    if utasitas(szoveg) != "kuld":
        ki.append("a mostani üzeneted nem mondja ki egyértelműen a küldést")
    nevezett = [c for c in cz if bizalom.nyom_van(c, [s])]
    szavai = [t for c in cz for t in bizalom._cimzett_szavai(c)]
    idegen = [w for w in _NAK.findall(norm) if w not in _NEM_NEV and not any(w.startswith(t) for t in szavai)]
    idegen += [c for c in _csak_cim(bizalom._EMAIL.findall(s) + bizalom._EMAIL.findall(str(kert_to or "")))
               if c not in _csak_cim(p["to"] + p["cc"] + p["bcc"])]
    if idegen:
        ki.append(f"a piszkozat címzettje nem az, akit mondtál ({', '.join(idegen[:3])})")
    if len(cz) > 1 and len(nevezett) < len(cz):
        ki.append(f"{len(cz)} címzettje van")
    elif not nevezett and not idegen and not bizalom.nyom_van(cz[0], [bridge_uzenet]):
        ki.append("nem derül ki, hogy erre a levélre gondolsz")
    if masik:
        ki.append(f"ennek a címzettnek még {masik} piszkozata van")
    kit = jegyzet.get("kitoltes") or {}
    ki += [str(h) for h in kit.get("hianyok") or []]
    fajlok = [m for m in p["mellekletek"] if not m.get("beagyazott")]
    if kit.get("sha256") and kit["sha256"] not in {m["sha256"] for m in fajlok}:
        ki.append(f"a kitöltött fájl ({kit.get('csatolmany')}) nincs a piszkozatban, vagy azóta megváltozott")
    elif not fajlok and (re.search(r"\b(csatol|mellekel)", bizalom.ekezet_nelkul(re.sub(r"^\s*>.*$", "", p["szoveg"], flags=re.M)))
                         or re.search(r"mellekl|csatol|tablazat|kitoltott|\bfajl", norm)):
        ki.append("nincs rajta melléklet")
    if _allapot(jegyzet.get("kuldes") or {}) == "bizonytalan":
        ki.append("egyszer már megpróbáltam elküldeni, és nem derült ki, elment-e")
    return ki


def _meret(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, round(n / 1024))} kB"


def _mellek_szoveg(p: dict) -> str:
    return ", ".join(f"{m['nev']} ({_meret(m['meret'])})" for m in p["mellekletek"] if not m.get("beagyazott")) or "nincs"


def kerdes(p: dict, ok: list[str]) -> str:
    sz = p["szoveg"]
    fej = [f"Címzett: {', '.join(p['to']) or '?'}"] + [f"{n}: {', '.join(p[k])}" for k, n in (("cc", "Másolat"), ("bcc", "Titkos másolat"))
                                                       if p[k]]
    return "\n".join(["Elküldjem ezt a levelet?", *(f"⚠ {o}" for o in ok), *fej, f"Tárgy: {p['subject'] or '(nincs)'}",
                      f"Melléklet: {_mellek_szoveg(p)}",
                      "Szöveg: " + (sz[:SZOVEG_KAR] + (f" … (még {len(sz) - SZOVEG_KAR} karakter)" if len(sz) > SZOVEG_KAR else "")
                                    or "(üres)")])


def _args(p: dict, ujra: bool = False) -> dict:
    """A kapu elé és a javaslat-sorba: a piszkozat VALÓDI adatai, nem a modell argumentumai."""
    return {"draft_id": p["draft_id"], "to": ", ".join(p["to"]), "cc": ", ".join(p["cc"]), "bcc": ", ".join(p["bcc"]),
            "subject": p["subject"], "body": p["szoveg"][:SZOVEG_KAR],
            "mellekletek": [{"nev": m["nev"], "sha256": m["sha256"]} for m in p["mellekletek"]], "lenyomat": p["lenyomat"],
            **({"ujra": True} if ujra else {})}


async def _kerdez(ctx, chat_id, p: dict, ok: list[str], *, ujra: bool = False) -> str:
    """A kérdés kiküldve (kódból, a teljes tartalommal), és függő kapu-javaslat a következő igenhez."""
    szoveg, args = kerdes(p, ok), _args(p, ujra)
    try:
        for f in await asyncio.to_thread(bizalom.fuggo_javaslatok, ctx.get_db, chat_id, mostani_tarolva=True):
            if f["eszkoz"] == MUVELET and (f["args"] or {}).get("draft_id") == p["draft_id"]:
                await asyncio.to_thread(bizalom.elvet, ctx.get_db, f["id"])        # egy piszkozathoz egy élő kérdés
        it = bizalom.Itelet("kerdez", kerdes=szoveg, muvelet=MUVELET, osztaly="kuld", cimzettek=_cz(p), ut="piszkozat",
                            indok="; ".join(ok))
        did = await asyncio.to_thread(bizalom.javaslat, ctx.get_db, MUVELET, args, it,
                                      bizalom.Kor(chat_id=str(chat_id or ""), forras=FORRAS))
    except Exception as e:  # noqa: BLE001
        return _hiba(f"a kérdés nem menthető ({type(e).__name__}) — a levél NEM ment el")
    from html import escape
    from cimzett import fejlec
    await ctx.telegram_push(f"{fejlec('feldwebel')}\n\n{escape(szoveg)}")
    return _json({"status": "jovahagyasra_var", "javaslat": did, "kerdes": szoveg, "ok": ok,
                  "teendo": "MÉG NEM ment el. A kérdést a teljes levéllel már kiküldtem a Kommandantnak: csak annyit írj, hogy "
                            "az „igen”-ére vagy „küldd”-jére megy. Ne hívd újra."})


# ══ 5. A KÜLDÉS ═══════════════════════════════════════════════════════════════════════════════════════════════

def _elteres(p: dict, q: dict) -> list[str]:
    """Miben tér el az elküldött levél (`q`) attól, amit küldeni kellett (`p`)."""
    ki = [n for k, n in (("to", "címzett"), ("cc", "másolat"), ("bcc", "titkos másolat")) if _csak_cim(p[k]) != _csak_cim(q[k])]
    if p["subject"] != q["subject"]:
        ki.append("tárgy")
    if p["thread_id"] and p["thread_id"] != q["thread_id"]:
        ki.append("szál")
    if sorted((m["nev"], m["sha256"]) for m in p["mellekletek"]) != sorted((m["nev"], m["sha256"]) for m in q["mellekletek"]):
        ki.append("melléklet")
    if "".join(p["szoveg"].split()) != "".join(q["szoveg"].split()):
        ki.append("szöveg")
    return ki


def _elkuldott(svc, mid: str) -> dict:
    m = svc.users().messages().get(userId="me", id=mid, format="raw").execute()
    return {"message_id": mid, "ido": int(m.get("internalDate") or 0) / 1000, "elkuldott": "SENT" in (m.get("labelIds") or []),
            **ertelmez(m)}


def elkuldottek_kozt(svc, p: dict, kezdet: float) -> dict | None:
    """A levél az Elküldött mappában: ugyanaz a címzett, tárgy, szöveg, melléklet, a küldés kezdete óta. Csak olvas."""
    v = svc.users().messages().list(userId="me", labelIds=["SENT"], maxResults=10,
                                    q=f"to:{_csak_cim(p['to'])[0]} newer_than:1d").execute()
    for m in v.get("messages") or []:
        q = _elkuldott(svc, m["id"])
        if q["ido"] >= kezdet - 120 and not _elteres(p, q):
            return q
    return None


def _nyugta(p: dict, q: dict, megj: str = "") -> dict:
    ido = datetime.fromtimestamp(q["ido"] or time.time(), ZoneInfo("Europe/Budapest")).strftime("%Y-%m-%d %H:%M")
    elter = _elteres(p, q) + ([] if q["elkuldott"] else ["nincs az Elküldött mappában"])
    adat = {"message_id": q["message_id"], "thread_id": q["thread_id"], "to": ", ".join(q["to"]), "subject": q["subject"],
            "ido": ido, "mellekletek": [{"nev": m["nev"], "sha256": m["sha256"]} for m in q["mellekletek"]]}
    if elter:
        return {**adat, "status": "nem_igazolt", "uzenet": f"A Gmail átvette a levelet ({ido}), de a visszaolvasás eltérést mutat: "
                f"{', '.join(elter)}. Nézd meg az Elküldött mappában."}
    return {**adat, "status": "elkuldve", "uzenet": f"Elküldve: {', '.join(q['to'])}, {ido}, tárgy: „{q['subject']}”, "
            f"melléklet: {_mellek_szoveg(q)}.{megj}"}


async def _kuld(svc, p: dict, *, ujra: bool = False) -> dict:
    """EGY küldés, foglalással, ismétlés nélkül, visszaolvasással. → a nyugta, vagy {"error"}: biztosan nem ment el.
    `Bizonytalan`: nem derült ki."""
    did = p["draft_id"]
    try:
        foglalt = await asyncio.to_thread(_foglal, did, p["lenyomat"], ujra)
    except Exception as e:  # noqa: BLE001 — foglalás nélkül a kettős küldés nem zárható ki
        return {"error": f"a küldés foglalása nem írható ({type(e).__name__}) — a levél NEM ment el"}
    if foglalt:
        return {"error": {"elkuldve": "ezt a piszkozatot már elküldtem, nem küldöm újra",
                          "fut": "ennek a piszkozatnak a küldése már folyamatban van, nem küldöm még egyszer",
                          "bizonytalan": "egy korábbi küldésről nem derült ki, elment-e; nem ismétlem"}[foglalt]}
    kezdet = time.time()
    try:
        r = await asyncio.to_thread(lambda: svc.users().drafts().send(userId="me", body={"id": did}).execute())
    except Exception as e:  # noqa: BLE001
        nev = f"{type(e).__name__}{f' {_statusz(e)}' if _statusz(e) else ''}"
        if _statusz(e) in HATAROZOTT_HIBA:
            await asyncio.to_thread(_lezar, did, "hiba")
            return {"error": f"a Gmail nem fogadta el a levelet ({nev}) — NEM ment el, a piszkozat megvan"}
        logger.warning("piszkozat-küldés: bizonytalan (%s) — az Elküldött mappát nézem", nev)
        q, olvashato = None, False
        for var in ELKULDOTT_VAR_S:
            await asyncio.sleep(var)
            try:
                q = await asyncio.to_thread(elkuldottek_kozt, svc, p, kezdet)
                olvashato = True
            except Exception as e2:  # noqa: BLE001
                logger.warning("piszkozat-küldés: az Elküldött mappa nem olvasható (%s)", type(e2).__name__)
            if q:
                await asyncio.to_thread(_lezar, did, "elkuldve")
                return _nyugta(p, q, " A hálózat közben megszakadt; az Elküldött mappában megtaláltam.")
        await asyncio.to_thread(_lezar, did, "bizonytalan")
        raise Bizonytalan(f"BIZONYTALAN, elment-e a levél ({', '.join(p['to'])}): a küldés közben hiba jött ({nev}). "
                          + ("Az Elküldött mappában nem találtam meg." if olvashato else "Az Elküldött mappát sem értem el.")
                          + " Nem küldtem újra; nézd meg a Gmailben, és ha nem ment el, szólj.") from None
    await asyncio.to_thread(_lezar, did, "elkuldve")
    try:
        return _nyugta(p, await asyncio.to_thread(_elkuldott, svc, r["id"]))
    except Exception as e:  # noqa: BLE001
        return {"status": "nem_igazolt", "message_id": (r or {}).get("id"), "uzenet": "A Gmail átvette a levelet "
                f"({', '.join(p['to'])}), de visszaolvasni nem tudtam ({type(e).__name__}): nézd meg az Elküldött mappában."}


# ══ 6. AZ ESZKÖZ, A JÓVÁHAGYÁS, AZ EGYSZAVAS IGEN ══════════════════════════════════════════════════════════════

def tiltas(kor: dict | None, modell: str) -> str:
    """Miért nem indulhat innen küldés; üres, ha a Kommandant élő, Claude-dal futó köre."""
    import futar_kliens
    k = kor or {}
    if not k or k.get("hatter") or k.get("ugy") or not k.get("chat_id") or not str(k.get("text") or "").strip():
        return "piszkozatot csak a Kommandant élő beszélgetésében, az ő szavára küldök: háttérkör, ügynök, feladat nem küldhet"
    if not futar_kliens.claude_modell(modell):
        return f"piszkozatot csak Claude-modellű kör küldhet (ezt a kört a(z) {modell or '?'} adta)"
    return "" if bekapcsolva() else "a piszkozat-küldés ki van kapcsolva (PISZKOZAT_KULDES=0)"


async def eszkoz(args: dict, ctx, kor: dict | None, *, modell: str = "") -> str:
    """A `send_email` `draft_id`-vel: elküldi, vagy egyszer kérdez. A bizalmi kapun át. Sosem dob."""
    try:
        return await _eszkoz(args, ctx, kor, modell)
    except Bizonytalan as e:
        return _json({"status": "bizonytalan", "uzenet": str(e)})
    except Exception as e:  # noqa: BLE001
        logger.warning("piszkozat-küldés: %s", type(e).__name__)
        return _hiba(f"a piszkozat elküldése nem indult el ({type(e).__name__}: {str(e)[:200]})")


async def _eszkoz(args: dict, ctx, kor: dict | None, modell: str) -> str:
    ok = tiltas(kor, modell)
    if ok:
        return _hiba(ok)
    szoveg, chat_id = str(kor["text"]), kor["chat_id"]
    if utasitas(szoveg) == "ne":
        return _hiba("a Kommandant most azt kérte, hogy NE menjen el — nem küldtem el")
    svc = (getattr(ctx, "capture_state", None) or {}).get("gmail_service")
    if not svc or not getattr(ctx, "get_db", None):
        return _hiba("a Gmail most nem érhető el")
    k = await asyncio.to_thread(bizalom.kor_feldwebel, ctx.get_db, chat_id)
    did = str(args["draft_id"]).strip()
    if did.lower() == KERES:
        jelolt = await asyncio.to_thread(keres, svc, [sajat(szoveg), str(args.get("to") or "")])
        jelolt = jelolt or await asyncio.to_thread(keres, svc, [k.bridge_uzenet])
        if len(jelolt) != 1:
            return _json({"error": "nem egyértelmű, melyik piszkozat menjen" if jelolt else "nincs ilyen címzettű piszkozat",
                          "piszkozatok": jelolt, "teendo": "kérdezd meg a Kommandantot, melyik legyen"})
        did = jelolt[0]["draft_id"]
    try:
        p = await asyncio.to_thread(olvas, svc, did)
    except Exception as e:  # noqa: BLE001
        kesz = _allapot(((await asyncio.to_thread(pgtar.kv().olvas, _kulcs(did), {})) or {}).get("kuldes") or {}) == "elkuldve"
        return _hiba("ezt a piszkozatot már elküldtem" if kesz else
                     f"a piszkozat ({did}) nem olvasható ({type(e).__name__}) — ha nem tudod az azonosítót: draft_id „{KERES}”")
    if not _cz(p):
        return _hiba("a piszkozatnak nincs címzettje")
    jegyzet = await asyncio.to_thread(pgtar.kv().olvas, _kulcs(did), {}) or {}
    masik = await asyncio.to_thread(_piszkozatok, svc, f"to:{_csak_cim(p['to'] or p['cc'] or p['bcc'])[0]}")
    ujra = _allapot(jegyzet.get("kuldes") or {}) == "bizonytalan"
    kell = okok(p, szoveg, k.bridge_uzenet, jegyzet, len([d for d in masik if d != did]), str(args.get("to") or ""))
    if not _csatorna_jo():
        kell.insert(0, "e-mailben jött kérésre nem küldök")
    if kell:
        return await _kerdez(ctx, chat_id, p, kell, ujra=ujra)
    if (kor or {}).get("szerep"):
        k.forras = str(kor["szerep"])

    async def _fut():
        q = await asyncio.to_thread(olvas, svc, did)                       # a kapu bírója közben is változhatott
        if q["lenyomat"] != p["lenyomat"]:
            return await _kerdez(ctx, chat_id, q, ["a piszkozat közben megváltozott"])
        return _json(await _kuld(svc, q))
    return await bizalom.kapu(MUVELET, _args(p), k, _fut, get_db=ctx.get_db,
                              ha_kerdez=lambda it: _kerdez(ctx, chat_id, p, [it.indok] if it.indok else []))


def _sajat_kerdes(get_db) -> bool:
    """A most jóváhagyott javaslat-sort EZ a modul tette-e fel (a Kommandant ezt a levelet látta)."""
    did = (bizalom._ENGEDELY.get() or {}).get("draft_id")
    if not did:
        return False
    conn = get_db()
    try:
        sor = conn.execute("SELECT payload_json FROM action_drafts WHERE id = ?", (int(did),)).fetchone()
    finally:
        conn.close()
    return bool(sor) and bizalom._payload(sor).get("forras_kor") == FORRAS


async def jovahagyott(args: dict, ctx, kor: dict | None) -> str:
    """A Kommandant igenje (szóban vagy a kabin gombjával) után: pontosan a megmutatott levél megy. Ha azóta változott,
    vagy a javaslat nem innen való (nem látta a tartalmát), új kérdés. Bizonytalan küldésnél dob: a kapu sora is az lesz."""
    svc = (getattr(ctx, "capture_state", None) or {}).get("gmail_service")
    if not svc or not bekapcsolva():
        return _hiba("a piszkozat most nem küldhető (nincs Gmail, vagy PISZKOZAT_KULDES=0)")
    did = str(args.get("draft_id") or "")
    try:
        p = await asyncio.to_thread(olvas, svc, did)
    except Exception as e:  # noqa: BLE001
        return _hiba(f"a piszkozat ({did}) már nem olvasható ({type(e).__name__}) — nem küldtem el semmit")
    latta = await asyncio.to_thread(_sajat_kerdes, ctx.get_db)
    if not latta or p["lenyomat"] != args.get("lenyomat"):
        if not latta and not bizalom.engedely(MUVELET):
            return _hiba("piszkozatot csak a Kommandant szavára küldök")
        r = json.loads(await _kerdez(ctx, (kor or {}).get("chat_id"), p,
                                     ["a piszkozat azóta megváltozott" if latta else "a teljes levelet még nem láttad"]))
        return _json({"error": "NEM ment el: a piszkozat megváltozott, újra megkérdeztem", **{x: r[x] for x in ("kerdes",) if x in r}})
    return _json(await _kuld(svc, p, ujra=bool(args.get("ujra"))))


async def igen_kezel(ctx, szoveg: str, chat_id) -> str | None:
    """A Kommandant egyszavas válasza („igen”, „küldd” / „nem”) a legutóbbi körben feltett küldési kérdésre — LLM nélkül.
    → a válasz (kiküldve, az előzménybe írva), vagy None (megy a rendes út; vegyes kérdésnél a kapué)."""
    v = valasz(szoveg)
    if v is None or not bekapcsolva() or not _csatorna_jo():
        return None
    from feldwebel import jovahagyas
    fuggok = await asyncio.to_thread(bizalom.fuggo_javaslatok, ctx.get_db, chat_id)
    sajatok = [f for f in fuggok if f["eszkoz"] == MUVELET and piszkozat_e(f["args"])]
    if not sajatok or jovahagyas.valasz(szoveg) and (len(sajatok) < len(fuggok) or jovahagyas.fuggo(ctx.get_db, chat_id)):
        return None
    from html import escape
    from cimzett import fejlec
    from feldwebel.history import add_message
    add_message(chat_id, "user", szoveg)
    sorok, legujabb = [], {f["args"]["draft_id"]: f["id"] for f in sajatok}
    for f in sajatok:
        if legujabb[f["args"]["draft_id"]] != f["id"]:       # ugyanarra a piszkozatra az utolsó kérdés él
            await asyncio.to_thread(bizalom.elvet, ctx.get_db, f["id"])
            continue
        baj: list[str] = []

        async def _v(_m, a, baj=baj):
            try:
                return await jovahagyott(a, ctx, {"chat_id": chat_id, "text": szoveg})
            except Bizonytalan as e:
                baj.append(str(e))
                raise
        r = await bizalom.dont(ctx.get_db, f["id"], "approve" if v == "igen" else "reject", vegrehajto=_v,
                               forras=f"uzenet:{chat_id}", idezet=szoveg, ki="igen")
        if v == "nem" and r.get("ok"):
            sorok.append(f"Rendben, nem küldöm el. A piszkozat megmarad: {(f['args'] or {}).get('subject')}")
        elif r.get("ok"):
            sorok.append(str(json.loads(r["eredmeny"]).get("uzenet") or "Kész."))
        else:
            sorok.append(baj[0] if baj else str(r.get("error") or "nem sikerült"))
    uzenet = "\n\n".join(sorok)
    await ctx.telegram_push(f"{fejlec('feldwebel')}\n\n{escape(uzenet)}")
    add_message(chat_id, "assistant", uzenet, "feldwebel")
    return uzenet
