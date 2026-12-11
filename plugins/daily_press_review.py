"""Daily press review — fetch the Echolot daily brief and store it in the RAG.

A pure fetch+store cron job (NO LLM): it pulls the Echolot daily brief HTML
(https://.../brief?lang=hu — VILÁG + ITTHON), extracts clean text, and writes
two entries (world + domestic) into the unified agent RAG under a dedicated
virtual agent ``echolot`` with category ``news``.

Why a virtual agent: the RAG read-path is unified (every agent reads all
agents' entries with provenance tags), so storing news under ``echolot`` makes
the whole fleet — and later the synthetic poll personas — continuously
"news-aware", while the [ECHOLOT] source tag keeps it distinct from analyst
output. The corpus grows by one world + one domestic entry per day.

Wired into server.py `_cron_loop` as a name special-case (`daily_press_review`),
seeded in plugins/recipes.py. Cron schedule interpreted in Europe/Budapest.
"""
from __future__ import annotations

import asyncio
import html as _htmlmod
import json
import logging
import os
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

import httpx

logger = logging.getLogger(__name__)

BRIEF_URL = os.getenv(
    # 11-22: az Echolot a Hostmanre költözött; a régi Railway-cím 404 (a sajtószemle némán elhasalt). Az új oldal a
    # `/brief`-ről a nyelvi oldalra irányít (`/en/brief`), a follow_redirects követi, az `extract_brief` ugyanúgy olvassa.
    "ECHOLOT_BRIEF_URL", "https://echolotnews.com/brief"
).strip().rstrip("/")
BRIEF_TIMEOUT = float(os.getenv("ECHOLOT_BRIEF_TIMEOUT", "25").strip() or "25")

_WS_RE = re.compile(r"\s+")
_TREND_BY_CLASS = {
    "trend-new": "new",
    "trend-rising": "rising",
    "trend-steady": "steady",
    "trend-fading": "fading",
}


def _clean(text: str) -> str:
    if not text:
        return ""
    return _WS_RE.sub(" ", _htmlmod.unescape(text)).strip()


class _BriefParser(HTMLParser):
    """stdlib-only parser for the Echolot brief page (no bs4 dependency)."""

    _KIND_BY_CLASS = {
        "brief-headline": "headline",
        "brief-lead": "lead",
        "brief-topic-title": "topic_title",
        "brief-topic-summary": "topic_summary",
        "brief-outlook": "outlook",
        "brief-local-title": "local_title",
        "brief-meta": "meta",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._cap: list[list] = []
        self._h1_depth = 0
        self._h1_buf: list[str] = []
        self._in_h1 = False
        self.date = ""
        self.headline = ""
        self._events: list[tuple[str, object]] = []
        self._pending_title = None
        self._cur_trend = None

    @staticmethod
    def _classes(attrs) -> list[str]:
        for name, value in attrs:
            if name == "class" and value:
                return value.split()
        return []

    def handle_starttag(self, tag, attrs):
        classes = self._classes(attrs)
        if tag == "h1":
            self._in_h1 = True
            self._h1_depth = 1
            self._h1_buf = []
            return
        if self._in_h1:
            self._h1_depth += 1
        if "brief-trend" in classes:
            for c in classes:
                if c in _TREND_BY_CLASS:
                    self._cur_trend = _TREND_BY_CLASS[c]
                    break
        if self._cap:
            self._cap[-1][1] += 1
        for c in classes:
            kind = self._KIND_BY_CLASS.get(c)
            if kind:
                self._cap.append([kind, 1, []])
                break

    def handle_endtag(self, tag):
        if self._in_h1:
            self._h1_depth -= 1
            if self._h1_depth <= 0:
                self._in_h1 = False
                self.date = _clean("".join(self._h1_buf))
        if self._cap:
            ctx = self._cap[-1]
            ctx[1] -= 1
            if ctx[1] <= 0:
                kind, _depth, buf = self._cap.pop()
                self._flush(kind, _clean("".join(buf)))

    def handle_data(self, data):
        if self._in_h1:
            self._h1_buf.append(data)
        if self._cap:
            self._cap[-1][2].append(data)

    def _flush(self, kind, value):
        if kind == "headline":
            if not self.headline:
                self.headline = value
        elif kind in ("local_title", "lead", "outlook", "meta"):
            self._events.append((kind, value))
        elif kind == "topic_title":
            self._pending_title = value
        elif kind == "topic_summary":
            title = self._pending_title or ""
            trend = self._cur_trend  # trend span sits between title and summary
            self._pending_title = None
            self._cur_trend = None
            self._events.append(("topic", {"title": title, "summary": value, "trend": trend}))

    def build(self) -> dict:
        local_title = lead = local_lead = outlook = meta = ""
        topics: list[dict] = []
        local_topics: list[dict] = []
        seen_local = False
        for ev, payload in self._events:
            if ev == "local_title":
                local_title = payload
                seen_local = True
            elif ev == "lead":
                if seen_local:
                    local_lead = local_lead or payload
                else:
                    lead = payload if not lead else lead + "\n" + payload
            elif ev == "outlook":
                outlook = payload
            elif ev == "meta":
                meta = payload
            elif ev == "topic":
                (local_topics if seen_local else topics).append(payload)
        return {
            "date": self.date, "headline": self.headline, "lead": lead,
            "topics": topics, "local_title": local_title, "local_lead": local_lead,
            "local_topics": local_topics, "outlook": outlook, "meta": meta,
        }


def extract_brief(html: str) -> dict:
    """Parse the brief HTML into a structured dict. Never raises."""
    p = _BriefParser()
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001 — malformed markup must not crash the cron loop
        pass
    return p.build()


def _topic_md(t: dict) -> str:
    head = f"## {t.get('title', '')}"
    if t.get("trend"):
        head += f" ({t['trend']})"
    return f"{head}\n{t.get('summary', '')}".rstrip()


# ⚠️ ITT ALLT a `_world_markdown` es a `_domestic_markdown` — a renderelt
# `/brief` oldal parseolt blokkjait alakitottak markdownna. 2026-08-30-an
# TOROLVE, mert MERVE keresztbe tettek a rovatokat: amit VILAG-kent tartak,
# az magyar belpolitika volt ("Magyar Peter… fenekkuszob"), az ITTHON pedig
# igy kezdodott: "🌍 Nemzetkozi lapszemle". A tartalom mostantol a kanonikus
# `structured_press_review`-bol jon. A holt kod meghagyasa csak meghivasra
# csabitana — a hiba pontos leirasa tobbet er nala.


async def _fetch_brief_html(lang: str, date: str | None = None) -> str:
    url = f"{BRIEF_URL}?date={date}&lang={lang}" if date else f"{BRIEF_URL}?lang={lang}"
    last_err = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=BRIEF_TIMEOUT, follow_redirects=True) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.text
        except (httpx.TransportError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            last_err = e
            logger.warning("press_review fetch attempt %d failed: %s", attempt + 1, e)
    raise RuntimeError(f"brief fetch failed: {last_err}")


def _already_stored(day_iso: str) -> bool:
    """True if today's world entry is already in the RAG (idempotent re-runs)."""
    from pyramid.memory_rag import _get_db
    conn = _get_db()
    try:
        row = conn.execute(
            "SELECT 1 FROM pyramid_agent_rag WHERE agent_id='echolot' "
            "AND category='news' AND task_title LIKE ? LIMIT 1",
            (f"%VILÁG%{day_iso}%",),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


# ── press_snapshots: dated "information-environment" archive (separate store) ──
# One row per (date_iso, lang, signal_type) with a JSON blob. This is the forward
# press DB the planned Flash pollster reads for news-grounded personas; it lives
# OUTSIDE the agent RAG. brief = date-accurate (works for backfill); spheres/news
# are "now"-only signals → captured for the current day only.

def _ensure_snapshots_table() -> None:
    from pyramid.memory_rag import _get_db
    conn = _get_db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS press_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date_iso TEXT NOT NULL,
                lang TEXT NOT NULL DEFAULT 'hu',
                signal_type TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(date_iso, lang, signal_type)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_snap_date ON press_snapshots(date_iso, lang)")
        conn.commit()
    finally:
        conn.close()


_ensure_snapshots_table()


def _snapshot_stored(day_iso: str, lang: str, signal_type: str) -> bool:
    from pyramid.memory_rag import _get_db
    conn = _get_db()
    try:
        row = conn.execute(
            "SELECT 1 FROM press_snapshots WHERE date_iso=? AND lang=? AND signal_type=? LIMIT 1",
            (day_iso, lang, signal_type),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _store_snapshot(day_iso: str, lang: str, signal_type: str, content_obj) -> int:
    """Idempotent upsert (INSERT OR IGNORE on the UNIQUE key). Returns 1 if new, else 0."""
    from pyramid.memory_rag import _get_db
    conn = _get_db()
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO press_snapshots (date_iso, lang, signal_type, content, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (day_iso, lang, signal_type,
             json.dumps(content_obj, ensure_ascii=False),
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


async def _capture_snapshot(day_iso: str, brief_html: str, lang: str = "hu",
                            live: bool = False, localized_only: bool = False) -> int:
    """Store the daily info-environment snapshot. Returns # of new signal rows.

    brief: always (date-accurate). news: per-language (fetch_news carries a
    language filter) → captured for every language. spheres/velocity/entities/
    trending/narrative are GLOBAL Echolot signals (no language param) → captured
    ONLY for the primary language; `localized_only=True` (non-primary langs)
    skips them so they are never mislabelled under pl/fr/it. All live signals
    reflect 'now', so they are captured only when live=True.
    """
    n = 0
    try:
        d = extract_brief(brief_html)
        n += _store_snapshot(day_iso, lang, "brief", {
            "headline": d.get("headline", ""), "lead": d.get("lead", ""),
            "topics": d.get("topics", []), "local_title": d.get("local_title", ""),
            "local_lead": d.get("local_lead", ""), "local_topics": d.get("local_topics", []),
            "outlook": d.get("outlook", ""),
        })
    except Exception as e:  # noqa: BLE001
        logger.warning("snapshot brief %s failed: %s", day_iso, e)

    if live:
        import _echolot_client as ec

        async def _grab(sig, coro):
            nonlocal n
            try:
                n += _store_snapshot(day_iso, lang, sig, await coro)
            except Exception as e:  # noqa: BLE001
                logger.warning("snapshot %s %s failed: %s", sig, day_iso, e)

        # news is language-filtered → always safe to capture per-lang
        if lang == "en":
            # EN-rétegzés: a recency-top a mindenkori "ébren lévő" időzónát
            # tükrözi (hajnalban au_*), a UK/US-korpusz üresre szűrődne — ezért
            # országprefix-kvóta fésülődik a globális merítés mellé.
            async def _en_news():
                base = await ec.fetch_news(days=1, limit=40, language=lang)
                arts = list(base.get("articles") or [])
                seen = {a.get("url") for a in arts}
                for pref in ("uk_", "us_"):
                    try:
                        extra = await ec.fetch_news(days=1, limit=15, language=lang,
                                                    source_prefix=pref)
                        for a in extra.get("articles") or []:
                            if a.get("url") not in seen:
                                seen.add(a.get("url"))
                                arts.append(a)
                    except Exception as e:  # noqa: BLE001
                        logger.warning("snapshot news %s quota failed: %s", pref, e)
                base["articles"] = arts
                base["count"] = len(arts)
                return base
            await _grab("news", _en_news())
        else:
            await _grab("news", ec.fetch_news(days=1, limit=40, language=lang))

        if localized_only:
            return n  # non-primary lang: only the per-language signals (brief + news)

        # GLOBAL signals below (no language param) → primary language only
        await _grab("spheres", ec.get_spheres())
        await _grab("velocity", ec.get_velocity(window_hours=24, limit=30))
        await _grab("entities", ec.get_top_entities(days=3, limit=30))

        # trending — capture, then derive narrative divergence on the top keywords
        trending = None
        try:
            trending = await ec.get_trending(days=1, limit=15)
            n += _store_snapshot(day_iso, lang, "trending", trending)
        except Exception as e:  # noqa: BLE001
            logger.warning("snapshot trending %s failed: %s", day_iso, e)
        try:
            kws = [t.get("keyword") for t in (trending or {}).get("trending", [])[:3] if t.get("keyword")]
            nar = {}
            for kw in kws:
                raw = await ec.narrative_divergence(kw, days=2, per_sphere_limit=3)
                # trim to essentials — which spheres cover it, with headlines+lean
                # (the raw response carries full article objects → ~100KB/keyword)
                nar[kw] = {
                    sph: [{"title": (a.get("title") or "")[:160],
                           "source": a.get("source") or a.get("source_name") or "",
                           "lean": a.get("lean") or ""} for a in arts]
                    for sph, arts in (raw.get("by_sphere") or {}).items()
                }
            if nar:
                n += _store_snapshot(day_iso, lang, "narrative", nar)
        except Exception as e:  # noqa: BLE001
            logger.warning("snapshot narrative %s failed: %s", day_iso, e)
    return n


_DATE_RE = re.compile(r"[?&]date=(\d{4}-\d{2}-\d{2})")


def _available_past_dates(html: str) -> list[str]:
    """ISO dates the brief date-nav still exposes (older days Echolot serves)."""
    seen: list[str] = []
    for m in _DATE_RE.finditer(html):
        d = m.group(1)
        if d not in seen:
            seen.append(d)
    return seen


# ══ EGYSEGES, STRUKTURALT SAJTOSZEMLE ═══════════════════════════════════
#
# EZ A KANONIKUS FORRAS. Ket fogyasztoja van, es ugyanazt kell latniuk:
#   1. ez a modul  -> a kozos agent-RAG (`echolot` virtualis agent),
#   2. a `daily_news_brief` prefetchere -> a Kommandant napi hirszemleje.
#
# MIERT VALTOTTA LE A RENDERELT OLDAL KAPARASAT (2026-08-30, meressel):
#   * A `/brief` oldal idonkent BETOLTO-KEPERNYOT ad ("Osszegyujtjuk a friss
#     hireket…", meta refresh 3) — nulla hir, nulla hiba. A scraper nem
#     kulonbozteti meg az ures naptol.
#   * A ket blokk KERESZTBE ment: amit a parser `headline`-kent (VILAG) tarolt,
#     az magyar belpolitika volt ("Magyar Peter… fenekkuszob"), a `local_title`
#     (ITTHON) pedig igy kezdodott: "🌍 Nemzetkozi lapszemle". Meg a masodik
#     blokk topicjai is magyar belpolitikaiak voltak. A VILAG rovatba tehat
#     naponta magyar belpolitika kerult — a KOZOS korpuszba, amibol az egesz
#     flotta es kesobb a szintetikus perszonak is olvasnak.
#   * Nem volt FORRASSZAM: LLM-proza, amibol nem derul ki, hogy egy hirt husz
#     forras hozott-e vagy egy.
#
# A strukturalt lapszam (`get_daily_edition`) mindharmat megoldja: klaszterezett
# sztorik, SZO SZERINTI cimmel, `source_count`-tal es `sphere`-rel, nyelvenkent.

#: Komoly szferak — a vilag-rovatban ezek kerulnek elore. A tobbit NEM dobjuk
#: el: egy szuk napon a rovat akkor is teljen meg. Csak a SORREND valtozik.
SERIOUS_SPHERES = {"global_anchor", "global_analysis", "global_press",
                   "global_economy", "global_conflict", "global_politics"}


#: Egy NEM szallitasi hiba (HTTP 5xx, az Echolot sajat hibakodja, pl. `OperationalError`) utan ennyi szunettel EGYSZER
#: ujrakerjuk a lapszamot. A szallitasi hibat (idotullepes, kapcsolodas) az `mcp_call` mar maga ujraprobalta, 45 s-os
#: idotullepessel — azt nem ismeteljuk, kulonben a prefetch-proba 180 s-os kerete elfogyna.
_LAPSZAM_UJRAKERES_S = 1.0


def _rovid_ok(szoveg: str, n: int = 160) -> str:
    return " ".join(str(szoveg or "").split())[:n]


async def _edition_stories(date_iso: str, lang: str, limit: int) -> tuple[list, str]:
    """Egy nap lapszamanak top-sztorijai ES a hiany OKA: `(sztorik, ok)`.

    MIERT AZ OK IS (Faber #40, 2026-12-11): ez a fuggveny korabban minden bajt
    (`no_snapshot`, az Echolot hibakodja, HTTP-hiba, idotullepes) ugyanarra az
    ures listara forditott. A prefetch-proba ezert csak annyit tudott mondani,
    hogy "hianyzik: vilag-szemle" — az onjavito kor nem lathatta, hogy egy
    atmeneti idotullepes volt (amit ujramer vagy kihagy), es Faber-kerelmet
    nyitott, mikozben ugyanaz a kod masodpercekkel elotte a reggeli brief
    probajaban zold volt. A hiany oka adat: tovabb kell adni, nem elnyelni.

    Az `ok` ures, ha van tartalom; kulonben rovid, gepileg is olvashato szoveg:
    "nincs lapszam (legutobbi: …)" a meg be nem fagyott napra, minden mas a
    hiba fajtaja es szovege (az `mcp_call` a kulcsot mar kimaszkolta).
    """
    try:
        import _echolot_client as echolot_client
    except ImportError as e:
        return [], _rovid_ok(f"az Echolot-kliens nem importalhato: {e}")
    if not getattr(echolot_client, "ECHOLOT_URL", ""):
        return [], "ECHOLOT_URL nincs beallitva"
    args = {"date": date_iso}
    if lang:
        args["lang"] = lang
    ok = ""
    for probalkozas in (1, 2):
        try:
            raw = await echolot_client.mcp_call("get_daily_edition", args)
            env = json.loads(raw) if isinstance(raw, str) else (raw or {})
            if not isinstance(env, dict):
                raise ValueError(f"varatlan valasz-alak: {type(env).__name__}")
            if env.get("error") == "no_snapshot":
                # A nap meg nem fagyott be (az Echolot 23:55-kor, budapesti ido szerint fagyaszt): nem hiba, nem
                # ismeteljuk. A `latest_available` megmondja, all-e a fagyasztas (ha napokkal regebbi).
                legutobbi = env.get("latest_available")
                return [], "nincs lapszam" + (f" (legutobbi: {legutobbi})" if legutobbi else "")
            if env.get("error"):
                ok = _rovid_ok(f"Echolot-hiba: {env['error']}")
            else:
                payload = env.get("payload")
                if isinstance(payload, str):
                    payload = json.loads(payload)
                stories = (payload or {}).get("top_stories") or []
                out = [
                    {"title": (st.get("title") or "").strip(),
                     "lead": (st.get("lead") or "").strip()[:240],
                     "sphere": st.get("sphere") or "",
                     "source_count": st.get("source_count") or 0,
                     "story_id": st.get("story_id") or st.get("id") or ""}
                    for st in stories[:limit] if (st.get("title") or "").strip()
                ]
                return out, ("" if out else "a lapszam ures (0 sztori)")
        except Exception as e:  # noqa: BLE001
            ok = _rovid_ok(f"{type(e).__name__}: {e}")
        logger.warning("lapszam (%s/%s) %d. kiserlet: %s", date_iso, lang, probalkozas, ok)
        if probalkozas == 2 or "transport error" in ok.lower():
            break           # a szallitasi hibat az `mcp_call` mar ujraprobalta
        await asyncio.sleep(_LAPSZAM_UJRAKERES_S)
    return [], ok


def stories_markdown(stories: list, *, with_sphere: bool = False) -> str:
    """Sztori-lista -> markdown. A forrasszam MINDIG ott van: az a mertek."""
    out = []
    for st in stories:
        head = f"- **{st['title']}** ({st['source_count']} forrás"
        if with_sphere and st.get("sphere"):
            head += f", {st['sphere']}"
        head += ")"
        if st.get("lead"):
            head += f"\n  {st['lead']}"
        out.append(head)
    return "\n".join(out).strip()


async def structured_press_review(date_iso: str | None = None, limit: int = 10,
                                  home_lang: str = "hu") -> dict:
    """A KANONIKUS sajtoszemle egy napra. Sose dob.

    Visszaad: {home_date, home_is_today, home_stories, world_date,
               world_stories, fresh_today, _error}
    A `home_*` a sajat nyelvterulet, a `world_*` az ANGOL lapszam (globalis).
    """
    from datetime import date as _date, timedelta as _td
    today = _date.today()
    wanted = [_date.fromisoformat(date_iso)] if date_iso else [today, today - _td(days=1)]
    out = {"home_date": None, "home_is_today": False, "home_stories": [],
           "world_date": None, "world_stories": [], "fresh_today": [], "_error": None}

    # A hiany OKA napokra bontva (Faber #40): a `_error` ebbol mondja ki, MIERT ures egy rovat.
    hazai_okok: list[str] = []
    vilag_okok: list[str] = []
    for d_ in wanted:
        st, ok = await _edition_stories(d_.isoformat(), home_lang, limit)
        if st:
            out["home_date"] = d_.isoformat()
            out["home_is_today"] = (d_ == today)
            out["home_stories"] = st
            break
        hazai_okok.append(f"{home_lang} {d_.isoformat()}: {ok}")
    for d_ in wanted:
        st, ok = await _edition_stories(d_.isoformat(), "en", limit)
        if st:
            st.sort(key=lambda x: (x["sphere"] not in SERIOUS_SPHERES, -x["source_count"]))
            out["world_date"] = d_.isoformat()
            out["world_stories"] = st
            break
        vilag_okok.append(f"en {d_.isoformat()}: {ok}")

    # A MAI friss tetelek — a lapszam fagyott (~21:55 UTC), a korpusz nem.
    if not date_iso:
        try:
            import _echolot_client as echolot_client
            data = await echolot_client.fetch_news(spheres=["hu_press"], days=1, limit=6)
            # ⚠️ `title_only`: a `/api/news` NEM ad leadet (mezoi: title, url,
            # source_name, category, spheres, published_at). A lapszam-sztorik
            # IGEN — es a kettot nem szabad egyformanak kezelni.
            #
            # MIERT SZAMIT EZ: a CIM onmagaban nem azonosit egy hirt. Elo pelda
            # ugyanerrol a naprol: a "paksi fenekkuszob" es a "dunai fenekkuszob"
            # cimbol KET KULON dolognak latszik — a LEAD-bol derul ki, hogy
            # ugyanaz a letesitmeny. Aki csak a cimbol indul ki, tevedni fog;
            # ezt a hibat en magam kovettem el ezen a napon.
            #
            # Ezert a jelolo AZ ADATBAN van, nem csak a promptban: barmely
            # jovobeli fogyaszto (deduplikacio, tenyellenorzes, osszevetes)
            # lassa, hogy ez a blokk KEVESEBBET tud a masiknal.
            out["fresh_today"] = [
                {"title": (a.get("title") or "").strip(),
                 "lead": "",
                 "title_only": True,
                 "source": a.get("source_name") or a.get("source") or "",
                 "url": a.get("url") or ""}
                for a in (data.get("articles") or [])[:6] if (a.get("title") or "").strip()
            ]
        except Exception as e:  # noqa: BLE001
            logger.warning("friss lekeres hiba: %s", e)
            hazai_okok.append(_rovid_ok(f"friss cikkek: {type(e).__name__}: {e}"))

    missing = []
    if not out["home_stories"] and not out["fresh_today"]:
        missing.append("hazai szemle" + (f" ({'; '.join(hazai_okok)})" if hazai_okok else ""))
    if not out["world_stories"]:
        missing.append("vilag-szemle" + (f" ({'; '.join(vilag_okok)})" if vilag_okok else ""))
    if missing:
        out["_error"] = "hianyzik: " + " · ".join(missing)
    return out


async def _store_brief(day_iso: str, html: str) -> int:
    """A nap szemleje a KANONIKUS strukturalt forrasbol a kozos RAG-be.

    A `html` parameter megmarad (a hivo ugyis lehuzza a pillanatkepekhez es a
    datum-navhoz), de a TARTALOM mar nem belole jon — lasd a fenti blokkot:
    a renderelt oldal kaparasa keresztbe tette a VILAG/ITTHON rovatot, es
    forrasszam nelkuli LLM-prozat adott.
    """
    from pyramid.memory_rag import add_to_agent_rag
    review = await structured_press_review(date_iso=day_iso)
    world = stories_markdown(review["world_stories"], with_sphere=True)
    local = stories_markdown(review["home_stories"])
    if not world and not local:
        # A strukturalt forras sem adott semmit — NE tarold a renderelt oldal
        # tartalmat helyette. A hianyt jelentjuk, nem potoljuk.
        logger.warning("press_review %s: a strukturalt lapszam URES — nincs RAG-iras", day_iso)
        return 0
    stored = 0
    if world:
        add_to_agent_rag(
            agent_id="echolot",
            content=f"Napi sajtószemle · VILÁG · {day_iso}\n\n{world}",
            task_title=f"Napi sajtószemle · VILÁG · {day_iso}",
            category="news",
        )
        stored += 1
    if local:
        add_to_agent_rag(
            agent_id="echolot",
            content=f"Napi sajtószemle · ITTHON · {day_iso}\n\n{local}",
            task_title=f"Napi sajtószemle · ITTHON · {day_iso}",
            category="news",
        )
        stored += 1
    return stored


async def fetch_and_store_press_review(lang: str = "hu", backfill: bool = True,
                                       localized_only: bool = False) -> dict:
    """Fetch the Echolot daily brief(s) and store world + domestic into the RAG.

    By default also backfills every older date the brief date-nav still exposes
    (~3 days), so the corpus seeds immediately and not only from the next cron
    run. Idempotent: each date dedups, so re-runs and the daily cron only add
    what is missing. `localized_only=True` (non-primary corpus languages) skips
    the global Echolot signals and the RAG write, capturing only the per-language
    brief + news into press_snapshots. Returns {ok, stored, days, skipped}.
    """
    today_iso = datetime.now(timezone.utc).date().isoformat()
    result: dict = {"ok": True, "stored": 0, "snapshots": 0, "days": [], "skipped": []}
    try:
        current_html = await _fetch_brief_html(lang)

        dates = [today_iso]
        if backfill:
            dates += [d for d in _available_past_dates(current_html) if d != today_iso]

        for d in dates:
            is_today = (d == today_iso)
            html = current_html if is_today else None
            try:
                # RAG brief (news corpus) — date-deduped. Only the primary
                # language feeds the (language-agnostic) `echolot` agent RAG;
                # non-primary corpus langs write to press_snapshots only.
                if localized_only:
                    pass
                elif _already_stored(d):
                    result["skipped"].append(d)
                else:
                    if html is None:
                        html = await _fetch_brief_html(lang, date=d)
                    n = await _store_brief(d, html)
                    result["stored"] += n
                    result["days"].append({"date": d, "stored": n})
                # press_snapshots (dated archive) — independently deduped.
                # Gate on the LAST signal we'd add (today: trending — the rich
                # live set; past: brief). _capture_snapshot uses INSERT OR IGNORE,
                # so a partially-captured day gets its missing signals filled.
                gate_signal = (("news" if localized_only else "trending")
                               if is_today else "brief")
                if not _snapshot_stored(d, lang, gate_signal):
                    if html is None:
                        html = await _fetch_brief_html(lang, date=d)
                    result["snapshots"] += await _capture_snapshot(
                        d, html, lang, live=is_today, localized_only=localized_only)
            except Exception as e:  # noqa: BLE001
                logger.warning("press_review %s failed: %s", d, e)

        logger.info("press_review: stored=%d snapshots=%d days=%s skipped=%s",
                    result["stored"], result["snapshots"],
                    [x["date"] for x in result["days"]], result["skipped"])
        return result
    except Exception as e:  # noqa: BLE001
        logger.error("press_review failed: %s", e)
        return {"ok": False, "error": str(e)}
