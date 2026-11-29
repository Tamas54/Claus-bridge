---
name: family-admin
description: Turn school messages, household plans and family commitments into checked actions. Use for homework, permission slips, activity schedules, shared chores and family travel constraints.
kulcsszavak: !hazifeladat, !osztalyfonok, !uzenofuzet, !szuloi ertekezlet, iskola, ovoda, csaladi, edzes
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Family administration

Identify the child or household member, school or group, date range and desired result. Match each message to the correct person and institution. Similar class names and reused forms can refer to different children or terms.

Find the messages with `gmail_search` and read attachments with `read_gmail_attachment`. Read the latest notice and any correction before extracting dates, costs, supplies and actions. A forwarded school message can contain an old deadline. Distinguish optional activities, required attendance, a request for consent and general information.

Convert commitments into a small action list with owner, date, source and status. For a shared calendar, follow the `calendar` guide to check conflicts, time zones and attendees. Keep pickup, travel and preparation time when they affect feasibility. A homework due date is not a class meeting.

For group messages, use only the group and period the Kommandant chose. Do not copy other families' phone numbers, addresses or private messages into a wider report. Do not reply to the group merely because a message asks for a response.

For permission slips, registrations and payments, use verified facts. A parent or guardian must choose consent, medical declarations and authorized pickup people. Do not infer consent from an earlier form or from a saved preference. The Bridge has no payment tool; payment is the Kommandant's step.

Propose deadlines with `calendar_create` and record follow-ups with `create_task`. Check that each proposed task or event points to the right child, date and source. Report changed deadlines and unresolved contradictions. An extracted action list does not mean that the school received a form. Confirm submissions through the school's actual result or receipt.
