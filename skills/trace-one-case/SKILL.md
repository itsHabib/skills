---
name: trace-one-case
argument-hint: "[failing input or action]"
user_invocable: true
description: Locate a defect in unfamiliar code when several layers might own it. Follow one failing input and a nearby working example through the real caller.
---

# Find the first wrong value

1. Start at the user-visible action or public call. Find the closest working path in this version of the project. Prefer an existing fixture that differs in just one meaningful fact.
2. Carry the same example through the caller, transformation and consumer. At each relevant boundary compare the actual value, type, unit or identity with what that consumer requires. Record a file and symbol or a trace observation. Mark unobserved steps as unknown.
3. Locate the last correct value and the first wrong one. If the gap is large, observe a point between them. If both paths look identical, check which implementation and defaults actually ran.
4. Reuse the working pattern only where its assumptions match. Verify the repair through the original action and the neighbor. If execution is unavailable, give the next observation that would confirm the location.

**Example.** The list page sends a page size of 25 correctly. Export shows 25 but sends the default 100. The request builder receives `"25"` from export and `25` from the list. Check how the builder handles strings before changing the server's default.
