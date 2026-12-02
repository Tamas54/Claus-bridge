<!-- HÁZI SZABÁLY — kézzel írt, NE töröld (a claude-mem blokk alatta gépi) -->
## ⛔ HÁZI SZABÁLY: NINCS SQLite-alapú megoldás — ÁLTALÁNOS (Kommandant, 2026-09-24)

A Kommandantnak **SQLite-alapú megoldást NEM ajánlunk — SEHOL, SEMMILYEN projektben**
(Echolot, Bridge/Claus, motor, trading, Heimkino, új projekt, prototípus, „csak gyorsan").
Adattárolásra **Postgres** az alap. Indok: a SQLite-ra építés másfél hónap tűzoltás volt
(lock-viharok, WAL-spirál, FTS-árnyéktábla, kényszerű PG-költözés).
Új tárolás, tábla, cache, queue, napló → Postgresre tervezd és úgy is kommunikáld;
meglévő kódban a közös rétegen át (pl. Echolot: `core.db` / PG-kapu), nyers `sqlite3` nélkül.

## Fejlesztői rend: AGENTS.md (2026-12-02)

A repó szabályai, a Kommandant alapelvei (SIABOT) és az invariánsok a valós hibával, amit őriznek: a gyökér
`AGENTS.md` (elosztó) és a területek saját `AGENTS.md`-je (`feldwebel/`, `faber_felho/`, `plugins/`, `tests/`,
`atvett/`). Mielőtt egy területen dolgozol, olvasd el az ottanit.

@AGENTS.md
