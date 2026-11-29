---
name: events-and-leisure
description: Find and plan restaurants, tickets, activities, sports, streaming choices and group outings. Use for reservations, local events and leisure plans. Use travel for transport and lodging.
kulcsszavak: !asztalfoglal, etterem, koncert, szinhaz, belepo, kirandul, meccs, fesztival, programot
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Events and leisure

Resolve the place, date, group size, budget and required access or dietary conditions. Use the venue's local time. Match the exact venue, performance or session; repeated event names can refer to different dates or cities.

Search with `web_search` and open the venue or seller page with `web_fetch` (JS-rendered pages: `web_scrape`). Check current opening hours, availability and total cost. Include booking fees, deposits, minimum spend and cancellation terms. A search result or old social post does not prove that tickets or a table are available. Distinguish official sellers from resale offers.

For restaurants, check cuisine, location, seating type, party limits and allergy requirements. A reservation note does not prove that the kitchen can meet a medical dietary need. If a phone call is required, use an online alternative within the Kommandant's choices. The Bridge has no phone-call tool; prepare the call details for the Kommandant.

For tickets, preserve section, seat, quantity, age limits and entry conditions. Do not select a paid add-on or a different performance to bypass unavailability. A waiting list is not a reservation. A ticket watch is an `ugynok` with a schedule and a defined end date; starting it needs the Kommandant's yes.

Present a shortlist as plain text: name, time, total cost, the condition that matters, and the source link.

For entertainment choices, check the Kommandant's country and selected services. A title can be included, rental-only, unavailable or a different edition. For sports or fantasy tools, distinguish a recommendation from a roster change; check the league's lock time before proposing one.

A request to find options or prepare a plan is not a request to book. A booking, purchase, submission or message is an outward step: the trust gate and the Kommandant's explicit yes decide; the plan is not approval. Book online with `bongeszo`, and sign in only with `belepes` (the saved sign-in from the vault). The Bridge has no payment tool; payment is the Kommandant's step.

After an approved booking, check the reference, date, guest count, seats and payment state. Propose a calendar entry with `calendar_create` only within the request (see the `calendar` guide). Return a feasible plan with confirmed and proposed items clearly identified.
