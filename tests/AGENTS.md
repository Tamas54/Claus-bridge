# tests/ — a tesztsor

A tesztsor a `tests/` mappa (a `pytest.ini` `testpaths`-a), hálózat, éles adatbázis és éles kulcs nélkül. A modell
helyén hamis kapu (a `tests/test_karcsu.py` `kor` fixture-je a Feldwebel kör mintája).

## Futtatás

- Saját tesztek: `~/Claus/claus-bridge-mcp/.venv/bin/python -m pytest tests/<fájl> -q` a repó gyökeréből.
- A TELJES sor egyszer, a végén, közös zár alatt (egy gépen több ügynök dolgozik):
  `flock ~/.cache/claus-heavy.lock nice -n 10 ~/Claus/claus-bridge-mcp/.venv/bin/python -m pytest -q -x -p no:cacheprovider`

## Invariánsok

- **A teszt nem ír éles vagy repó-adatbázist, nem hív hálózatot, nem lát éles kulcsot** (`conftest.py`: a
  `BRIDGE_DB_PATH` eldobható fájlra, a hálózat-őr, a kulcsok törlése minden teszt előtt). Hálózatot igénylő teszt
  `@pytest.mark.network`, a valódi DNS `@pytest.mark.ssrf_valodi`. — *Eset:* 08-29, `bfdbb2e`: a tesztsor minden
  futáskor a repó `bridge.db`-jét írta (md5 589ffc19 → 635cc296), és a begyűjtés `load_dotenv`-vel betöltötte az éles
  SF/OpenAI/Twitter kulcsokat.
- **A kilépési kód nem nyelődik el**: `pytest | tail` helyett a kód ellenőrzése (vagy `set -o pipefail`). — *Eset:*
  08-31, `492c6fb`: 10 bukó teszttel élesedett egy javítás; 12-01, `cb12bf3`: újra bukó teszttel ment ki egy commit.
- **A `server.py` importja nem indít cron-szálat** (`BRIDGE_CRON=0` a conftestben). — *Eset:* 11-29, `1dec5d5`:
  időzítésfüggő bukás a `test_kozles_figyelo`-ban a valódi cron-szál miatt.
- **Rögzített idő mindkét oldalon** (a tesztben és a kódban ugyanaz a „most”). — *Eset:* 12-01, `2325a0f`: a
  keret-teszt a valódi hónapot és a rögzített MOST-ot keverte, és 12-01 éjfélkor elbukott.
- **A gépi jel ASCII** (a json.dumps ne veszítse el). — *Eset:* 11-29, `25791fa`: az ékezetes `SZEMELYES_JEL` a
  json.dumps-on elveszett; a teszt fogta meg.
- **Új tár tesztje memória-tárral, a Postgres-ág eldobható DSN-nel** (`*_TESZT_DSN`, különben `skip`, kimondva). —
  *Eset:* 11-29, `ffb9dc2`: a csak memóriában élő küldés-jel deploy után újra kiküldött — a PG-ág tesztje fogja.
- **Az elvárás a forrásból jön, nem beégetett listából.** — *Eset:* 08-29, `b183f29`: a `test_delphoi_en_nowcast`
  beégetett listát használt, egy fájl az egész gyűjtést megállította.
- **A prompt-felület pillanatképe** (`tests/fixtures/prompt_felulet/`) csak a `prompt_felulet.py rogzit`-tel változik,
  a kóddal együtt commitolva. — *Eset:* 12-01, `622e81c`: 119 ezer tokenes prompt (web-Claus #3153).

## Tiltott tesztalakok

A teszt, ami élő kulccsal megy át; ami a hálózat- vagy DB-őrt kikapcsolja; ami egy meglévő ellenőrzést gyengít, hogy
a kód átmenjen (a Faber alkotmányának 5. pontja mindenkire áll).
