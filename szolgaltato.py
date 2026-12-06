"""LLM-SZOLGÁLTATÓ (2026-11-30): a Bridge saját (nem Claude) modelljei a SiliconFlow helyett a Venice.ai-n.

MIÉRT
-----
A Kommandant, 11-30: „A Bridge MODELLJEI nem rosszak. UGYANAKKOR! kénytelenek leszünk a Bridge-n lecserélni a
szolgáltatót a Venice.ai-re.” A modellek maradnak (Kimi K3.1 Pro, DeepSeek V4 Pro, GLM 5.3 + Flash, DeepSeek V4.1
Flash), csak a szolgáltató cserélődik. A K2.7 kikerül („K2.7 kidobva, K3.1. és GLM 5.3 flash is kell”).

HOGYAN
------
A Bridge-ben a modellek a SiliconFlow-azonosítójukkal élnek (`moonshotai/Kimi-K3.1-Pro`, `zai-org/GLM-5.3` …), és
ezekre épül a szintválasztás, a nyom, a helyettesítés-felismerés és a fejléc. Ezért a kód a régi azonosítókat
használja tovább, és a fordítás a HTTP-hívás határán történik, EGY helyen:

  * `keres(body)`   — a kérés a Venice nyelvére: modellnév, a gondolkodás kapcsolója (a Venice a `thinking`,
                      `enable_thinking`, `thinking_budget`, `chat_template_kwargs` mezőt 400-zal elutasítja, mérve
                      11-30; a megfelelője a `venice_parameters.disable_thinking`), és a Venice saját
                      rendszerszövege KI (`include_venice_system_prompt=false`; alapból be van kapcsolva, és egy
                      „mondd: rendben” kérést is ~1500 tokenre hízlalt, mérve 11-30).
  * `valasz(data, kert)` — a válasz `model` mezője vissza a Bridge-azonosítóra, ha UGYANAZ a modell válaszolt (a
                      `venice_model` mező őrzi az eredetit). Ha nem ugyanaz (helyettes), a válaszoló Bridge-neve
                      marad benne, és a `llm_kapu.helyettesitett` KIMONDJA a váltást — néma modellváltás nincs.
  * `alap_url()`, `kulcs()` — a szolgáltató címe és kulcsa.

KÖRNYEZET (Railway-változó; a kulcs soha nem kerül fájlba vagy naplóba)
---------------------------------------------------------------------
  LLM_SZOLGALTATO   siliconflow | venice — alap: siliconflow (a régi út érintetlen)
  VENICE_API_KEY    a Venice-kulcs (a Kommandanté)
  VENICE_BASE_URL   alap: https://api.venice.ai/api/v1

A SZEMÉLYES ADAT SZABÁLYA NEM VÁLTOZIK (a Kommandant, 11-30: „nem.”): kínai modell a Venice-en sem kap levelet,
naptárt, saját adatot — azt továbbra is a `llm_kapu.szemelyes` dönti el, szolgáltatótól függetlenül.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger("szolgaltato")

SF_ALAP = "https://api.siliconflow.com/v1"
VENICE_ALAP = "https://api.venice.ai/api/v1"

#: A Bridge-azonosító (SiliconFlow-név, kisbetűsen) → a Venice-azonosító. MÉRVE 11-30 (a `/models` lista + egy-egy
#: éles hívás, eszközhívással): mind él, mind hív eszközt.
VENICE_MODELLEK = {
    # Kimi — a K2.7 kidobva (a Kommandant, 11-30): ahol a kód még K2.7-et kér, a K3.1 Pro válaszol
    "moonshotai/kimi-k3.1-pro": "kimi-k3-1-pro",
    "moonshotai/kimi-k3": "kimi-k3",
    "moonshotai/kimi-k2.7-code": "kimi-k3-1-pro",
    "moonshotai/kimi-k2.6": "kimi-k3-1-pro",
    # DeepSeek
    "deepseek-ai/deepseek-v4-pro-0813": "deepseek-v4-pro-0813",
    "deepseek-ai/deepseek-v4-pro": "deepseek-v4-pro",
    "deepseek-ai/deepseek-v4.1-flash": "deepseek-v4-1-flash",
    "deepseek-ai/deepseek-v4.1-flash-1017": "deepseek-v4-1-flash-1017",
    "deepseek-ai/deepseek-v4-flash": "deepseek-v4-flash",
    "deepseek-ai/deepseek-v4-flash-0731": "deepseek-v4-flash-0731",
    "deepseek-ai/deepseek-v3.2": "deepseek-v3.2",
    # GLM
    "zai-org/glm-5.3": "z-ai-glm-5-3",
    "zai-org/glm-5.3-flash": "z-ai-glm-5-3-flash",
    "zai-org/glm-5.2": "zai-org-glm-5-2",
    "zai-org/glm-5.1": "zai-org-glm-5-1",
    "zai-org/glm-5": "zai-org-glm-5",
    # Amazon — 12-06: a GLM-5.3 helyén (lásd `VENICE_CSERE`)
    "amazon/ergo-1.0": "amazon-ergo-1-0",
    # Beágyazás
    "baai/bge-m3": "text-embedding-bge-m3",
    "qwen/qwen3-embedding-8b": "text-embedding-qwen3-8b",
    "qwen/qwen3-embedding-0.6b": "text-embedding-qwen3-0-6b",
}

#: A Venice-en NINCS meg — HELYETTES válaszol, és a válasz ezt kimondja (a `model` a helyettes Bridge-neve).
#: A Tencent Hy3 (a SiliconFlow-on ingyenes fordító- és persona-modell) helyén a DeepSeek V4.1 Flash: a 07-19-i
#: H2-mérésben fordításban döntetlen volt a V4-Flash-sel, és a Kommandant 11-30-án: „Deepseek 4.1 flash is kelleni fog”.
VENICE_HELYETTES = {
    "tencent/hy3": "deepseek-v4-1-flash",
}

#: A Kommandant DÖNTÉSE szerinti csere (a modell a Venice-en megvan, de helyette más válaszol) — KIMONDVA, mint a
#: helyettesnél: a válasz `model`-je a válaszoló Bridge-neve, a jelvény, a napló és a nyom azt mutatja.
#: 12-06, a Kommandant: „ha olcsóbb a GLM-nél, annál BIZTOSAN okosabb, mert sokkal újabb, ráadásul gyorsabb is, a
#: Kimit ugyan megtartjuk”. MÉRVE 12-06 (a valódi Agora-feladaton, 2 sztori × 2 perszóna): a GLM-5.3 mindkét
#: próbán a teljes 8000-es keretet gondolkodásra égette, és üres választ adott (élesben kommentenként 9–32 ezer
#: kimeneti token, 6–18 cent); az Ergo (közepes gondolkodás) 0,5–1,6 cent, 12–28 s, a Kimi K3.1 Pro szintjén.
#: Gyenge pontja: 18 magyar kommentből 2-be idegen szót kevert (kínai, török) — ezt az Agora `content_guard`-ja
#: visszadobja és újraíratja. A Kimi és a GLM-5.3-Flash marad. Visszakapcsolás redeploy nélkül: `GLM53_CSERE=0`.
VENICE_CSERE = {
    "zai-org/glm-5.3": "amazon-ergo-1-0",
}
#: Az Ergo gondolkodása: a „low” 18-ból több kommentbe kevert idegen szót, mint a „medium” — ennél lejjebb nem megy
#: (a kért „none”/„low”, és a gondolkodás kikapcsolása is „medium” lesz; a „high” és fölötte marad).
ERGO = "amazon-ergo-1-0"
ERGO_MIN_GONDOLKODAS = "medium"

#: Venice-árak (USD / millió token: bemenet, kimenet) — a `/models` lista szerint, 11-30. Csak BECSLÉSHEZ (keret
#: előre): a tényleges árat a Venice minden válaszban megmondja (`cost.usd`), a könyvelés azt használja.
VENICE_ARAK = {
    "kimi-k3-1-pro": (2.00, 10.00),
    "kimi-k3": (3.75, 18.75),
    "deepseek-v4-pro-0813": (1.65, 4.95),
    "deepseek-v4-pro": (1.65, 3.301),
    "deepseek-v4-1-flash": (0.30, 1.20),
    "deepseek-v4-1-flash-1017": (0.30, 1.20),
    "deepseek-v4-flash": (0.138, 0.275),
    "deepseek-v4-flash-0731": (0.13, 0.26),
    "z-ai-glm-5-3": (1.75, 5.50),
    "z-ai-glm-5-3-flash": (0.15, 0.50),
    "zai-org-glm-5-2": (1.40, 4.40),
    "amazon-ergo-1-0": (1.00, 3.00),
}

#: A gondolkodás SiliconFlow-kapcsolói — a Venice egyiket sem fogadja (400, „Unrecognized key(s)”, mérve 11-30).
_GONDOLAT_MEZOK = ("thinking", "enable_thinking", "thinking_budget", "chat_template_kwargs")
#: A Kimi K2 `thinking_budget`-je a Bridge-ben a kikapcsolás jele volt (`server.KIMI_K2_GONDOLAT_KI` = 128); e alatt
#: vagy ennyinél a Venice-en kikapcsoljuk a gondolkodást.
_KICSI_GONDOLAT_KERET = 1024

_figyelmeztetve: set[str] = set()


# ══ KÖRNYEZET — hívásonként olvasva (a tesztek és a Railway-változó egyértelműen hat) ═══════════════════════

def _env(nev: str) -> str:
    return (os.environ.get(nev) or "").strip()


def aktiv() -> str:
    """`venice` vagy `siliconflow` — az `LLM_SZOLGALTATO` dönt, alapból a régi út."""
    return "venice" if _env("LLM_SZOLGALTATO").lower() == "venice" else "siliconflow"


def venice() -> bool:
    return aktiv() == "venice"


def nev() -> str:
    """A kimondott név (jegyzetbe, hibaüzenetbe): `Venice` vagy `SiliconFlow`."""
    return "Venice" if venice() else "SiliconFlow"


def kieses_jel() -> str:
    """A kiesés jegyzetének jele (`SILICONFLOW-KIESÉS` / `VENICE-KIESÉS`) — a `llm_kapu.SF_TARTALEK_JELEK` mindkettőt
    ismeri."""
    return f"{nev().upper()}-KIESÉS"


def helyen() -> str:
    """Ragozott hely a szövegekbe: „a Venice-en” / „a SiliconFlow-n”."""
    return "a Venice-en" if venice() else "a SiliconFlow-n"


def kulcs_nev() -> str:
    return "VENICE_API_KEY" if venice() else "SILICONFLOW_API_KEY"


def alap_url(sf_alap: str = "") -> str:
    """A chat/embedding végpont alapja. Venice-módban a hívó SiliconFlow-alapja nem számít."""
    if venice():
        return (_env("VENICE_BASE_URL") or VENICE_ALAP).rstrip("/")
    return (sf_alap or _env("SILICONFLOW_BASE_URL") or SF_ALAP).rstrip("/")


def kulcs(sf_kulcs: str = "") -> str:
    """Az aktív szolgáltató kulcsa. Venice-módban a hívó SiliconFlow-kulcsa nem számít."""
    if venice():
        return _env("VENICE_API_KEY")
    return sf_kulcs or _env("SILICONFLOW_API_KEY")


# ══ MODELLNÉV ═══════════════════════════════════════════════════════════════════════════════════════════

def venice_modell(modell: str) -> str:
    """A Bridge-azonosító Venice-neve. A már Venice-nevet (vagy az ismeretlent) változatlanul hagyja: a Venice 404-gyel
    és javaslattal felel rá („Did you mean …”), és ez hibaként visszajut a hívóhoz — a `sf_chat` tartalékra vált."""
    m = (modell or "").strip()
    k = m.lower()
    if k in VENICE_CSERE and csere_be():
        c = VENICE_CSERE[k]
        if "csere:" + k not in _figyelmeztetve:
            _figyelmeztetve.add("csere:" + k)
            logger.warning("szolgaltato: a(z) `%s` helyén `%s` válaszol (a Kommandant döntése, 12-06; kimondva)", m, c)
        return c
    if k in VENICE_MODELLEK:
        return VENICE_MODELLEK[k]
    if k in VENICE_HELYETTES:
        h = VENICE_HELYETTES[k]
        if k not in _figyelmeztetve:
            _figyelmeztetve.add(k)
            logger.warning("szolgaltato: a(z) `%s` nincs a Venice-en — helyette `%s` válaszol (kimondva)", m, h)
        return h
    return m


def valodi_modell(modell: str) -> str:
    """A Bridge-azonosító, amelyik VALÓBAN válaszolni fog: Venice-módban a helyettes (Hy3 → V4.1 Flash) Bridge-neve,
    egyébként önmaga. A naplóba, nyomba, kalibrációs kulcsba ez kerül — ne a kért, de nem elérhető modell neve."""
    k = (modell or "").strip().lower()
    if venice() and (k in VENICE_HELYETTES or (k in VENICE_CSERE and csere_be())):
        return bridge_modell(venice_modell(modell))
    return modell


def csere_be() -> bool:
    """A `VENICE_CSERE` él-e (alapból igen; `GLM53_CSERE=0` a Railway-en: a GLM-5.3 válaszol, redeploy nélkül)."""
    return _env("GLM53_CSERE") != "0"


def dontott_csere(kert: str, valodi: str) -> bool:
    """A válaszoló a Kommandant döntése szerinti csere-e (nem kiesés): a hívó a jelvényen kimondja, de riasztást nem
    küld („a szolgáltató nem szolgált ki”), mert nem az történt."""
    k = (kert or "").strip().lower()
    return (venice() and csere_be() and k in VENICE_CSERE
            and bridge_modell(VENICE_CSERE[k]).lower() == (valodi or "").strip().lower())


def glm53_nev(alap: str = "GLM-5.3") -> str:
    """A GLM-5.3 helyén VALÓBAN válaszoló modell kiírható neve (felület, prompt, export): csere idején az Ergo."""
    return "Amazon Ergo 1.0" if venice() and csere_be() else alap


def _ergo_gondolkodas(b: dict) -> None:
    """Az Ergo legalább közepes gondolkodással megy (a kikapcsolás és a „low” is „medium” lesz)."""
    vp = dict(b.get("venice_parameters") or {})
    vp.pop("disable_thinking", None)
    b["venice_parameters"] = vp
    if str(b.get("reasoning_effort") or "").lower() not in ("medium", "high", "xhigh", "max"):
        b["reasoning_effort"] = ERGO_MIN_GONDOLKODAS


def bridge_modell(venice_nev: str) -> str:
    """Venice-név → a Bridge-azonosító (a `VENICE_MODELLEK` fordítottja, az első találat). Ismeretlennél önmaga."""
    v = (venice_nev or "").strip()
    for sf, ven in VENICE_MODELLEK.items():
        if ven == v.lower():
            return _EREDETI_ALAK.get(sf, sf)
    return v


#: A Bridge-azonosítók eredeti (nagybetűs) alakja — a `bridge_modell` ezt adja vissza.
_EREDETI_ALAK = {
    "moonshotai/kimi-k3.1-pro": "moonshotai/Kimi-K3.1-Pro",
    "moonshotai/kimi-k3": "moonshotai/Kimi-K3",
    "deepseek-ai/deepseek-v4-pro-0813": "deepseek-ai/DeepSeek-V4-Pro-0813",
    "deepseek-ai/deepseek-v4-pro": "deepseek-ai/DeepSeek-V4-Pro",
    "deepseek-ai/deepseek-v4.1-flash": "deepseek-ai/DeepSeek-V4.1-Flash",
    "deepseek-ai/deepseek-v4.1-flash-1017": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    "deepseek-ai/deepseek-v4-flash": "deepseek-ai/DeepSeek-V4-Flash",
    "deepseek-ai/deepseek-v4-flash-0731": "deepseek-ai/DeepSeek-V4-Flash-0731",
    "deepseek-ai/deepseek-v3.2": "deepseek-ai/DeepSeek-V3.2",
    "zai-org/glm-5.3": "zai-org/GLM-5.3",
    "zai-org/glm-5.3-flash": "zai-org/GLM-5.3-Flash",
    "zai-org/glm-5.2": "zai-org/GLM-5.2",
    "zai-org/glm-5.1": "zai-org/GLM-5.1",
    "zai-org/glm-5": "zai-org/GLM-5",
    "amazon/ergo-1.0": "amazon/Ergo-1.0",
    "baai/bge-m3": "BAAI/bge-m3",
    "qwen/qwen3-embedding-8b": "Qwen/Qwen3-Embedding-8B",
    "qwen/qwen3-embedding-0.6b": "Qwen/Qwen3-Embedding-0.6B",
}


# ══ KÉRÉS ÉS VÁLASZ ═════════════════════════════════════════════════════════════════════════════════════

def _gondolat_ki(body: dict) -> bool:
    """Kéri-e a SiliconFlow-alakú kérés a gondolkodás kikapcsolását."""
    t = body.get("thinking")
    if isinstance(t, dict) and str(t.get("type") or "").lower() == "disabled":
        return True
    if body.get("enable_thinking") is False:
        return True
    tb = body.get("thinking_budget")
    if isinstance(tb, (int, float)) and not isinstance(tb, bool) and tb <= _KICSI_GONDOLAT_KERET:
        return True
    ctk = body.get("chat_template_kwargs")
    return isinstance(ctk, dict) and ctk.get("enable_thinking") is False


def keres(body: dict) -> dict:
    """A kérés az aktív szolgáltató nyelvén. SiliconFlow-módban VÁLTOZATLAN (ugyanaz az objektum); Venice-módban egy
    új dict (a hívóé érintetlen): modellnév, gondolkodás-kapcsoló, a Venice rendszerszövege ki."""
    if not venice() or not isinstance(body, dict):
        return body
    b = dict(body)
    if b.get("model"):
        b["model"] = venice_modell(str(b["model"]))
    ki = _gondolat_ki(b)
    for k in _GONDOLAT_MEZOK:
        b.pop(k, None)
    vp = dict(b.get("venice_parameters") or {})
    vp.setdefault("include_venice_system_prompt", False)
    if ki:
        vp["disable_thinking"] = True
        b.pop("reasoning_effort", None)     # a kikapcsolt gondolkodás mellé nem kell (és nem is hat)
    if "input" in b and "messages" not in b:
        return {k: v for k, v in b.items() if k != "venice_parameters"}   # beágyazás: a Venice-paraméter ott nem kell
    b["venice_parameters"] = vp
    if b.get("model") == ERGO:
        _ergo_gondolkodas(b)
    try:        # 12-02: `prompt_cache_key` — az azonos előtag ugyanahhoz a kiszolgálóhoz megy (venice_koltseg.py)
        import venice_koltseg
        b = venice_koltseg.keres_kiegeszit(b)
    except Exception:  # noqa: BLE001 — a horog hibája nem állíthatja meg a hívást
        pass
    return b


def valasz(data, kert: str = ""):
    """A válasz a Bridge nyelvén (helyben módosít, és vissza is adja). SiliconFlow-módban érintetlen.

    Venice-módban: `szolgaltato=venice`, `venice_model` = a Venice-név, és a `model` vissza a KÉRT Bridge-azonosítóra,
    ha PONTOSAN az a modell válaszolt — különben a válaszoló Bridge-neve (helyettes: a hívó látja és kimondja)."""
    if not venice() or not isinstance(data, dict):
        return data
    vm = str(data.get("model") or "")
    data["szolgaltato"] = "venice"
    data["venice_model"] = vm
    if not vm or vm.lower() == (kert or "").lower():
        return data
    vissza = bridge_modell(vm)
    # csak az 1:1 megfelelés kapja vissza a kért nevet; a K2.7 → K3.1 és a Hy3 → V4.1 Flash a válaszolót mutatja
    data["model"] = kert if kert and vissza.lower() == kert.lower() else vissza
    return data


def koltes_usd(data) -> float | None:
    """A Venice által MONDOTT ár (`cost.usd`), ha van; különben None (a hívó becsül)."""
    c = (data or {}).get("cost") if isinstance(data, dict) else None
    if isinstance(c, dict) and isinstance(c.get("usd"), (int, float)):
        return float(c["usd"])
    return None


def ar(modell: str) -> tuple[float, float] | None:
    """Venice-módban a modell becsült ára (bemenet, kimenet USD/M), ha ismert; különben None."""
    if not venice():
        return None
    return VENICE_ARAK.get(venice_modell(modell))


def hibakod(status: int, szoveg: str) -> str | None:
    """A Venice-hibák közül az, amit a SiliconFlow-osztályozó nem ismer: 404 „Specified model not found” →
    `model_missing` (modellt váltani segít, ugyanazt újrahívni nem). Egyébként None (a régi osztályozás dönt)."""
    low = (szoveg or "").lower()
    if status == 404 and ("model not found" in low or "specified model" in low):
        return "model_missing"
    return None


def jelentes() -> dict:
    """A `/api/status` blokkja — kulcs nélkül, csak tény."""
    d = {"szolgaltato": nev(), "alap_url": alap_url(), "kulcs_megvan": bool(kulcs()),
         "helyettesek": dict(VENICE_HELYETTES) if venice() else {},
         "csere": dict(VENICE_CSERE) if venice() and csere_be() else {}}
    if venice():
        try:    # 12-02: a mai Venice-költés célcsaládonként, cache-aránnyal (venice_koltseg.py)
            import venice_koltseg
            d["koltes_ma"] = venice_koltseg.osszesito()
        except Exception:  # noqa: BLE001
            pass
    return d
