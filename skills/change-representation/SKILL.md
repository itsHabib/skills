---
name: change-representation
argument-hint: "[cases that need different outcomes]"
user_invocable: true
description: Find a missing distinction when thresholds, extra branches or prompt changes keep moving a failure between cases.
---

# Can the current input express the right answer?

1. Take two valid cases that appear to need different outputs. Write down only the facts available at the exact decision point. Look for a pair that becomes identical after parsing, aggregation, caching or filtering.
2. If those facts are identical and no single answer satisfies both cases, no deterministic rule using only those facts can satisfy both. Find where the distinguishing information disappeared. If both cases allow the same answer, try that simpler solution first.
3. Preserve the smallest distinction available at decision time. If it cannot be observed, specify the missing input or a justified fallback. Never use a later outcome to choose an earlier action.
4. Replay the pair and a neighbor that should still get the same answer. If the facts already differ, test the decision rule before changing the data model.

**Example.** Importing event 7 twice from feed A should yield one entry. Importing event 7 from feeds A and B should yield two. Both histories look like `[7, 7]` once the feed is dropped. If IDs are unique within a feed, store `(feed, event_id)` before deduplication. Verify that a retry from A still collapses.
