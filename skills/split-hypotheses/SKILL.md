---
name: split-hypotheses
argument-hint: "[symptom or repeated failure]"
user_invocable: true
description: Break a debugging loop when two causes fit the symptom or the last attempted fix produced no new evidence.
---

# Make the explanations disagree

1. Write the symptom as one observation. Give two causes that imply different repairs. If a repeated attempt shares an assumption with the previous one, challenge that assumption.
2. Choose the cheapest safe observation whose result would send you to different next actions. Predict each result before checking. If both predictions match, move the observation to another boundary.
3. Run the check on the actual failing path. Follow the supported branch. If neither prediction fits, inspect the setup or revise the explanations. If you cannot run it, give the exact probe and leave the cause open.

**Example.** A single click creates two rows. Either the client sent twice or one request caused two writes. In a disposable fixture, count requests at service entry and writes for the same click. Two requests point upstream. One request with two writes points downstream. One request and one write call for checking how rows are displayed. Avoid replaying a real side effect.
