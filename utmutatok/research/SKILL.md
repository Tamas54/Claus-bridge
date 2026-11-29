---
name: research
description: Research current facts, compare options and find a useful shortlist with verified sources. Use for searches, recommendations and decisions with several constraints.
kulcsszavak: !rovidlista, kutatas, kutass, utananez, nezz utana, osszehasonlit, melyik a legjobb, forrasokkal, ajanlj
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Research

Start from the Kommandant's decision and hard constraints. Use known context; ask early, in the reply and with at most three numbered questions, for a missing fact that determines whether an option qualifies, such as the starting address for a travel-time limit. Do useful independent discovery while an unresolved fact remains, but never invent it.

Use the Bridge's own sources first where they cover the question: `echolot` and `echolot_query` (news), `makronom` (statistics, markets, company data), `lexonomics` (law and decisions), `medical` (drugs, medical literature), `foldgomb` (ships, aircraft, military situation, disasters). Use web search where they do not cover it.

Search with `web_search`, then open promising source pages with `web_fetch` (JS-rendered pages: `web_scrape`; many pages or structured extraction: `engine`). A snippet or search-result link is a lead, not proof. Verify each recommended option on its actual page, including identity, current availability and every hard constraint. Exclude expired, nonexistent and duplicate options. Separate a verified match from a near match or a detail the source does not establish.

When initial results are weak, vary the query, inspect further result pages and use another independent source. One portal page or a handful of details is not enough to conclude that only one option exists. Prefer a few strong options, usually three to five unless the Kommandant gives a count. Stop once that shortlist supports a useful decision; do not exhaust thousands of listings for its own sake. If additional targeted searches still produce too few matches, return the verified subset and identify the limiting constraint without relaxing it silently.

For distance or travel-time requirements, inspect an actual route from the stated origin using the requested mode. Check day or departure time when it could change whether an option qualifies; label the condition or ask if it determines the choice. Straight-line distance and a nearby town are not driving-time evidence. If a route cannot be checked, say travel time is unverified.

Deliver the useful result concisely, as plain text with the source link beside each option and the facts that make it fit. Include a material caveat where it affects that option. Do not claim an exhaustive search or verified condition without evidence. Keep search counts and routine process out of the answer, unless the Kommandant asks or named the search engine; then name the engine with its result count. Concise output must not mean shallow research.

Record a source URL, publication or update date, access date and the claim it supports. Prefer original documents, official specifications, datasets and firsthand reports. Use secondary sources to find original evidence. Several copies of one press release or post count as one source.

Distinguish a person's reported experience, a product claim, a requested capability and a demonstrated result. Promotional or referral-heavy posts can suggest tasks but cannot establish prevalence. Do not infer what most people do from search rank, likes or a selected forum sample.

For comparisons, use the same period, units and conditions. Check whether a price is current, whether a metric has a denominator and whether a percentage is relative or absolute. Preserve uncertainty that can change the decision. A missing source is not evidence that a claim is false. A gap is reported only as a checked gap: what was searched, where, and what did not come back.

A large research job can go to Kimi, DeepSeek and GLM with `ai_task`; content from the Kommandant's knowledge base does not go to them.

For a large corpus, survey or task database, read [references/corpus.md](references/corpus.md).
