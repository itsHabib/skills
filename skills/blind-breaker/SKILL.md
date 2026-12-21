---
name: blind-breaker
argument-hint: "[base git ref or feature goal to red-team]"
user_invocable: true
description: Scan added diff lines for escape hatches and silent error swallowing, then generate a zero-rationale cold-read packet so an independent fresh-context reviewer tries to construct a concrete failing input trace.
---

# Scan added lines mechanically, then break the patch from a cold context

Asking the session that wrote a patch to review its own diff produces rationalizations rather than bug discovery. Run two checks in sequence: a deterministic scan over added diff lines to catch silent shortcuts, followed by a fresh-context red-team pass that sees **only** the goal and the diff—never the builder's chain-of-thought.

## Protocol (with `scripts/breaker.py`)

### 1. Run the added-line escape-hatch gate

```sh
python3 <skill-dir>/scripts/breaker.py scan --base HEAD --include-untracked
```

`scan` inspects added lines in non-documentation code files (use `--scan-docs` to include `.md`/`.txt` or `--exclude "glob1,glob2"` to scope) and refuses (`exit 2`) on:

- **Swallowed errors:** `except ...: pass`, bare `except:`, empty `catch (...) {}`, `_ = err`
- **Disabled tests:** `.skip(`, `xit(`, `xdescribe(`, `@pytest.mark.skip`, `unittest.skip`, `#[ignore]`, `t.Skip(`
- **Unscoped linter/type suppressions:** `@ts-ignore`, `@ts-nocheck`, bare `# type: ignore`, `eslint-disable`, bare `# noqa`, `#[allow(warnings)]`
- **Debug leftovers & stubs:** `breakpoint()`, `pdb.set_trace()`, `debugger;`, `todo!()`, `unimplemented!()`, `raise NotImplementedError`

### 2. Build a zero-rationale cold-read packet

Once `scan` passes (`exit 0`), generate the adversarial prompt packet:

```sh
python3 <skill-dir>/scripts/breaker.py packet \
  --base HEAD \
  --include-untracked \
  --goal "Idempotent webhook ingestion with duplicate event deduplication" \
  --test-summary "pytest -q tests/test_webhooks.py (18 passed)" \
  --out .scratch/breaker-packet.md
```

`packet` re-verifies `scan` first, refuses empty diffs, and writes a self-contained prompt containing only the goal, changed-file manifest, test command line, and unified diff.

### 3. Dispatch to a fresh context and require a concrete trace

Send `.scratch/breaker-packet.md` to a fresh subagent or clean session with read-only repo access. Accept the patch only when the cold reviewer either:

- returns `VERDICT: BREAK` with a concrete input/timing/failure trace (turn that trace into a regression test before fixing), or
- returns `VERDICT: PASS` naming the hardest adversarial trace it walked line-by-line that survived.

## No-shell / prose-only fallback

When running without Python execution:

1. Check every `+` line in `git diff` for swallowed errors, skipped tests, type/lint suppressions, debug traps, and stubbed branches.
2. Open a fresh session or subagent with **zero** builder explanation—paste only the user requirement and `git diff`—and instruct it solely to construct one concrete input trace (0/empty, duplicate retry, partial I/O failure, boundary off-by-one, or unreferenced caller) that breaks the change.
