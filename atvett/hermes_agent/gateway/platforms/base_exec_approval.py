# Forrás: hermes-agent gateway/platforms/base_exec_approval.py @ 90f5ed2 (MIT) — pótlás: csak a fejléc-szöveg (a Hermes parancs-jóváhagyása nálunk NEM fut: a kifelé ható cselekvés kapuja a bizalom.py)
"""A Hermes veszélyes-PARANCS jóváhagyó gombjai a Bridge-ben nem futnak (a mi kapunk a kifelé ható CSELEKVÉSRE való,
`bizalom.py` / `action_draft`). Az illesztő osztálya mégis hivatkozik a fejlécre; ez a pótlás adja."""


def ea_header_text(*_a, **_k) -> str:
    return "⚠️ Jóváhagyás kell"


def approval_timeout_seconds(*_a, **_k) -> int:
    return 0


def format_approval_deadline_line(*_a, **_k) -> str:
    return ""
