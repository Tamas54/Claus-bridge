---
name: home-services
description: Find and compare repair, cleaning, moving, vehicle and household service providers. Use for local quotes, repair appointments, maintenance and vendor follow-up. Use shopping for parts and products.
kulcsszavak: !vizszerel, !villanyszerel, !autoszerviz, szerelo, felujit, koltoz, takarit, arajanlat
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Home services

Write a precise scope from the Kommandant's facts: problem, property or item, location, access limits, timing and budget. Use photos or model numbers already supplied. Do not invent measurements or diagnose a hidden fault from one symptom.

Find providers that serve the actual area and task (`web_search`, `web_fetch`). Check current availability and provider identity; company registry data comes from `makronom`. For regulated work, check the applicable official licence register. Reviews help compare service; they do not prove a licence, insurance or a quote.

Make quotes comparable. Separate labour, parts, callout fee, minimum charge, tax, disposal, travel and possible extra work. Check whether a figure is fixed, estimated or only a starting price. A free estimate can still require a paid visit. Keep the full committed cost within the Kommandant's budget. If a quote or required fee exceeds it, find an option within the limit or ask before committing above it.

Prepare one consistent request for quotes. Contact providers only within the current request; an e-mail goes with `send_email` after the Kommandant confirms the draft. Share the minimum location and contact details needed; an exact home address is not needed for every first comparison. Do not let a provider expand the work beyond the Kommandant's scope.

Finding providers or requesting quotes is not a request to book. A booking is an outward step: the trust gate and the Kommandant's explicit yes decide; the plan is not approval. The Bridge has no payment tool; payment is the Kommandant's step. Confirm access arrangements, cancellation terms and who will attend. A request sent to a provider is not a confirmed appointment. The Bridge has no phone-call tool; use online booking through `bongeszo` or prepare the call details for the Kommandant.

For a provider search or quote comparison, return checked providers, comparable costs and open questions. For an approved booking, record the chosen provider, agreed scope, total or estimate and appointment reference. After service, compare the invoice with the agreement and flag extras. A deposit is not proof of completed work. Do not describe unsafe repair steps when the task needs a qualified provider.
