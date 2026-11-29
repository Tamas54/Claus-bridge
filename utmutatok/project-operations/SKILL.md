---
name: project-operations
description: Turn project sources into checked tasks, status reports and delivery plans. Use for meeting actions, issue routing, risks, onboarding checklists and project follow-up.
kulcsszavak: !projektterv, !projektstatusz, !statuszjelent, !merfoldko, teendolista, feladatlista, utemterv, hataridok
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (-0.222, a mérce +0.020))
meres: 2026-11-29, A=0.8889, B=0.6667, olvasta 3/3
---

# Project operations

Identify the project, source systems, reporting period and intended decision. Read the current tasks (`list_tasks`) and latest source records (`gmail_search`, `search_memory`, `tudasbazis`). A chat mention can be a proposal rather than assigned work. A closed issue can still have an unresolved dependency.

Use stable source IDs to connect tasks, documents and communication. Before creating a task with `create_task`, check whether the action already exists. Keep source links and the reason for the action. Similar titles are not a reliable duplicate test.

Separate committed work, proposed work, blocked work and completed work. An owner's estimate is not a deadline agreed by the team. Do not assign owners or dates from a guess. Ask the Kommandant only where the missing decision prevents progress, at most three numbered questions in the reply.

For a plan, check dependencies and actual capacity. Identify the next useful milestone and the evidence required to complete it. Do not call a percentage complete merely because the same percentage of subtasks closed; their scope can differ.

For a status report, compare with the previous snapshot. Explain changed scope, deadlines and blockers. Link evidence for reported completion. Keep the report short enough to support a decision. For follow-up drafts, check for a newer reply before chasing an overdue item.

After approved task changes, read the tasks again and check project, status and date. Report what changed and what remains proposed. Creating a checklist does not complete onboarding. A recurring status report is an `ugynok` with a real schedule, a clear source scope and a useful output condition; starting it needs the Kommandant's yes.
