---
name: software-and-websites
description: Build or repair software, scripts and websites through the Faber on the Kommandant's machine. Use for prototypes, bug diagnosis, small integrations and source changes. Use data-and-spreadsheets for data-only transformations.
kulcsszavak: !szkript, !programhiba, kodot, programoz, prototipus, hibajavit, deploy, honlapot
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Software and websites

The code work belongs to the Faber (`faber`): it works on the Kommandant's machine, tests, and asks for approval on Telegram. Pass the Faber the Kommandant's request in his own words, the repository and the observed failure. Inspect the project instructions, source layout, existing changes and available commands before proposing edits.

Define the smallest observable result that meets the request. For a bug, reproduce the actual failure before choosing a fix. Read error output and relevant code. A browser crash, network failure and authorization failure require different evidence.

Use existing libraries, native features and code already written in the Kommandant's own repositories before adding code. Change only the necessary files and preserve unrelated work. Read current official documentation for an unfamiliar or changed API. Do not paste provider secrets into source, client configuration or commands. New storage (table, cache, queue, log) goes to Postgres; the house rule excludes SQLite-based solutions.

For web work, verify the requested path on the live page (`web_scrape`, or `bongeszo` for a clickable flow). Inspect errors, empty states, keyboard access and the relevant screen size. A successful build does not prove that the Kommandant can complete the task. Use the Kommandant's chosen design and content rather than a generic template that changes the product.

Run focused checks with synthetic data and isolated resources. Do not use real recipients, the Kommandant's accounts or a live model as a test fixture. Check a migration on a disposable database; do not reset a normal database.

Return changed files, the verified result and remaining limits. Keep prototype, preview and production states distinct. Do not push, merge, publish or deploy without the Kommandant's explicit yes for the current task. If a live operation has an unknown result, inspect it and report uncertainty instead of running it again.
