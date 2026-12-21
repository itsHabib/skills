---
name: slice-ratchet
argument-hint: "[multi-step feature or refactor to execute in bounded slices]"
user_invocable: true
description: Cap each implementation pass to a small single-seam diff budget, verify green tests at each ratchet point, and compact working memory into a 20-line STATE.md handoff for fresh-context continuation.
---

# Ship green micro-slices and compact context at every ratchet

Reasoning accuracy degrades sharply as search noise, stack traces, and half-finished edits accumulate in one long session. Keep changes small enough to verify completely, lock each green checkpoint, and replace stale transcript history with a strict 20-line state summary.

## Protocol (with `scripts/ratchet.py`)

### 1. Enforce a single-seam diff budget and green test gate

Work on one seam at a time (default budget: `<= 120` changed lines across `<= 4` files). Before starting the next seam, run the ratchet check:

```sh
python3 <skill-dir>/scripts/ratchet.py check \
  --base HEAD \
  --max-lines 120 \
  --max-files 4 \
  --test-cmd "pytest -q tests/test_billing.py"
```

`check` excludes `.scratch/` and lockfiles by default, counts added and deleted lines across tracked and untracked files, refuses (`exit 2`) if the slice exceeds `--max-lines` or `--max-files`, and refuses (`exit 2`) if `--test-cmd` fails. When a slice overruns its budget, split it into an earlier seam rather than raising the cap.

### 2. Commit or snapshot the ratchet point, then write a `<= 20`-line `STATE.md`

Compact everything the next pass needs into `.scratch/STATE.md`:

```sh
python3 <skill-dir>/scripts/ratchet.py checkpoint \
  --out .scratch/STATE.md \
  --verified "Invoice parser emits integer cents; 14 unit cases green" \
  --invariants "Never float-divide currency; preserve legacy USD default" \
  --ruled-out "Decimal quantize inside serializer broke JSON schema check" \
  --next "Wire parse_invoice into checkout handler (src/api/checkout.py:118)"
```

`checkpoint` refuses (`exit 2`) if any of the four sections is empty or if the rendered file exceeds 20 lines (`--max-state-lines 20`).

### 3. Resume or delegate from `STATE.md` instead of bloated history

When handing off to a subagent or starting the next slice after heavy tool output, pass `.scratch/STATE.md` plus the target file paths rather than replaying old search transcripts. Validate hand-edited state files with:

```sh
python3 <skill-dir>/scripts/ratchet.py validate-state .scratch/STATE.md
```

## No-shell / prose-only fallback

When running without Python execution:

1. **Budget:** Touch at most `4` files and `~120` changed lines per verified step.
2. **Ratchet:** Verify the current seam end-to-end before opening the next file seam.
3. **20-line state reset:** Maintain a `<= 20`-line `STATE.md` with four non-empty headers (`## Verified`, `## Locked Invariants`, `## Ruled Out`, `## Next Single Seam`) so any fresh session can continue cold.
