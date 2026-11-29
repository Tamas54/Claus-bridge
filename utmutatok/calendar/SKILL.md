---
name: calendar
description: Plan a day, find shared free time, propose meetings and fix calendar conflicts. Use for invitations, recurring events, deadlines and scheduling across time zones. Use travel for reservations.
kulcsszavak: atutemez, utkozes, meghivo, ismetlodo, talalkoz, szabad idopont, idozona
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (-0.067, a mérce +0.020))
meres: 2026-11-29, A=0.9333, B=0.8667, olvasta 3/3
---

# Calendar

Resolve the calendar, participants, duration and relevant time zones. Treat a date without a time zone as incomplete when the zone can change the result. Read entries with `calendar_poll`, including all-day events, declined invitations and travel buffers where relevant. Use each entry's response and availability status to determine whether it blocks time; a declined invitation is not a commitment.

Free time requires a check of availability, not only a list of events. Distinguish tentative, busy and free entries. Calculate durations, gaps and proposed moves exactly. Two time ranges overlap only when each starts before the other ends. An end equal to the next start is not a conflict. Check travel or preparation buffers separately when the task or records require them. Verify every proposed alternative, including a moved event, against the full relevant window before offering it. Do not disclose another person's event details to explain that they are unavailable. Offer a small set of feasible times that satisfy working hours and the Kommandant's constraints.

A new event is proposed with `calendar_create`. The call writes nothing: the event enters the calendar only after the Kommandant says yes. Say in the reply what you would enter, and ask. For a deadline found in a letter, attachment or message, propose an all-day event on the deadline day, the summary "⏰ Határidő: <what>", the source in the description (which document, from when the period counts) and `reminder_minutes=[3780, 900]`. If the date is uncertain, for example the delivery day is missing, do not invent it: say so and ask.

The Bridge has no tool to move, change or delete an existing event. For a change, identify the exact event by organizer, participants and date, and give the Kommandant the precise change. A copied invitation can belong to another calendar. Changing a guest's local copy does not necessarily change the organizer's event.

Know whether a change affects one occurrence, following occurrences or the whole series. Across daylight-saving changes, retain the intended local time and named time zone rather than a fixed UTC offset.

An event with attendees sends invitations or updates. That is an outward step: the trust gate and the Kommandant's explicit yes decide. Check the final guest list, conferencing link, location, reminders and visibility. Do not add attendees to a private planning block.

After the Kommandant approves, read the calendar again with `calendar_poll`. Check start, end, time zone, recurrence and attendees. Report the actual state. A proposal is not an entry. For a plan-only request, provide the plan without a calendar proposal. A new Bridge task goes with `create_task`; open tasks come from `list_tasks`.

For a recurring series change, read [references/recurrence.md](references/recurrence.md).
