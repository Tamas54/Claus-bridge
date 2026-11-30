"""12-01 — a bukott, NEM olvasó lépés mindig látszik a Feldwebel válaszában (OpenClaw run/payloads.ts tanulsága)."""
from feldwebel import responder


def test_iro_es_kuldo_hiba_latszik_olvaso_nem():
    sor = responder.bukott_lepesek([
        ("send_email", {"to": "x"}, "SMTP 550: mailbox unavailable", False),
        ("tweet_tervezet", {"szoveg": "x"}, "a tervezet nem menthető", False),
        ("web_search", {"query": "q"}, "ReadTimeout", False),          # olvasás: a válasz maga mondja, ha kell
    ])
    assert "`send_email` — SMTP 550" in sor and "`tweet_tervezet`" in sor
    assert "web_search" not in sor and sor.startswith("\n\n⚠️ Nem sikerült")


def test_kapu_elutasitas_es_siker_nem_kerul_bele():
    assert responder.bukott_lepesek([("send_email", {}, "a Kommandant jóváhagyása kell", True),
                                     ("send_email", {}, None, False)]) == ""


def test_ugyanaz_a_hiba_egyszer():
    sor = responder.bukott_lepesek([("create_task", {}, "DB hiba", False)] * 3)
    assert sor.count("create_task") == 1


def test_ismeretlen_eszkoz_irasnak_szamit():
    assert "`mcp_valami`" in responder.bukott_lepesek([("mcp_valami", {}, "500", False)])


def test_hibas_bemenet_nem_dob():
    assert responder.bukott_lepesek(None) == "" and responder.bukott_lepesek([("x",)]) == ""
