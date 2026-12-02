"""SIGNAL A GÉPRŐL (2026-12-02) — a Kommandant SAJÁT Signalja a SIABOT-hoz, a laptopon át („signal-gep” csatorna).

MIÉRT
-----
A Kommandant, 12-02: „nekem van signalom. de hogyan tudom a saját signalomat erre kötni?” A választott út („mehet”):
a signal-cli ÖSSZEKAPCSOLT ESZKÖZKÉNT a laptopon fut (`~/faber/signal_gep.py`, a futár mellett), NEM a Railway-en.
A Signal-fiók kulcsai és a többi beszélgetés (család, barátok, csoportok) SOHA nem hagyják el a gépet: a gép a
legelső lépésben eldob mindent, ami nem a „Megjegyzés magamnak” (Note to Self) beszélgetés, és csak azt engedi fel
ide. A SIABOT válasza ugyanabba a beszélgetésbe megy vissza; a címzettet a gép kódja rögzíti (csak magának küld).
Ha a laptop ki van kapcsolva, a csatorna hallgat — ez vállalt.

HOGYAN
------
* BEJÖVŐ: `POST /api/signal-gep/be` — {id: a Signal-üzenet időbélyege, szoveg, felado: a Kommandant száma}. A gép
  munkáskulcsával (sha256("munkas:" + bot-token), mint a futár és a Faber) — CSAK azzal: a kabin sütije, a DELPHOI-kulcs
  és a `BRIDGE_MUNKAS_KULCSOK` itt nem nyit (az `api_kapu` ezeket átengedné). A kérés a `csatornak.Kozpont`-hoz megy
  (`bejovo_webhook`): engedélylista (`CSATORNA_SIGNALGEP_ENGEDETT`, csak a gazda), ismétlés-szűrő (az időbélyeg az
  üzenetazonosító, a csatorna-napló Postgresben foglal), a kör a Kommandant köre, közös előzménnyel
  (`CSATORNA_ELOZMENY`, alap: közös, mint a kabin és a Telegram). Az üzenet SZEMÉLYES: csak Claude kaphatja
  (`csatornak.MINDIG_SZEMELYES` és a `metadata["szemelyes"]`).
* KIMENŐ: a kör válasza a csatorna `send`-jén át egy KIMENŐ SORBA kerül (Postgres: `signal_gep_kimeno`, a `pgtar.sema`
  hozza létre; teszt alatt és DSN nélkül memória). A gép `GET /api/signal-gep/ki?varj=25` hosszú lekérdezéssel veszi
  fel, a signal-cli-vel a „Megjegyzés magamnak”-ba küldi, és `POST /api/signal-gep/nyugta`-val nyugtáz. A felvett,
  de nem nyugtázott sor `KIADVA_LEJAR_MP` után újra kiadható (legfeljebb `MAX_PROBA`-szor), a `ELAVUL_ORA`-nál régebbi
  nem megy ki (a régi válasz nem jön meg napokkal később). A kézbesített sor szövege törlődik (csak a számok maradnak).
* A KAPU: a válasz élesített bizalmi kapu nélkül CSAK a gazda-válasz kivételén megy (`gazda_jelzes.valasz_szabad`:
  csak ezen a csatornán, csak a gazdának, csak a kör válaszaként, csak `CSATORNA_SIGNALGEP_KULDES=1`-gyel). Minden más
  küldés (értesítés, jelentés, a modell saját küldése) a kapura vár.
* AZ OPENUI szöveges tartaléka a `Kozpont._kuld`-ban fut (minden csatornán): nyers Lang ide sem jut.

MIT AD
------
* `SignalGepCsatorna` — a Kozpont csatornája (nincs saját kapcsolata: a bejövő a Bridge útján jön, a kimenő a sorba).
* `ut_be`, `ut_ki`, `ut_nyugta` — a három út (a `csatorna_bekotes.UTAK` köti be).
* `tar()` / `beallit_tar()` — a kimenő sor (`PgKimeno` | `MemKimeno`); `gep_figyel()` — az életjel (utolsó lekérdezés).
* `kabin_sor()` — a kabin Csatornák-kártyájának kiegészítője (a gép figyel-e, a kivétel állása, a sor számai).
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import threading
import time

import pgtar

logger = logging.getLogger("csatorna_signal_gep")

NEV = "signal-gep"
UT_BE = "/api/signal-gep/be"
UT_KI = "/api/signal-gep/ki"
UT_NYUGTA = "/api/signal-gep/nyugta"
#: A felvett, de nem nyugtázott válasz ennyi másodperc után újra kiadható (a gép közben leállhatott).
KIADVA_LEJAR_MP = 120.0
MAX_PROBA = 5
#: A hosszú lekérdezés felső korlátja (mp) és a Postgres újranézése várakozás közben (másik példány írhatott).
VARJ_MAX = 25
PG_LEPES_MP = 5.0
#: Ennyi másodpercen belüli lekérdezés = a gép figyel.
ELETJEL_MP = 90.0
SZOVEG_PLAFON = 8000
KIADAS_DB = 20
MEGORZES_NAP = 7
_ID_RE = re.compile(r"^[0-9]{1,20}$")


def elavul_ora() -> float:
    try:
        v = float(os.environ.get("SIGNALGEP_ELAVUL_ORA") or 24)
        return v if v > 0 else 24.0
    except ValueError:
        return 24.0


SEMA = """
CREATE TABLE IF NOT EXISTS signal_gep_kimeno (
    id          bigserial PRIMARY KEY,
    cimzett     text NOT NULL,
    szoveg      text NOT NULL,
    valasz_erre text NOT NULL DEFAULT '',
    allapot     text NOT NULL DEFAULT 'var',
    probak      integer NOT NULL DEFAULT 0,
    kiadva      timestamptz,
    signal_ts   bigint,
    hiba        text NOT NULL DEFAULT '',
    letrejott   timestamptz NOT NULL DEFAULT now(),
    frissitve   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS signal_gep_kimeno_allapot ON signal_gep_kimeno (allapot, id);
"""

# ── a kimenő sor változás-jelzője: a hosszú lekérdezés erre ébred (ugyanabban a folyamatban, adatbázis nélkül) ──
_VERZIO = {"n": 0}
_VZAR = threading.Lock()
ELETJEL: dict[str, float | None] = {"utolso": None}


def _jelez() -> None:
    with _VZAR:
        _VERZIO["n"] += 1


def verzio() -> int:
    return _VERZIO["n"]


def gep_figyel(most: float | None = None) -> bool:
    u = ELETJEL.get("utolso")
    return u is not None and ((time.time() if most is None else most) - u) <= ELETJEL_MP


# ══ A KIMENŐ SOR ══════════════════════════════════════════════════════════════════════════════════════════════════

class MemKimeno:
    """Memória-sor (teszt, DSN nélkül): újraindulásig él — a hívó kimondja (`tartos` hamis)."""
    tartos = False

    def __init__(self):
        self._zar = threading.Lock()
        self._sorok: dict[int, dict] = {}
        self._kov = 0

    def betesz(self, cimzett: str, szoveg: str, valasz_erre: str = "") -> int:
        with self._zar:
            self._kov += 1
            most = time.time()
            self._sorok[self._kov] = {"id": self._kov, "cimzett": cimzett, "szoveg": szoveg,
                                      "valasz_erre": valasz_erre or "", "allapot": "var", "probak": 0, "kiadva": None,
                                      "signal_ts": None, "hiba": "", "letrejott": most, "frissitve": most}
            kid = self._kov
        _jelez()
        return kid

    def kiad(self, most: float | None = None, db: int = KIADAS_DB) -> list[dict]:
        most = time.time() if most is None else most
        ki = []
        with self._zar:
            for s in sorted(self._sorok.values(), key=lambda x: x["id"]):
                if s["allapot"] not in ("var", "kiadva"):
                    continue
                if most - s["letrejott"] > elavul_ora() * 3600:
                    s.update(allapot="lejart", szoveg="", frissitve=most)
                    continue
                lejart_kiadas = s["allapot"] == "kiadva" and most - (s["kiadva"] or 0) >= KIADVA_LEJAR_MP
                if s["allapot"] == "kiadva" and not lejart_kiadas:
                    continue
                if lejart_kiadas and s["probak"] >= MAX_PROBA:
                    s.update(allapot="bukott", szoveg="", frissitve=most)
                    continue
                if len(ki) >= db:
                    continue
                s.update(allapot="kiadva", kiadva=most, probak=s["probak"] + 1, frissitve=most)
                ki.append({"id": s["id"], "szoveg": s["szoveg"], "valasz_erre": s["valasz_erre"]})
        return ki

    def nyugta(self, kid: int, ok: bool, hiba: str = "", signal_ts: int | None = None) -> bool:
        with self._zar:
            s = self._sorok.get(int(kid))
            if s is None or s["allapot"] != "kiadva":
                return False
            if ok:
                s.update(allapot="kezbesitve", szoveg="", signal_ts=signal_ts, hiba="", frissitve=time.time())
            else:
                s.update(hiba=str(hiba or "")[:500], frissitve=time.time())     # a kiadás lejárta után újra jön
            return True

    def sor(self, kid: int) -> dict | None:
        with self._zar:
            s = self._sorok.get(int(kid))
            return dict(s) if s else None

    def allapot(self) -> dict:
        with self._zar:
            d: dict[str, int] = {}
            for s in self._sorok.values():
                d[s["allapot"]] = d.get(s["allapot"], 0) + 1
        return {"kimeno": d, "tartos": False}


class PgKimeno:
    tartos = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn
        self._utolso_tisztitas = 0.0

    def _k(self):
        return pgtar.kapcsolat(self.dsn)

    def betesz(self, cimzett: str, szoveg: str, valasz_erre: str = "") -> int:
        with self._k() as k:
            pgtar.sema(k, "signal_gep_kimeno", SEMA)
            r = k.execute("INSERT INTO signal_gep_kimeno (cimzett, szoveg, valasz_erre) VALUES (%s, %s, %s) "
                          "RETURNING id", [cimzett, szoveg, valasz_erre or ""]).fetchone()
        _jelez()
        return int(r["id"])

    def kiad(self, most: float | None = None, db: int = KIADAS_DB) -> list[dict]:
        with self._k() as k:
            pgtar.sema(k, "signal_gep_kimeno", SEMA)
            k.execute("UPDATE signal_gep_kimeno SET allapot = 'lejart', szoveg = '', frissitve = now() "
                      "WHERE allapot IN ('var', 'kiadva') AND letrejott < now() - make_interval(secs => %s)",
                      [elavul_ora() * 3600])
            k.execute("UPDATE signal_gep_kimeno SET allapot = 'bukott', szoveg = '', frissitve = now() "
                      "WHERE allapot = 'kiadva' AND probak >= %s AND kiadva < now() - make_interval(secs => %s)",
                      [MAX_PROBA, KIADVA_LEJAR_MP])
            rs = k.execute(
                "WITH k AS (SELECT id FROM signal_gep_kimeno WHERE allapot = 'var' OR (allapot = 'kiadva' AND "
                "kiadva < now() - make_interval(secs => %s)) ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED) "
                "UPDATE signal_gep_kimeno s SET allapot = 'kiadva', kiadva = now(), probak = s.probak + 1, "
                "frissitve = now() FROM k WHERE s.id = k.id RETURNING s.id, s.szoveg, s.valasz_erre",
                [KIADVA_LEJAR_MP, db]).fetchall()
            self._tisztit(k)
        return sorted(({"id": int(r["id"]), "szoveg": r["szoveg"], "valasz_erre": r["valasz_erre"]} for r in rs),
                      key=lambda x: x["id"])

    def _tisztit(self, k) -> None:
        if time.time() - self._utolso_tisztitas < 3600:
            return
        self._utolso_tisztitas = time.time()
        k.execute("DELETE FROM signal_gep_kimeno WHERE allapot IN ('kezbesitve', 'lejart', 'bukott') "
                  "AND frissitve < now() - make_interval(days => %s)", [MEGORZES_NAP])

    def nyugta(self, kid: int, ok: bool, hiba: str = "", signal_ts: int | None = None) -> bool:
        with self._k() as k:
            pgtar.sema(k, "signal_gep_kimeno", SEMA)
            if ok:
                r = k.execute("UPDATE signal_gep_kimeno SET allapot = 'kezbesitve', szoveg = '', signal_ts = %s, "
                              "hiba = '', frissitve = now() WHERE id = %s AND allapot = 'kiadva' RETURNING id",
                              [signal_ts, int(kid)]).fetchone()
            else:
                r = k.execute("UPDATE signal_gep_kimeno SET hiba = %s, frissitve = now() WHERE id = %s "
                              "AND allapot = 'kiadva' RETURNING id", [str(hiba or "")[:500], int(kid)]).fetchone()
        return r is not None

    def sor(self, kid: int) -> dict | None:
        with self._k() as k:
            pgtar.sema(k, "signal_gep_kimeno", SEMA)
            r = k.execute("SELECT * FROM signal_gep_kimeno WHERE id = %s", [int(kid)]).fetchone()
        return dict(r) if r else None

    def allapot(self) -> dict:
        with self._k() as k:
            pgtar.sema(k, "signal_gep_kimeno", SEMA)
            rs = k.execute("SELECT allapot, count(*) AS n FROM signal_gep_kimeno GROUP BY allapot").fetchall()
        return {"kimeno": {r["allapot"]: int(r["n"]) for r in rs}, "tartos": True}


_TAR: "MemKimeno | PgKimeno | None" = None
_TZAR = threading.Lock()


def tar():
    """A folyamat kimenő sora: Postgres, ha van; különben EGY memória-sor (újraindulásig él)."""
    global _TAR
    with _TZAR:
        if _TAR is None:
            _TAR = PgKimeno() if pgtar.van() else MemKimeno()
        return _TAR


def beallit_tar(t) -> None:
    """Teszthez: a kimenő sor cseréje (None: a következő `tar()` újra választ)."""
    global _TAR
    with _TZAR:
        _TAR = t


# ══ A CSATORNA (a Kozpont-nak) ═════════════════════════════════════════════════════════════════════════════════════

def _csatorna_osztaly():
    import atvett  # noqa: F401 — az `openjarvis` csomag importálhatósága
    from openjarvis.channels._stubs import BaseChannel, ChannelStatus

    class SignalGepCsatorna(BaseChannel):
        """Saját kapcsolat nélkül: a bejövő a Bridge útján jön (`ut_be`), a kimenő a sorba megy (a gép viszi el)."""
        channel_id = NEV

        def __init__(self, sor=None, **_kw):
            self._sor = sor
            self._status = ChannelStatus.DISCONNECTED

        @property
        def sor(self):
            return self._sor if self._sor is not None else tar()

        def connect(self) -> None:
            self._status = ChannelStatus.CONNECTED

        def disconnect(self) -> None:
            self._status = ChannelStatus.DISCONNECTED

        def status(self):
            return self._status

        def list_channels(self) -> list[str]:
            return []

        def on_message(self, handler) -> None:
            """A bejövő a Bridge útján jön (`ut_be` → `Kozpont.bejovo_webhook`), nem a csatorna szálán."""

        def send(self, channel: str, content: str, *, conversation_id: str = "", metadata=None) -> bool:
            """A sorba tesz — CSAK a gazdának (az engedélylista tagja). A gép amúgy is csak magának küld."""
            import csatornak
            if not csatornak.engedett_e(channel, NEV):
                logger.warning("csatorna_signal_gep: a címzett nem a gazda — nem került a sorba")
                return False
            szoveg = str(content or "").strip()
            if not szoveg:
                return True
            self.sor.betesz(str(channel), szoveg, str(conversation_id or ""))
            return True

    return SignalGepCsatorna


SignalGepCsatorna = _csatorna_osztaly()


# ══ HITELESÍTÉS: a gép munkáskulcsa, és CSAK az ═════════════════════════════════════════════════════════════════

def gep_kulcs_e(request) -> bool:
    """A gép munkáskulcsa (sha256("munkas:" + bot-token)) jött-e. Időzítés-biztos összevetés. A süti, a DELPHOI-kulcs
    és a `BRIDGE_MUNKAS_KULCSOK` NEM elég: a Kommandant személyes Signal-körét csak a saját gépe nyithatja."""
    try:
        import api_kapu
        vart = api_kapu.munkas_kulcs(api_kapu._bot_token()) or ""
        kert = api_kapu._kert_kulcs(request)
    except Exception as e:  # noqa: BLE001 — a hitelesítés hibája: zárva
        logger.warning("csatorna_signal_gep: a kulcs nem ellenőrizhető (%s) — zárva", type(e).__name__)
        return False
    return bool(vart and kert) and hmac.compare_digest(kert.encode(), vart.encode())


def _json(d: dict, kod: int = 200):
    from starlette.responses import JSONResponse
    return JSONResponse(d, status_code=kod)


def _nem_hiteles():
    return _json({"hiba": "a gép munkáskulcsa kell (sha256('munkas:' + bot-token))"}, 401)


async def _torzs(request) -> dict:
    try:
        d = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return d if isinstance(d, dict) else {}


def _kozpont():
    import csatorna_bekotes
    return csatorna_bekotes.kozpont()


def _el() -> bool:
    kp = _kozpont()
    return kp is not None and NEV in kp.csatornak


# ══ AZ UTAK ═══════════════════════════════════════════════════════════════════════════════════════════════════════

async def ut_be(request):
    """A gép felengedett üzenete (csak a „Megjegyzés magamnak”-ból). A kör a központ hurkán, háttérben fut."""
    if not gep_kulcs_e(request):
        return _nem_hiteles()
    d = await _torzs(request)
    uid, szoveg, felado = str(d.get("id") or ""), d.get("szoveg"), str(d.get("felado") or "").strip()
    if not _ID_RE.match(uid) or not isinstance(szoveg, str) or not szoveg.strip() or not felado:
        return _json({"hiba": "hibás törzs (id: az időbélyeg számjegyekkel, szoveg, felado)"}, 400)
    if len(szoveg) > SZOVEG_PLAFON:
        szoveg = szoveg[:SZOVEG_PLAFON]
    if not _el():
        # a gép ilyenkor később újrapróbál (rövid ideig): nem némán nyeljük el
        return _json({"ok": False, "hiba": "a signal-gep csatorna nem él (CSATORNAK=signal-gep kell)"}, 503)
    import csatorna_bekotes
    atadva = csatorna_bekotes._atad(_kozpont().bejovo_webhook(NEV, felado, szoveg, uzenet_id=uid,
                                                               metadata={"szemelyes": True}))
    return _json({"ok": bool(atadva), "atadva": bool(atadva)}, 200 if atadva else 503)


async def ut_ki(request):
    """A gép hosszú lekérdezése: a kimenő sor esedékes sorai ({id, szoveg, valasz_erre}); a címzettet a gép rögzíti
    (csak magának), ezért itt nem megy ki. `varj`: legfeljebb ennyi mp-et vár egy új sorra.

    `masnak=1` (12-02, `signal_kuld.py`): az új gép ezzel kéri a MÁSNAK szóló sort is (`masnak`: a címzett
    feloldása és a Kommandant jóváhagyásával ALÁÍRT küldés). A régi gép nem kéri, így nem is kapja."""
    if not gep_kulcs_e(request):
        return _nem_hiteles()
    try:
        varj = max(0, min(int(request.query_params.get("varj") or 0), VARJ_MAX))
    except ValueError:
        varj = 0
    masnak_is = str(request.query_params.get("masnak") or "") == "1"
    ELETJEL["utolso"] = time.time()
    t = tar()
    hatar = time.monotonic() + varj
    while True:
        v0 = verzio()
        try:
            sorok = await asyncio.to_thread(t.kiad)
        except Exception as e:  # noqa: BLE001 — a sor hibája: kimondva, a gép később újra kérdez
            logger.warning("csatorna_signal_gep: a kimenő sor nem olvasható (%s)", type(e).__name__)
            return _json({"uzenetek": [], "hiba": f"a sor nem olvasható: {type(e).__name__}"}, 503)
        masnak = await _masnak_kiad() if masnak_is else []
        if sorok or masnak or time.monotonic() >= hatar:
            ELETJEL["utolso"] = time.time()
            return _json({"uzenetek": sorok, "masnak": masnak} if masnak_is else {"uzenetek": sorok})
        lepes = min(hatar, time.monotonic() + PG_LEPES_MP)
        while time.monotonic() < lepes and verzio() == v0:
            await asyncio.sleep(0.2)
        ELETJEL["utolso"] = time.time()


async def _masnak_kiad() -> list[dict]:
    """A másnak szóló sor (`signal_kuld.gep_kiad`); a hibája a Megjegyzés magamnak útját nem állítja meg."""
    try:
        import signal_kuld
        return await signal_kuld.gep_kiad()
    except Exception as e:  # noqa: BLE001
        logger.warning("csatorna_signal_gep: a másnak szóló sor nem olvasható (%s)", type(e).__name__)
        return []


async def ut_nyugta(request):
    """A gép nyugtája: {id, ok, hiba?, signal_ts?}. Siker: a sor kézbesített, a szövege törlődik."""
    if not gep_kulcs_e(request):
        return _nem_hiteles()
    d = await _torzs(request)
    try:
        kid = int(d.get("id"))
        ts = int(d["signal_ts"]) if d.get("signal_ts") is not None else None
    except (TypeError, ValueError):
        return _json({"hiba": "hibás törzs (id, ok, hiba, signal_ts)"}, 400)
    ok = d.get("ok") is True
    try:
        talalt = await asyncio.to_thread(tar().nyugta, kid, ok, str(d.get("hiba") or ""), ts)
    except Exception as e:  # noqa: BLE001
        return _json({"hiba": f"a sor nem írható: {type(e).__name__}"}, 503)
    if not ok:
        logger.warning("csatorna_signal_gep: a gép nem tudta elküldeni a #%s választ: %s", kid,
                       str(d.get("hiba") or "")[:200])
    return _json({"ok": True, "talalt": talalt})


UTAK = [
    (UT_BE, ["POST"], ut_be),
    (UT_KI, ["GET"], ut_ki),
    (UT_NYUGTA, ["POST"], ut_nyugta),
    *__import__("signal_kuld").UTAK,     # 12-02: a gép nyugtája a másnak szóló sorra + a kabin döntése (signal_kuld.py)
]


# ══ A KABIN ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def kabin_sor() -> str:
    """A kabin Csatornák-kártyájának kiegészítője: a gép figyel-e, a gazda-válasz kivétel, a sor számai."""
    try:
        import gazda_jelzes
        kapcs = "be" if gazda_jelzes.kapcsolo(NEV) else "ki"
        u = ELETJEL.get("utolso")
        gep = (f"figyel (utolsó lekérdezés {int(time.time() - u)} mp)" if gep_figyel() else
               "nem figyel (a laptop ki van kapcsolva, vagy a signal-gep szolgáltatás nem fut)")
        sz = tar().allapot().get("kimeno", {})
        sor = ", ".join(f"{k}: {v}" for k, v in sorted(sz.items())) or "üres"
        return (f" · a válasz neked, a Megjegyzés magamnak-ba (kapu nélkül is, CSATORNA_SIGNALGEP_KULDES): {kapcs}"
                f" · a gép: {gep} · kimenő sor: {sor}")
    except Exception as e:  # noqa: BLE001 — a kártya sora nem állíthatja meg a kártyát
        return f" · (a gép állapota nem olvasható: {type(e).__name__})"
