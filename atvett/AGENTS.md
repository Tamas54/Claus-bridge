# atvett/ — más nyílt projektekből átvett kód (OpenJarvis, Calling Agent Toolkit, Hermes Agent)

Az átvett kód alkatrész: a Bridge-hez a repó gyökerében álló illesztő modul köti (pl. `padlo.py`, `fenyegetes.py`,
`csatornak.py`, `adattar.py`). Ahol az átvett megoldás a mi alapelvünkkel ütközik, a miénk nyer, és az átvételi napló
kimondja, mit írtunk felül és miért (`AGENTS.md`, „A mi alapelveink”).

## Invariánsok

- **Minden átvett vagy átalakított fájl első sora a forrás**: `# Forrás: <projekt> <eredeti útvonal> @ <commit> (<licenc>)
  — <mi változott>` (.md-nél HTML-komment). A licenc (`LICENSE`) és a rögzített commit (`UPSTREAM`) a csomag
  mappájában; az átvétel fájlonként a csomag naplójában (`hermes_agent/atvetel/<csomag>.md`). — *Eset:* 12-02, web-Claus
  #3382: az MIT feltétele a szerzői sor és a licenc megtartása.
- **Csak MIT és Apache-2.0, a Kommandant tiltólistája nélkül**: a Hermesből nem jön `optional-skills/security/godmode`,
  `mlops/obliteratus`, `security/sherlock`, `security/web-pentest`, `research/scrapling`, és Apache-2.0 sem a Hermes
  fájából. — *Eset:* 12-02, web-Claus #3382 0. és 7. pont.
- **A tiszta logika szó szerint** (minták, promptok, őrök, katalógusok — és ahol értelmes, a tesztjeik is: pl.
  `tests/test_hermes_threat_patterns.py`); a környezetfüggő rész (SQLite, fájlrendszeres otthon, gateway, CLI) a mi
  rétegünkre cserélve: Postgres a `pgtar`-on át, modell az `llm_kapu`-n át (személyes tartalomnál csak Claude). —
  *Eset:* 11-29: az OpenJarvis tárolói (SQLite) kimaradtak, a tárolás az `adattar.py`-ban Postgresen (`atvett/__init__.py`).
- **A forrás-repót nem húzzuk be egészben, és nem követjük a mozgó main-t**: rögzített commit, frissítés egy
  másolással. — *Eset:* 12-02, web-Claus #3382: a Hermes ~29 ezer fájl, naponta változik.
