---
name: contract-lock-lite
argument-hint: "[behavior and boundary case]"
user_invocable: true
description: Set acceptance examples before editing when the same assistant could change both an implementation and its tests. Use for behavior with an authoritative rule.
---

# Fix the expectation first

1. Find the rule in the request, a consumer contract or an approved example. State the legal inputs and exact observable outcome. Surface contradictions before choosing a disputed boundary.
2. Write a normal case and the closest boundary case by hand. Give a plausible wrong implementation's output on one of them. Check that the assertion actually rejects that value for the intended reason. A setup crash proves nothing.
3. Keep the rule, examples and check unchanged during the repair. When an independent owner is available, have them retain the original and run a fresh case. In a single session, keep the initial table visible and call this a self-check.
4. Run the original checks on the candidate. If the rule itself appears wrong, show the smallest conflict and its source. Resolve it separately and recheck both versions under any corrected rule.

**Example.** Adjacent bookings are allowed. If a room is booked from 9 to 10, a 9 to 11 request conflicts and a 10 to 11 request is free. A check that merely requires a Boolean accepts a bug that treats 10 as still booked. Assert the exact decisions.

This lightweight procedure cannot enforce independence or detect tampering. Use an existing independently controlled verifier when one is required.
