"""python -m faber_felho fut | egyszer | beallit | telepitesek — lásd a csomag fejlécét.

  telepitesek <APP_ID> <kulcs.pem>    CSAK OLVAS: az App telepítési azonosítója (a ..._TELEPITES_ID-hez)

Környezet (Railway, a `faber-felho` szolgáltatás; értékek a Kommandantnál):
  ANTHROPIC_API_KEY                   a Faber SAJÁT kulcsa (külön munkaterület, saját havi plafonnal)
  FABER_MA_AGENS_ID, FABER_MA_KORNYEZET_ID   a `beallit` kiírja
  FABER_BRIDGE_API                    a Bridge API-címe /api-val, mint a gépi Fabernél (https://…up.railway.app/api)
  FABER_FELHO_KULCS                   ugyanaz az érték, mint a Bridge-en (legalább 24 jel)
  FABER_GH_APP_ID, FABER_GH_APP_KULCS, FABER_GH_TELEPITES_ID   a `faber` GitHub App
  FABER_MOD                           arnyek (alapból) | eles
  FABER_MUHELYEK                      bridge (alapból)
"""
from __future__ import annotations

import os
import sys
import time

from .naplo import naplo


def _muhelyek() -> list[str]:
    return [m.strip() for m in os.environ.get("FABER_MUHELYEK", "bridge").split(",") if m.strip()]


def _mod() -> str:
    m = os.environ.get("FABER_MOD", "arnyek").strip().lower()
    return m if m in ("arnyek", "eles") else "arnyek"


def osszerak(env=None):
    """Az éles részek a környezetből. Ami hiányzik, azt KIMONDJA (SystemExit), nem indul félig."""
    import anthropic
    import faber_github
    from . import futtato, muhely, muhelyek
    from .bridge_kliens import BridgeKliens
    env = os.environ if env is None else env
    hiany = [n for n in ("ANTHROPIC_API_KEY", "FABER_MA_AGENS_ID", "FABER_MA_KORNYEZET_ID", "FABER_BRIDGE_API",
                         "FABER_FELHO_KULCS", "FABER_GH_APP_ID", "FABER_GH_APP_KULCS", "FABER_GH_TELEPITES_ID")
             if not env.get(n, "").strip()]
    if hiany:
        raise SystemExit("faber_felho: hiányzó beállítás: " + ", ".join(hiany))
    repok = [muhelyek.profil(m)["repo"].split("/")[1] for m in _muhelyek() if muhelyek.profil(m)]
    tok = faber_github.env_token("FABER_GH", repok, {"contents": "write", "pull_requests": "write",
                                                     "checks": "read"}, env=env)
    beall = muhely.Beallitas(agens_id=env["FABER_MA_AGENS_ID"], kornyezet_id=env["FABER_MA_KORNYEZET_ID"],
                             muhelyek=_muhelyek())
    return muhely.Muhely(BridgeKliens.kornyezetbol(env), futtato.MAKliens(anthropic.Anthropic()),
                         faber_github.Github(tok.token), beall, gh_token=tok.token)


def fut(egyszer: bool = False) -> None:
    m = osszerak()
    mod = _mod()
    naplo("indul", mod=mod, muhelyek=_muhelyek(), verzio=os.environ.get("RAILWAY_GIT_COMMIT_SHA", "")[:7])
    varakozas = float(os.environ.get("FABER_KOR_S", "60"))
    while True:
        try:
            m.bridge.eletjel({"mod": mod, "muhelyek": _muhelyek(),
                              "verzio": os.environ.get("RAILWAY_GIT_COMMIT_SHA", "")[:7]})
            m.kor(arnyek=(mod == "arnyek"))
        except Exception as e:  # noqa: BLE001 — a Bridge kiesése ne állítsa le a figyelőt
            naplo("kor_hiba", hiba=f"{type(e).__name__}: {str(e)[:300]}")
        if egyszer:
            return
        time.sleep(varakozas)


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in ("fut", "egyszer", "beallit", "telepitesek"):
        print(__doc__)
        return
    if argv[0] == "telepitesek" and len(argv) == 3:
        import faber_github
        with open(argv[2], encoding="utf-8") as f:
            for t in faber_github.telepitesek(argv[1], f.read()):
                print(f"telepítési azonosító: {t['id']}  fiók: {t['fiok']}  repók: {t['repok']}")
        return
    if argv[0] == "beallit":
        import anthropic
        from . import homokozo
        for k, v in homokozo.beallit(anthropic.Anthropic()).items():
            print(f"{k}={v}")
        return
    fut(egyszer=argv[0] == "egyszer")


if __name__ == "__main__":
    main(sys.argv[1:])
