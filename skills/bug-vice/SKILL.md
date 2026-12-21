---
name: bug-vice
argument-hint: "[failing repro command or defect to isolate]"
user_invocable: true
description: Pin a deterministic failing reproducer before editing source, test one falsifiable hypothesis at a time, and enforce a two-strike revert and ruled-out ledger so debugging never spirals into stacked broken patches.
---

# Pin the failure, then clamp attempts to two strikes

Debugging degrades when you edit source before pinning a fast failing reproducer, or when a failed hunch stays in the working tree while a second hunch is layered on top. Clamp the loop so every edit starts from a known state and tests one falsifiable claim.

## Protocol (with `scripts/vice.py`)

Run these commands from your repository root, pointing at `<skill-dir>/scripts/vice.py`:

### 1. Pin a deterministic red baseline before editing source

```sh
python3 <skill-dir>/scripts/vice.py init \
  --cmd "pytest -q tests/test_auth.py -k token_expiry" \
  --state .scratch/vice.json
```

`init` refuses (`exit 2`) if tracked files are dirty (unless `--allow-dirty` is passed) or if `--cmd` already exits `0`. No source edit is allowed until `init` records a failing baseline.

### 2. Test one single-seam hypothesis at a time

Edit one seam, then evaluate it against the pinned reproducer:

```sh
python3 <skill-dir>/scripts/vice.py try \
  --hypothesis "expiry boundary uses < instead of <= at auth/token.py:84" \
  --state .scratch/vice.json
```

- `try` refuses (`exit 2`) if the hypothesis repeats an entry already in `ruled_out`, or if `strikes` has already reached `2`.
- If the reproducer exits `0`, `vice.py` marks the session resolved (`exit 0`). Follow immediately with the broader test suite to confirm no regressions.
- First miss returns `"status": "strike_recorded"` (`exit 1`). Second consecutive miss returns `"status": "revert_required"` (`exit 2`).

### 3. Hard-reset after two misses and bisect the data boundary

Never stack a third patch onto two failed edits. Reset to baseline and log what was falsified:

```sh
python3 <skill-dir>/scripts/vice.py reset \
  --revert \
  --learned "token.py:84 was not reached; header parsing rejected the payload earlier" \
  --state .scratch/vice.json
```

`reset --revert` restores tracked files when `init` started from a clean tree, appends one line to `.scratch/ruled-out.md`, and resets `strikes` to `0`. Before attempting a new fix, add one diagnostic assertion or log at the midpoint of the suspect data path so the next hypothesis comes from observed state rather than guesswork.

## No-shell / prose-only fallback

When running without Python or shell execution, enforce the same three gates manually:

1. **Red repro first:** Name the exact input and failing check before proposing any code edit.
2. **Single-seam claim:** State one falsifiable 1-line prediction (*`Expect X at file:line, currently Y`*) and touch one seam per turn.
3. **Two-strike revert:** After two consecutive failed attempts, revert back to the clean baseline, record the falsified assumption in one bullet so you never retry it, and bisect the intermediate value halfway through the pipeline.
