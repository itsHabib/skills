---
name: tiny-oracle
argument-hint: "[algorithm and input bounds]"
user_invocable: true
description: Check a fast or complicated algorithm by comparing it with a simple independent calculation on small inputs.
---

# Write the slow answer

1. Specify what must match. If several outputs are legal, check feasibility and the requested objective. Compare exact outputs only when the contract fixes the tie rule.
2. Compute the answer for tiny inputs directly from the definition. Avoid sharing the candidate's key helper, pruning rule or data transformation. Check a hand-worked example and a plausible wrong result.
3. Enumerate a small bounded domain if cheap. Otherwise sample boundary cases and record the seed. Compare both implementations on identical legal inputs. Count the cases that ran and surface crashes separately.
4. On disagreement, remove items or reduce values while keeping the input legal and the disagreement reproducible. Check the smaller example by hand to learn which side is wrong. Save the replay. State the tested bounds even if everything agrees.

**Example.** A scheduler picks the most non-overlapping jobs on one machine. With up to eight jobs, try every subset and check each pair for overlap directly. Compare the best count with the fast result and verify its chosen jobs. Jobs can touch at their endpoints. Choosing the earliest start takes the job from 0 to 4. A better schedule fits two jobs, from 1 to 2 and from 2 to 3.
