"""TÖMÖR MAKRÓ-ADAT A KONTEXTUSBAN (12-01, web-Claus #3137): az `ai_query` `hu_macro` + `inflation_focus`
adatkontextussal 119 ezer tokenes promptot kapott, a no_tools hívás 230 mp után időtúllépésbe futott. A
`get_macro_indicator` válaszainak nagyobb része auditnyom; a blokkba most a szám, egység, időszak, státusz, forrás, a
két mérték és a mérték-megjegyzés kerül — adat nem vész el."""
from __future__ import annotations

import json

import _statdata_client as S

NYERS = {
    "country": "HU", "indicator": "cpi", "value": 2.0, "unit": "annual % change (YoY)", "unit_kind": "rate",
    "period": "2026-10", "status": "fresh", "source_used": "KSH flash far 2026-10",
    "source_url": "https://www.ksh.hu/gyorstajekoztatok/far/far2610.html", "freshness_threshold_days": 85,
    "confidence": "official", "fallback_chain": ["ksh_flash"],
    "all_attempts": [{"resolver": "ksh_flash", "outcome": "ok", "value": 2.0, "period": "2026-10", "fresh": True}],
    "agent_instruction": "Ez a TÉNYLEGES legfrissebb HU cpi adat … " * 3, "measure": "national CPI",
    "methodology_note": "Eurostat HICP COICOP 2.0 átvezetés 2026-01-tól … " * 2,
    "measures": {"national_cpi": {"value": 2.0, "period": "2026-10", "status": "fresh", "measure": "national CPI",
                                  "source_used": "KSH flash far 2026-10", "source_url": "https://www.ksh.hu/x"},
                 "hicp": {"value": 2.4, "period": "2026-10", "status": "fresh", "measure": "HICP",
                          "source_used": "Eurostat prc_hicp_minr"}},
    "measures_note": "A NEMZETI CPI ÉS A HICP KÉT KÜLÖN MÉRTÉK.",
}


def test_az_adat_marad_az_auditnyom_kimarad():
    nyers = json.dumps(NYERS, ensure_ascii=False)
    t = json.loads(S.tomor_makro(nyers))
    assert t["value"] == 2.0 and t["period"] == "2026-10" and t["status"] == "fresh"
    assert t["source_used"] == "KSH flash far 2026-10" and t["source_url"].startswith("https://www.ksh.hu/")
    assert t["measures"]["hicp"]["value"] == 2.4 and t["measures_note"].startswith("A NEMZETI CPI")
    for audit in ("fallback_chain", "all_attempts", "agent_instruction", "methodology_note", "freshness_threshold_days"):
        assert audit not in t, audit
    assert len(S.tomor_makro(nyers)) < len(nyers) * 0.6        # élesben mérve: 1783 → ~700 karakter


def test_elavult_adat_jelolve():
    t = json.loads(S.tomor_makro(dict(NYERS, status="stale")))
    assert t["status"] == "stale" and "ELAVULT" in t["figyelem"]


def test_hiba_es_nem_makro_valtozatlan():
    hiba = json.dumps({"error": "timeout"})
    assert S.tomor_makro(hiba) == hiba and S.tomor_makro("nem JSON") == "nem JSON"
    blokk = S.format_data_block([
        {"tool": "get_macro_indicator", "args": {"country": "HU", "indicator": "cpi"},
         "result": json.dumps(NYERS, ensure_ascii=False)},
        {"tool": "get_fred_data", "args": {"series_id": "CPIAUCSL"}, "result": '{"all_attempts": "marad"}'}])
    assert "all_attempts\": [" not in blokk and "agent_instruction" not in blokk    # a makró-tétel tömör
    assert '{"all_attempts": "marad"}' in blokk                                     # a FRED-tétel változatlan
