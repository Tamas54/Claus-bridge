"""A Gmail-értesítő a levél LÉNYEGÉT küldi, nem a csonkját — 2026-12-03.

A hiba (a Kommandant, Telegram, 14:08): a „🟠 GMAIL —” értesítésben a Gmail ~200 jeles kivonata állt, szó közepén vágva
(„… nemzedékeket köt össze: apák és”). „Nem foglalta össze nekem az emailt, csak levágta.”

Amit ezek a tesztek őriznek:
  1. az értesítésben a levél összefoglalója áll (ki írt, mit akar), alatta: válasz kell-e, határidő — nem a nyers szöveg;
  2. a modell a levél TÖRZSÉT kapja (a kérés a levél végén is lehet), nem a kivonatot;
  3. a levél személyes adat: a cél csak-Claude (`llm_kapu.szemelyes`), és az olcsó szinten megy (Haiku);
  4. modellhibánál és időtúllépésnél a régi kivonat a tartalék, de MONDATHATÁRON vágva és „…”-tel jelölve.
A levél kitalált (feladó, cím, tartalom); hálózat nincs: a Gmail-szolgáltatás és a modellhívás hamis.
"""
from __future__ import annotations

import asyncio
import base64
import json
from unittest.mock import MagicMock

import pytest

import feldwebel
import llm_kapu
import server
from feldwebel import BridgeContext
from feldwebel.triage import gmail_ertesites, mondathataron

FELADO = "Minta Péter <minta.peter@example.com>"
TARGY = "Fontos: a jövő heti edzés"          # a „fontos” szó miatt sürgős → értesítés megy
TORZS = ("Szia Tamás! Gondoltam, írok pár sort a jövő heti edzésről. A csapat úgy döntött, hogy a keddi alkalom "
         "átkerül csütörtökre, mert a tornatermet felújítják. Az új időpont csütörtök este hét óra, a helyszín a "
         "régi iskola tornaterme marad. Hozz magaddal váltócipőt, mert a parkettára utcai cipővel nem lehet "
         "belépni.\n\nKérlek, péntek délig jelezz vissza, hogy jössz-e, mert addig kell leadnom a létszámot.\n\n"
         "Üdv,\nPéter")
#: a Gmail-kivonat: ~200 jel, szó közepén vágva — pontosan így jött a hibás értesítés
KIVONAT = TORZS.replace("\n", " ")[:200]
OSSZEFOGLALO = ("Minta Péter jelzi, hogy a keddi edzés csütörtök este hétre kerül. Azt kéri, péntek délig jelezd, "
                "hogy mész-e.")


def _gmail(snippet: str = KIVONAT, torzs: str = TORZS) -> MagicMock:
    svc = MagicMock()
    uz = svc.users.return_value.messages.return_value
    uz.list.return_value.execute.return_value = {"messages": [{"id": "m-1"}]}
    uz.get.return_value.execute.return_value = {
        "id": "m-1", "snippet": snippet,
        "payload": {"mimeType": "text/plain",
                    "headers": [{"name": "From", "value": FELADO}, {"name": "Subject", "value": TARGY},
                                {"name": "Date", "value": "Thu, 3 Dec 2026 14:07:00 +0100"}],
                    "body": {"data": base64.urlsafe_b64encode(torzs.encode()).decode()}}}
    svc.users.return_value.getProfile.return_value.execute.return_value = {"historyId": "42"}
    return svc


class _Modell:
    """A hamis kapu (`ctx.llm_chat` = élesben `server.sf_chat`): rögzíti, mit kapott, és a megadott módon felel."""

    def __init__(self, valasz: dict | None = None, hiba: dict | None = None, kesik: float = 0.0):
        self.valasz, self.hiba, self.kesik, self.hivasok = valasz, hiba, kesik, []

    async def __call__(self, payload, *, purpose=""):
        self.hivasok.append((payload, purpose))
        if self.kesik:
            await asyncio.sleep(self.kesik)
        if self.hiba is not None:
            return None, self.hiba, []
        return {"model": "claude-haiku-5-5", "provider": "anthropic",
                "choices": [{"message": {"content": json.dumps(self.valasz, ensure_ascii=False)}}]}, None, []


@pytest.fixture
def futas(monkeypatch):
    """`capture_gmail_poll` egy kitalált levélen; a Telegram-értesítések listája a kimenet."""
    kuldott: list[str] = []

    async def push(szoveg):
        kuldott.append(szoveg)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "kamu-kulcs")    # élesben az Anthropic kapja a személyes adatot
    monkeypatch.setattr(server, "_enforce", lambda *a, **k: None)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "_bridge_capture_event", lambda *a, **k: None)
    for k in ("gmail_service", "gmail_history_id", "gmail_last_ok"):
        monkeypatch.setitem(server._capture_state, k, None)

    def fut(modell: _Modell, svc: MagicMock | None = None) -> list[str]:
        ctx = BridgeContext(llm_chat=modell, siliconflow_models=server.SILICONFLOW_MODELS)
        monkeypatch.setattr(feldwebel, "get_ctx", lambda: ctx)
        server._capture_state["gmail_service"] = svc or _gmail()
        server._capture_state["gmail_history_id"] = None
        asyncio.run(server.capture_gmail_poll())
        return kuldott
    return fut


# ── 1–3. Az összefoglaló megy, a levél törzséből, csak Claude-nak ────────────────────────────────────────────────

def test_az_ertesitesben_az_osszefoglalo_all_nem_a_level_eleje(futas):
    modell = _Modell({"priority": "urgent", "category": "personal", "summary_hu": OSSZEFOGLALO,
                      "valasz_kell": True, "hatarido": "péntek dél", "suggested_action": "reply"})
    kuldott = futas(modell)
    assert len(kuldott) == 1
    uz = kuldott[0]
    assert uz.startswith("🟠 <b>GMAIL</b> — Fontos: a jövő heti edzés")
    assert "<b>From:</b> Minta Péter" in uz
    assert OSSZEFOGLALO in uz
    assert "↩️ Válasz kell" in uz and "⏰ Határidő: péntek dél" in uz
    # a hiba ellenkezője: a nyers levélszöveg (a kivonat) NEM kerül az értesítésbe
    assert "Gondoltam, írok pár sort" not in uz and KIVONAT not in uz
    assert "összefoglaló most nem készült" not in uz


def test_a_modell_a_level_torzset_kapja_szemelyes_celon_olcso_szinten(futas):
    modell = _Modell({"priority": "urgent", "category": "personal", "summary_hu": OSSZEFOGLALO,
                      "valasz_kell": True, "hatarido": "péntek dél", "suggested_action": "reply"})
    futas(modell)
    assert len(modell.hivasok) == 1
    payload, purpose = modell.hivasok[0]
    szoveg = payload["messages"][-1]["content"]
    # a kérés és a határidő a levél VÉGÉN áll — a kivonatban nincs benne, a modell mégis látja
    assert "péntek délig jelezz vissza" not in KIVONAT and "péntek délig jelezz vissza" in szoveg
    # személyes adat: csak Claude kaphatja (kínai modell nem), és az olcsó szinten (Haiku) megy
    assert llm_kapu.szemelyes(payload, purpose), "a levél csak-Claude célon menjen"
    assert llm_kapu.szint_valaszt(payload, purpose)[0] == "olcso"
    assert llm_kapu.SZINTEK["olcso"]["modell"] == "claude-haiku-5-5"


def test_nem_kell_valaszolni_es_nincs_hatarido_is_kimondva():
    uz = gmail_ertesites(TARGY, "Minta Péter", {"summary_hu": "Minta Péter megköszöni a tegnapi segítséget.",
                                                "valasz_kell": False, "hatarido": None})
    assert "Nem kell válaszolni · nincs határidő" in uz


def test_a_targy_es_az_osszefoglalo_html_biztos():
    uz = gmail_ertesites("<script> & társai", "Kis <Béla>", {"summary_hu": "A <b> címke & a jel marad szöveg."})
    assert "&lt;script&gt; &amp; társai" in uz and "Kis &lt;Béla&gt;" in uz and "A &lt;b&gt; címke &amp;" in uz


# ── 4. Tartalék: mondathatáron vágva, jelölve — szó közepén soha ────────────────────────────────────────────────

def _tartalek_ellenoriz(uz: str) -> None:
    assert "(összefoglaló most nem készült — a levél eleje)" in uz
    sor = uz.split("\n")[3]
    # a kivonat (szó közepén vágva: „… a he”) utolsó TELJES mondatáig megy, és „…”-tel jelölve; a csonka maradék nem
    assert not KIVONAT.endswith((".", "!", "?")), "a teszt kivonata szó közepén ér véget, mint a hibás értesítésé"
    assert sor == TORZS[:TORZS.index("felújítják.") + len("felújítják.")] + " …", sor


def test_modellhibanal_a_kivonat_mondathataron_vagva_megy(futas):
    kuldott = futas(_Modell(hiba={"code": "szemelyes_adat", "message": "nincs Anthropic-kulcs"}))
    assert len(kuldott) == 1
    _tartalek_ellenoriz(kuldott[0])


def test_idotullepesnel_a_kivonat_mondathataron_vagva_megy(futas, monkeypatch):
    monkeypatch.setattr(server, "GMAIL_OSSZEGZES_TIMEOUT", 0.05)
    kuldott = futas(_Modell({"priority": "urgent", "summary_hu": OSSZEFOGLALO}, kesik=1.0))
    assert len(kuldott) == 1
    _tartalek_ellenoriz(kuldott[0])


def test_ertelmezhetetlen_valasznal_is_a_tartalek_megy(futas):
    modell = _Modell()
    modell.valasz = "ez nem JSON"                     # json.dumps → idézőjeles sztring, nem dict → nincs összefoglaló
    kuldott = futas(modell)
    _tartalek_ellenoriz(kuldott[0])


@pytest.mark.parametrize("szoveg, varhato", [
    # a valódi hibás kivonat alakja: mondatvégig, jelölve
    ("Szia! Írok pár sort. A Ferencváros több, mint egy futballcsapat. 1899 óta része a sport történetének, és apák és",
     "Szia! Írok pár sort. A Ferencváros több, mint egy futballcsapat. …"),
    # teljes, mondatvéggel záruló rövid szöveg: változatlan
    ("Holnap tízkor jó?", "Holnap tízkor jó?"),
    # Gmail-entitás feloldva
    ("Csatolom a &#39;végleges&#39; változatot.", "Csatolom a 'végleges' változatot."),
    ("", ""),
])
def test_mondathataron(szoveg, varhato):
    assert mondathataron(szoveg) == varhato


def test_mondatveg_nelkul_szohataron_vag():
    szoveg = "nagyon hosszú mondat írásjel nélkül " * 20
    ki = mondathataron(szoveg, max_kar=100)
    assert ki.endswith(" …") and len(ki) <= 102
    assert all(sz in ("nagyon", "hosszú", "mondat", "írásjel", "nélkül") for sz in ki.removesuffix(" …").split())


def test_rovid_teljes_level_mondatveg_nelkul_valtozatlan():
    """A Gmail ~200 jelnél vág: a rövidebb kivonat maga a teljes levél — abból nem vágunk le szót."""
    uz = gmail_ertesites("Kérdés", "Minta Péter", None, "Holnap tízkor jó neked")
    assert "\nHolnap tízkor jó neked\n" in uz


def test_surgos_kulcsszo_egesz_szora():
    """12-03: „A Fradi fontosságáról” nem sürgős (a „fontos” csak szórészlet); „Fontos: …” és „SÜRGŐS!” az."""
    import server
    assert server._categorize_email("valaki@example.com", "A Fradi fontosságáról") == "normal"
    assert server._categorize_email("valaki@example.com", "Fontos: holnapi határidő") == "urgent"
    assert server._categorize_email("valaki@example.com", "SÜRGŐS! Hívj vissza") == "urgent"
    assert server._categorize_email("valaki@example.com", "urgentness of nothing") == "normal"
