---
name: learn-from-a-fix
argument-hint: "[verified fix to reuse]"
user_invocable: true
description: Turn a verified solution to a recurring engineering problem into a short reusable technique. Use when a user wants to reuse a fix across tasks.
---

# Teach the next attempt

1. Start with the last failed attempt and the first verified success. Identify the observation that changed the decision. If multiple changes landed together, isolate the relevant one or mark the explanation tentative.
2. Write five lines using synthetic data. Name the symptom, the move, a working example, a tempting near miss and the check that separates them. Include the condition under which the move stops working.
3. Try a different case where copying the original patch fails. Keep its expected answer out of the instructions for the attempt. If the check fails, narrow the technique. Mark untried transfer as unverified.
4. Return the draft in the current conversation unless saving it was requested. Keep internal paths, identifiers and data out of reusable examples.

**Example**

> - Symptom — Second-page search results skip rows when scores tie.
> - Move — For a stable dataset, order by score and a unique ID, and carry both in the cursor.
> - Works — Page size two returns tied IDs 1, 2 and then 3.
> - Near miss — Sorting by ID too, but filtering the next page by score alone, loses 3.
> - Check — Concatenating the pages must reproduce the full ordered ID sequence exactly once.

Try equal timestamps in an activity feed with descending order and a different page size.
