<!-- Forrás: thesysdev/openui (fork: Tamas54/openui) @ 32062d6 (MIT) — az OpenUI-átvétel naplója (12-02). -->
# OpenUI → a kabin generatív felülete — átvételi napló (2026-12-02)

| Forrás (openui @ 32062d6) | Hová | Mi változott |
|---|---|---|
| `packages/lang-core/src` (parser, runtime) | `static/app/openui/openui-lang.min.js` (build) | változatlan kód; telemetria csonk, karcsú zod |
| `packages/react-ui/src/genui-lib/*` (Card, CardHeader, TextContent, Callout, Table/Col, Charts, Form, Input, TextArea, Select, Button(s), ListBlock) | `scripts/openui/konyvtar.mjs` | a sémák és leírások rövidítve; kép, ikon, Modal, Tabs, Carousel, EditableTable, DatePicker, Slider, Checkbox/Radio/Switch, Chips, OptionCards, kártyablokkok kimaradtak; új: CompareTable, Timeline, Stat; a diagram címe és egysége a 3–4. argumentum |
| `lang-core` `library.prompt()` | `atvett/openui/prompt.txt` (build) | az Action- és a Hoisting-szakasz a mieinkre cserélve (külső URL-példa nálunk tilos; a kabin kész választ rajzol) |
| `spec/language.md` 1.1 + `lang-core/src/parser` | `openui_lang.py` | Python-port (lexer, utasítás-határ, precedencia, hoisting, pluck, beépített függvények, akciók); állapotkötés, Query/Mutation, folyamatos elemzés, szerkesztés nincs |
| `spec/fixtures/1.0` (grammar, entry, evaluation, errors és state egy része, library.json) | `atvett/openui/spec_fixtures/` | szó szerint; csak a porton átmenő esetek (a kimaradtak: @Set/Run, egyedi függvény, szerkesztés, validációs részletek) |
| `LICENSE` | `atvett/openui/LICENSE`, `static/app/openui/LICENSE` | szó szerint |

Felülírva a mi elveink miatt: a gomb nem hajt végre (esemény a bizalmi kapun át → javaslat); link csak saját útra vagy
jelölve kifelé; nincs kép/iframe/szkript; a válasz Telegram-változata szöveges tartalék (nincs nyers Lang).
