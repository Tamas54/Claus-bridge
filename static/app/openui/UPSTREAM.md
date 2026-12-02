<!-- Forrás: thesysdev/openui (fork: Tamas54/openui) @ 32062d6 (MIT) — a kabin böngésző-bundle-jének eredete és építése. -->
# OpenUI Lang a kabinban — eredet

| | |
|---|---|
| Repó | https://github.com/Tamas54/openui (a Kommandant forkja; felsőbb: https://github.com/thesysdev/openui) |
| Commit | `32062d69950eed7cbd2503781342fba5f7b66976` (2026-12-02, `main`) |
| Csomag | `@openuidev/lang-core` 1.2.0 (`packages/lang-core/src`) — elemző, kiértékelő, prompt-generátor |
| Licenc | MIT (a repó gyökerének LICENSE-e, itt: `LICENSE`; a `lang-core`, `react-lang`, `react-ui`, `browser-bundle` package.json-ja is MIT) |
| Fájl | `openui-lang.min.js` — ESM, 163813 bájt (gzip -9: 45489 bájt), sha256 `360ba97ad1013d61…` |

## Mi van benne és mi nincs
- BENNE: a lang-core elemzője (`createParser`), kiértékelője (`evaluateRoot`, `createStore`), és a kabin
  komponenskönyvtárának JSON-sémája (`scripts/openui/konyvtar.mjs`-ből, build-időben).
- NINCS BENNE: React, a felsőbb `react-ui` komponensek és a `browser-bundle` (az IIFE React 19 + react-ui; a rajzolás
  nálunk a vanilla `static/app/openui.js`). A lang-core telemetriája (opt-in PostHog) üres csonkra cserélve
  (`scripts/openui/stub/telemetry.js`). A zod nyelvi fájljai (locales) és a JSON-sémából olvasás kimaradt
  (`scripts/openui/stub/zod-v4.js`; mérve 357 kB → 164 kB).

## Építés (a gépen; a Railway csak Pythont épít)
```
git clone --filter=blob:none https://github.com/Tamas54/openui ~/Claus/refs/openui && git -C ~/Claus/refs/openui checkout 32062d69950eed7cbd2503781342fba5f7b66976
mkdir -p ~/.cache/openui-build && cd ~/.cache/openui-build && npm init -y && npm install esbuild@0.25.12 zod@4.4.3
cd <repó> && node scripts/openui/build.mjs      # node 18+
```
A build ugyanabból a könyvtárból írja: ezt a bundle-t, `atvett/openui/konyvtar.json`-t (a Python-oldal sémája) és
`atvett/openui/prompt.txt`-t (a modell útmutatója, a felsőbb `library.prompt()`-tal). A teszt (tests/test_openui.py)
őrzi, hogy a három egy forrásból van.
