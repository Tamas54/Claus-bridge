"""FABER-API (2026-11-30, Opus-prompt 09) — a Faber kérelem-sorának (`faber_sor.py`) HTTP-útjai a Bridge-en.

KI HÍVJA, MIVEL
---------------
* a GÉPI Faber (`~/faber/faber.py`, `FABER_SOR=bridge`): a meglévő munkáskulccsal (`X-Bridge-Key`,
  sha256("munkas:" + bot-token)) — CSAK ezzel, nem a többi munkáskulccsal (az Echolot `DELPHOI_BRIDGE_KEY`-e nem
  nyúlhat a Faber sorához). Szerep: `gep`.
* a FELHŐS Faber (`faber_felho`): a saját kulcsával (`FABER_FELHO_KULCS`, ugyanaz az érték a két szolgáltatásban).
  Szerep: `felho`. Ez a kulcs SEMMI mást nem nyit: a többi `/api/*` út a régi kapun (api_kapu) marad.
Az utak ezért a saját kapujukon mennek (`api_kapu.NYILVANOS_ELOTAG`-ban a `/api/faber/sor/`): kulcs nélkül 401.

UTAK (`/api/faber/sor/…`)
  POST uj                    gep    új kérelem (a kapun át: gépi forrásnál 7 nap + napi plafon), idempotens kulccsal;
                                    a Kommandant elkülönített szava (`kommandant_szava`) és a `csendes` jel is (12-11)
  POST atvesz                gep    a gép régi sorai, azonos számmal (egyszeri átvitel)
  POST felvesz               gep|felho  a következő saját kérelem + a futás nyitása (felhőben a keret foglalása)
  GET  kerelem/{id}, lista   gep|felho
  POST kerelem/{id}/allit    gep|felho  csak a saját gazdájú kérelem írható mezői
  POST kerelem/{id}/kartya   felho  jóváhagyó kártya a pontos PR-fejjel (új kód; a kabinba és a Telegramra)
  POST futas/{id}/zar        gep|felho  a futás zárása (költség, PR, teszt, jelek; felhőben a keret elszámolása)
  POST eletjel               gep|felho
  GET  tudas?q=              felho  a tudásbázis a futáron át (a gépen marad; kikapcsolt gépnél kimondott hiány)
  GET  osszevetes            gep|felho  az árnyékfutás mérlege
  POST skill                 gep    ÖNFEJLESZTŐ (12-02, #3384): a (b) kapun jóváhagyott SKILL az eljárás-tárba
                                    (`faber_fejleszt.skill_beepit`, naplózva) — csak ha a (b) kártya ezzel a kóddal ki
                                    ment (`faber:kapu`, kapu=beepites, letrafok=skill); kártya nélkül 409
  POST skill/vissza          gep    egy lépéses visszavonás (`faber_fejleszt.skill_visszavon`)
  POST bizonyitek            gep|felho  H2-KAPU (egyesítés 12-02): a (b) kártya előtt a gép látta tesztkimenet → igazolt-e
                                    a „kész” (`bizonyiteknaplo.kesz_kapu`, munka = faber:<kérelem>, TELJES ellenőrzés)
  (a munkasor útjai: `/api/faber/sor/munkasor/<művelet>` — munkasor_bekotes.py)

A [Mehet] a FELHŐS kérelemre (`gomb_kezel`): a kabin és a Telegram-gomb ugyanazt hívja; a gépi kérelem gombja
változatlanul a gépi Fabernek megy (a relayen). A beolvasztást a `faber_merge` végzi, a `claus-merge` identitással.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import secrets
from datetime import datetime, timezone

from starlette.requests import Request
from starlette.responses import JSONResponse

import faber_sor

logger = logging.getLogger("faber_api")

ELOTAG = "/api/faber/sor/"
_DEPS: dict = {}


# ══ HITELESÍTÉS ══════════════════════════════════════════════════════════

def _kert(request) -> str:
    k = request.headers.get("x-bridge-key", "").strip()
    if k:
        return k
    a = request.headers.get("authorization", "")
    return a[7:].strip() if a[:7].lower() == "bearer " else ""


def szerep(request) -> str | None:
    """`felho` (a felhős Faber kulcsa), `gep` (a gépi Faber munkáskulcsa) vagy None. Időzítés-biztos összevetés."""
    kert = _kert(request)
    if not kert:
        return None
    felho = os.environ.get("FABER_FELHO_KULCS", "").strip()
    talalt = None
    if len(felho) >= 24 and hmac.compare_digest(kert.encode(), felho.encode()):
        talalt = "felho"
    tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
    if tok:
        import api_kapu
        gep = api_kapu.munkas_kulcs(tok) or ""
        if gep and hmac.compare_digest(kert.encode(), gep.encode()):
            talalt = talalt or "gep"
    return talalt


def _ut(szerepek: tuple[str, ...]):
    def deko(fn):
        async def kezelo(request: Request):
            sz = szerep(request)
            if sz is None:
                return JSONResponse({"hiba": "kulcs kell (gépi vagy felhős Faber)"}, status_code=401)
            if sz not in szerepek:
                return JSONResponse({"hiba": f"ez az út nem a(z) {sz} munkásé"}, status_code=403)
            try:
                return await fn(request, sz)
            except faber_sor.SorHiba as e:
                return JSONResponse({"hiba": str(e)}, status_code=409)
            except Exception as e:  # noqa: BLE001 — olvasható hiba, ne 500-as HTML
                logger.exception("faber_api %s hiba", request.url.path)
                return JSONResponse({"hiba": f"{type(e).__name__}: {str(e)[:300]}"}, status_code=500)
        kezelo.__name__ = fn.__name__
        return kezelo
    return deko


async def _test(request) -> dict:
    try:
        d = await request.json()
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _sor():
    return (_DEPS.get("sor") or faber_sor.sor)()


# ══ A SOR ════════════════════════════════════════════════════════════════

@_ut(("gep",))
async def api_uj(request, sz):
    d = await _test(request)
    r = _sor().uj(forras=str(d.get("forras") or "parancssor"), repo=str(d.get("repo") or ""),
                  kivansag=str(d.get("kivansag") or ""), alairas=str(d.get("alairas") or ""),
                  forras_kulcs=str(d.get("forras_kulcs") or ""), allapot=str(d.get("allapot") or "uj"),
                  kommandant_szava=str(d.get("kommandant_szava") or ""), csendes=bool(d.get("csendes")))
    if r["uj"]:
        logger.info("faber_api: új kérelem #%s (%s, %s)", r["id"], d.get("forras"), d.get("repo"))
    return JSONResponse(r)


@_ut(("gep",))
async def api_atvesz(request, sz):
    sorok = (await _test(request)).get("sorok") or []
    n = _sor().atvesz([s for s in sorok if isinstance(s, dict)])
    logger.warning("faber_api: a gép %d régi kérelmét átvettem", n)
    return JSONResponse({"atveve": n})


@_ut(("gep", "felho"))
async def api_felvesz(request, sz):
    d = await _test(request)
    muhelyek = [str(m) for m in (d.get("muhelyek") or []) if m]
    arnyek = bool(d.get("arnyek")) and sz == "felho"
    if arnyek:
        muhelyek = [m for m in muhelyek if m in faber_sor.arnyek_muhelyek()]
    r = _sor().felvesz(sz, muhelyek, arnyek=arnyek, keret=(sz == "felho"))
    return JSONResponse(r)


@_ut(("gep", "felho"))
async def api_kerelem(request, sz):
    k = _sor().kerelem(int(request.path_params["kid"]))
    return JSONResponse(k or {"hiba": "nincs ilyen kérelem"}, status_code=200 if k else 404)


@_ut(("gep", "felho"))
async def api_lista(request, sz):
    n = max(1, min(200, int(request.query_params.get("n") or 15)))
    allapot = tuple(a for a in (request.query_params.get("allapot") or "").split(",") if a)
    return JSONResponse({"sorok": _sor().lista(n, allapotok=allapot)})


@_ut(("gep", "felho"))
async def api_allit(request, sz):
    d = await _test(request)
    k = _sor().allit(int(request.path_params["kid"]), d.get("mezok") or {}, munkas=sz)
    return JSONResponse(k)


@_ut(("gep", "felho"))
async def api_futas_zar(request, sz):
    d = await _test(request)
    mezok = {m: d.get(m) for m in ("allapot", "koltseg_usd", "session_id", "pr_szam", "pr_fej_sha", "diffstat",
                                    "teszt_ok", "jelek", "megjegyzes", "kerelem")}
    f = _sor().futas_zar(int(request.path_params["fid"]), munkas=sz, **mezok)
    __import__("tanulokor").faber_utan(f, sor=_sor())      # 12-02: a futás utáni tanulókör (háttérben, sosem dob)
    return JSONResponse(f)


@_ut(("gep", "felho"))
async def api_eletjel(request, sz):
    _sor().eletjel(sz, (await _test(request)).get("info") or {})
    return JSONResponse({"ok": True})


@_ut(("gep", "felho"))
async def api_osszevetes(request, sz):
    return JSONResponse({"osszevetes": faber_sor.osszevetes(_sor())})


# ══ A KÁRTYA (felhős kérelem → a Kommandant) ═══════════════════════════

@_ut(("felho",))
async def api_kartya(request, sz):
    """A felhős Faber kész PR-je → jóváhagyó kártya. A kártya a PONTOS fejhez kötött: új, egyszer használható kód, a
    `pr_fej_sha` a kártyára kerül, és a merge csak ezzel a fejjel olvaszt."""
    kid = int(request.path_params["kid"])
    d = await _test(request)
    sha, pr = str(d.get("pr_fej_sha") or ""), d.get("pr_szam")
    if len(sha) < 7 or not pr:
        return JSONResponse({"hiba": "a kártyához PR-szám és fej-commit kell"}, status_code=400)
    k = _sor().kerelem(kid)
    if not k or k["gazda"] != "felho" or k["allapot"] not in ("dolgozik", "jovahagyasra_var"):
        return JSONResponse({"hiba": "erre a kérelemre nem jár kártya"}, status_code=409)
    kod = secrets.token_hex(6)
    k = _sor().allit(kid, {"allapot": "jovahagyasra_var", "pr_szam": int(pr), "pr_fej_sha": sha,
                           "jelentes": str(d.get("jelentes") or k.get("jelentes") or ""),
                           "diffstat": str(d.get("diffstat") or k.get("diffstat") or ""), "nonce": kod}, munkas=sz)
    await kartya_kuld(k, kod, figyelmeztetes=[str(x) for x in (d.get("figyelmeztetes") or [])],
                      ci=str(d.get("ci") or ""))
    return JSONResponse({"ok": True, "id": kid})


def _uzenet(subject: str, adat: dict) -> int | None:
    """A kabin szerződése (ui_kabin 4.): sender='faber', recipient='kommandant', subject faber:kapu / faber:esemeny."""
    get_db = _DEPS.get("get_db")
    if not get_db:
        return None
    conn = get_db()
    try:
        cur = conn.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message, priority) "
                           "VALUES (?, 'faber', 'kommandant', ?, ?, 'normal')",
                           (datetime.now(timezone.utc).isoformat(), subject, json.dumps(adat, ensure_ascii=False)))
        conn.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (cur.lastrowid, cur.lastrowid))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


async def kartya_kuld(k: dict, kod: str, *, figyelmeztetes: list[str], ci: str) -> None:
    sha7 = str(k.get("pr_fej_sha") or "")[:7]
    jel = str(k.get("jelentes") or "")
    if figyelmeztetes:
        jel += "\n\n⚠ A GÉP SZERINT:\n" + "\n".join(f"- {x}" for x in figyelmeztetes)
    jel += f"\n\nPR #{k['pr_szam']} · változat {sha7}" + (f" · {ci}" if ci else "")
    _uzenet("faber:kapu", {"id": k["id"], "repo": k["repo"], "kivansag": k["kivansag"], "jelentes": jel,
                           "diffstat": k.get("diffstat") or "", "kod": kod, "pr": k["pr_szam"], "sha": sha7,
                           "hol": "felho"})
    tg = _DEPS.get("telegram_gombos") or _telegram_gombos
    if tg:
        try:
            await tg(f"🔧 Faber #{k['id']} (felhő): megcsináltam, a gép kipróbálta. Élesítsem?\n\n{jel[:2500]}\n\n"
                     f"Változás:\n{(k.get('diffstat') or '')[-600:]}",
                     [{"text": "✅ Mehet", "callback_data": f"mehet:{k['id']}:{kod}"},
                      {"text": "✖ Mégse", "callback_data": f"megse:{k['id']}:{kod}"}])
        except Exception as e:  # noqa: BLE001 — a Telegram kiesése a kabin-kártyát nem viszi el
            logger.warning("faber_api: a Telegram-kártya kimaradt (#%s): %s", k["id"], e)


async def _telegram_gombos(szoveg: str, gombok: list[dict]) -> None:
    """A kártya a Telegramra, gombokkal (a Bridge az egyetlen Telegram-gazda; a gomb visszafelé a `gomb_kezel`-be fut)."""
    tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
    chat = (_DEPS.get("chat_id") or (lambda: ""))() or ""
    if not (tok and chat):
        return
    import httpx
    async with httpx.AsyncClient(timeout=15) as c:
        await c.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                     json={"chat_id": chat, "text": szoveg[:4000], "disable_web_page_preview": True,
                           "reply_markup": {"inline_keyboard": [gombok]}})


# ══ A TUDÁSBÁZIS A FUTÁRON ÁT ════════════════════════════════════════════

@_ut(("felho",))
async def api_tudas(request, sz):
    """09/3: „a felhős Faber a futáron át kérdezi, amíg a gép be van kapcsolva”. Kikapcsolt gépnél `elerheto: false`,
    és a felhős Faber ezt a jelentésben kimondja. Tükrözés a felhőbe nincs."""
    q = (request.query_params.get("q") or "").strip()[:900]
    if not q:
        return JSONResponse({"hiba": "hiányzik a kérdés"}, status_code=400)
    hiv = _DEPS.get("futar_hiv")
    if not hiv:
        return JSONResponse({"elerheto": False, "ok": "a futár nincs bekötve"})
    nyers = await hiv("tudasbazis", {"kerdes": q, "szurok": ["kod", "commit", "atirat"]})
    try:
        d = json.loads(nyers)
    except (TypeError, ValueError):
        d = {"error": str(nyers)[:300]}
    if d.get("error"):
        return JSONResponse({"elerheto": False, "ok": str(d["error"])[:300]})
    return JSONResponse({"elerheto": True, "szoveg": str(d.get("valasz") or "")[:12000]})


# ══ A [MEHET] A FELHŐS KÉRELEMRE ═════════════════════════════════════════

def felho_kerelem(kid: int) -> bool:
    try:
        k = _sor().kerelem(int(kid))
    except Exception as e:  # noqa: BLE001 — a sor kiesésénél a régi út (relay) megy
        logger.warning("faber_api: a sor most nem olvasható (#%s): %s", kid, e)
        return False
    return bool(k and k.get("gazda") == "felho")


def _merge_gh(repo_teljes: str):
    import faber_github
    tok = faber_github.env_token("FABER_MERGE", [repo_teljes.split("/")[1]],
                                 {"contents": "write", "pull_requests": "write", "checks": "read"}, env=os.environ)
    return faber_github.Github(tok.token) if tok else None


def gomb_kezel(adat: str, *, gh=None) -> str | None:
    """`mehet|megse:<szám>:<kód>` — a felhős kérelemre a merge-komponens dönt, és a válasz egy mondat; a gépi
    kérelemre None (a hívó a régi úton, a relayen küldi a gépi Fabernek). Szinkron (GitHub-hívás): async helyről
    `asyncio.to_thread`."""
    try:
        muv, kid_s, kod = str(adat).split(":")
        kid = int(kid_s)
    except ValueError:
        return None
    if not felho_kerelem(kid):
        return None
    import faber_merge
    from faber_felho import muhelyek
    k = _sor().kerelem(kid)
    profil = muhelyek.profil(k["repo"])
    if not profil:
        return f"Faber #{kid}: a(z) {k['repo']} műhelyet a felhős Faber nem ismeri — nem olvasztom be."
    gh = gh or _merge_gh(profil["repo"])
    if gh is None:
        return f"Faber #{kid}: a merge-identitás (FABER_MERGE_APP_*) nincs beállítva a Bridge-en — nem olvasztom be."
    e = faber_merge.dont(_sor(), gh, kid, "mehet" if muv == "mehet" else "megse", kod, profil=profil,
                         repo_teljes=profil["repo"])
    allapot = {"beolvasztva": "elesitve", "elvetve": "elvetve"}.get(e.allapot, "jovahagyasra_var")
    _uzenet("faber:esemeny", {"id": kid, "allapot": allapot, "szoveg": e.szoveg[:500]})
    return e.szoveg


async def gomb_kezel_async(adat: str) -> str | None:
    return await asyncio.to_thread(gomb_kezel, adat)


# ══ ÖNFEJLESZTŐ: A SKILL BEÉPÍTÉSE (a (b) kapu után) ══════════════════════

@_ut(("gep",))
async def api_skill(request, sz):
    """A gépi Faber a (b) kapun jóváhagyott skillt adja át. A gomb egyszer használatos kódját a gépi Faber ellenőrizte;
    itt az a határ, hogy kiküldött (b) kártya NÉLKÜL nincs beépítés (a kártya kódja a kabin-üzenetben áll)."""
    import faber_fejleszt
    d = await _test(request)
    try:
        kid = int(d.get("kerelem"))
    except (TypeError, ValueError):
        return JSONResponse({"hiba": "hiányzik a kérelem száma"}, status_code=400)
    kod, nev = str(d.get("kod") or ""), str(d.get("nev") or "")
    if not faber_fejleszt.kartya_ellenoriz(_DEPS.get("get_db"), kid, kod):
        return JSONResponse({"hiba": f"a #{kid} kérelemhez nincs ezzel a kóddal kiküldött skill-beépítési kártya — "
                                     "kártya nélkül nincs beépítés"}, status_code=409)
    try:
        r = await asyncio.to_thread(faber_fejleszt.skill_beepit, kid, nev, str(d.get("leiras") or ""),
                                    str(d.get("torzs") or ""), kod=kod, merce=str(d.get("merce") or ""))
    except (ValueError, KeyError) as e:          # eljaras.EljarasElutasit: a tár szabálya (név, hossz, tisztítás, zár)
        return JSONResponse({"hiba": str(e)[:300]}, status_code=422)
    _uzenet("faber:esemeny", {"id": kid, "allapot": "elesitve",
                              "szoveg": f"a(z) „{nev}” skill beépítve a skill-tárba (napló #{r['naplo']})"})
    return JSONResponse(r)


@_ut(("gep",))
async def api_skill_vissza(request, sz):
    import faber_fejleszt
    d = await _test(request)
    try:
        kid = int(d.get("kerelem"))
    except (TypeError, ValueError):
        return JSONResponse({"hiba": "hiányzik a kérelem száma"}, status_code=400)
    try:
        r = await asyncio.to_thread(faber_fejleszt.skill_visszavon, kid)
    except (ValueError, KeyError) as e:
        return JSONResponse({"hiba": str(e)[:300]}, status_code=422)
    return JSONResponse(r, status_code=200 if r.get("ok") else 404)


# ══ H2-KAPU: A „KÉSZ” BIZONYÍTÉKA (egyesítés, 12-02) ═════════════════════

@_ut(("gep", "felho"))
async def api_bizonyitek(request, sz):
    """A Faber a (b) kártya ELŐTT beadja, amit a gép látott (a tesztparancs kilépési kódja és kimenete, vagy a teszt
    összesítője), és megkapja, igazolt-e a „kész” — a Bridge bizonyítéknaplóján (`bizonyiteknaplo.kesz_kapu`, a munka
    kulcsa `faber:<kérelem>`, a TELJES ellenőrzés kell: a részellenőrzés nem „minden zöld”). A modell szövege nem
    bizonyíték. → {ok, indok, munka}."""
    import bizonyiteknaplo
    d = await _test(request)
    try:
        kid = int(d.get("kerelem"))
    except (TypeError, ValueError):
        return JSONResponse({"hiba": "hiányzik a kérelem száma"}, status_code=400)
    elemek = d.get("bizonyitek")
    elemek = elemek if isinstance(elemek, list) else ([elemek] if isinstance(elemek, dict) else [])
    munka = f"faber:{kid}"
    ok, indok = await asyncio.to_thread(bizonyiteknaplo.kesz_kapu, {"munka": munka, "elvart_hatokor": "teljes",
                                                                    "ellenorzo_parancsok": d.get("ellenorzo_parancsok")
                                                                    or None}, elemek)
    return JSONResponse({"ok": bool(ok), "indok": indok, "munka": munka})


# ══ BEKÖTÉS ══════════════════════════════════════════════════════════════

UTAK = [
    (ELOTAG + "uj", ["POST"], api_uj),
    (ELOTAG + "atvesz", ["POST"], api_atvesz),
    (ELOTAG + "felvesz", ["POST"], api_felvesz),
    (ELOTAG + "lista", ["GET"], api_lista),
    (ELOTAG + "kerelem/{kid:int}", ["GET"], api_kerelem),
    (ELOTAG + "kerelem/{kid:int}/allit", ["POST"], api_allit),
    (ELOTAG + "kerelem/{kid:int}/kartya", ["POST"], api_kartya),
    (ELOTAG + "futas/{fid:int}/zar", ["POST"], api_futas_zar),
    (ELOTAG + "eletjel", ["POST"], api_eletjel),
    (ELOTAG + "tudas", ["GET"], api_tudas),
    (ELOTAG + "osszevetes", ["GET"], api_osszevetes),
    (ELOTAG + "skill", ["POST"], api_skill),
    (ELOTAG + "skill/vissza", ["POST"], api_skill_vissza),
    (ELOTAG + "bizonyitek", ["POST"], api_bizonyitek),
]


def regisztral(app, deps: dict) -> None:
    """`deps`: bot_token(), chat_id(), get_db, futar_hiv(muvelet, args) [async] → JSON-szöveg; tesztben még
    telegram_gombos(szoveg, gombok) [async] és sor() (memória-sor)."""
    _DEPS.clear()
    _DEPS.update(deps)
    for ut, modok, fn in UTAK:
        app.custom_route(ut, methods=modok)(fn)
    logger.info("faber_api bekötve: %d út (%s)", len(UTAK), "Postgres" if faber_sor.pg() else "MEMÓRIA — nincs DSN")
