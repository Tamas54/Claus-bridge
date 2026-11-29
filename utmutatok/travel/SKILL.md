---
name: travel
description: Compare air fares, hotels and transport; prepare trips; manage existing reservations and travel claims. Use for itineraries, award travel, check-in and fare watches. Use calendar for ordinary meetings.
kulcsszavak: !repulojegy, !vonatjegy, !beszallokartya, !szallasfoglal, utazas, utazni, repter, szalloda, nyaral
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Travel

Start with dates, traveller count, departure and arrival places, budget and hard constraints. Use local time for each leg. Keep airport codes, terminals and overnight arrivals explicit. Read existing reservations before proposing changes; booking confirmations come from `gmail_search`.

## Finding options

Search with `web_search` and read the carrier, airport or hotel pages with `web_fetch` (JS-rendered pages: `web_scrape`). Put nearby airports and the other dates or legs the Kommandant would consider into the search. Assume what is missing (one adult, economy, the Kommandant's home airport) and say what you assumed. If a search finds nothing, try nearby larger airports or other dates. State whether a price is per person or for all travellers, and whether bags and seat fees are included. Read fare rules, bags and seats on the airline's own site.

Present up to five options as plain text, your pick first, with the source link. Keep the reasoning to two or three short lines: why the pick wins, and the caveats that matter, such as separate tickets, self-transfers, overnight layovers or prices that are only estimates.

## Comparing options

Compare bookable options with the same fare conditions. Include baggage, seat fees, transfers, resort fees and other mandatory costs. A low fare can require a different airport, a long connection or separate tickets. Flag self-transfers, border crossings and overnight connections. Check connection requirements with the carrier or airport.

For points, show points and cash together. Check award availability before treating an award chart as an offer. Do not transfer points on the basis of an unconfirmed seat. Transfers can be irreversible.

Check hotel room type, occupancy, bed type, check-in limits, location and cancellation terms. A hotel name can refer to several properties. Match the address and dates. Check whether the quoted price is per night or for the full stay.

Build the itinerary from confirmed reservations and clearly marked proposals. Include the time zone, booking reference, important cutoff and source link for each commitment. For a booked-trip overview, show the reservation as recorded. Check for disruptions, changes or check-in deadlines when requested; do not imply a status check from the booking alone. Leave time for travel between places; do not fill every free hour. A fare watch is an `ugynok` with a schedule and an end date; starting it needs the Kommandant's yes.

A request to research travel or prepare an itinerary is not a request to book. A booking is an outward step: the trust gate and the Kommandant's explicit yes decide; the plan is not approval. Book online with `bongeszo`, and sign in only with `belepes`. The Bridge has no payment tool; payment is the Kommandant's step. Read the final itinerary, traveller details, total and fare rules before the booking step. Completion needs the issued ticket or reservation reference. Keep payment, reservation and ticket issue as separate states. The Bridge has no phone-call tool; use online paths or prepare the call details for the Kommandant.

For cancellations, disruptions, check-in or travel claims, read [references/existing-bookings.md](references/existing-bookings.md).
