---
name: state-grid
argument-hint: "[state machine, retry flow, or branching decision rule]"
user_invocable: true
description: Enumerate every State x Event transition in an explicit decision table before writing branching code, reject missing or wildcard cells, and generate parameterized table tests directly from the verified grid.
---

# Fill the State x Event grid before writing branching code

Imperative `if/else` chains hide missing edge cases: duplicate retries, out-of-order callbacks, timeouts mid-flight, and empty inputs disappear behind a trailing `else`. Force every `(State, Event)` pair onto an explicit 2D table first so missing transitions fail mechanically before code is written.

## Protocol (with `scripts/grid.py`)

### 1. Write the explicit Markdown transition table

Create `.scratch/grid.md` with optional `Terminal:` and `Events:` header lines and a pipe table covering `State | Event | Guard | Next State | Action` (`Guard` may be omitted when transitions are unconditional, using `-` when unconditional in guarded tables):

```markdown
Terminal: SUCCEEDED, FAILED, DEAD_LETTER
Events: SUBMIT, COMPLETE, TIMEOUT, CANCEL

| State   | Event    | Guard           | Next State  | Action             |
|---------|----------|-----------------|-------------|--------------------|
| PENDING | SUBMIT   | valid_input     | RUNNING     | enqueue_job        |
| PENDING | SUBMIT   | not valid_input | FAILED      | reject_400         |
| PENDING | COMPLETE | -               | PENDING     | ignore_premature   |
| PENDING | TIMEOUT  | -               | FAILED      | expire_request     |
| PENDING | CANCEL   | -               | FAILED      | mark_cancelled     |
| RUNNING | SUBMIT   | -               | RUNNING     | idempotent_noop    |
| RUNNING | COMPLETE | -               | SUCCEEDED   | persist_result     |
| RUNNING | TIMEOUT  | retries < 3     | PENDING     | schedule_backoff   |
| RUNNING | TIMEOUT  | retries >= 3    | DEAD_LETTER | record_dead_letter |
| RUNNING | CANCEL   | -               | FAILED      | send_abort_signal  |
```

### 2. Verify Cartesian completeness and zero wildcards

```sh
python3 <skill-dir>/scripts/grid.py check .scratch/grid.md
```

`check` refuses (`exit 2`) if:

- any cell is blank or uses placeholder/catch-all tokens (`TODO`, `TBD`, `*`, `\*`, `else`, `otherwise`, `other`, `fallback`, `catch-all`, `any`, `default`),
- any `(non-terminal State, Event)` pair (including events listed in `Events:` or `--events`) is missing,
- conditional guards on `(State, Event)` leave numeric gaps/overlaps or lack an explicit boolean complement (`g` / `not g`),
- duplicate `(State, Event, Guard)` rows create an ambiguous transition, or
- a `Next State` is neither a declared source `State` nor listed in `Terminal:`.

### 3. Emit parameterized table tests directly from the grid

```sh
python3 <skill-dir>/scripts/grid.py emit-tests .scratch/grid.md --format python --out tests/grid_cases.py
```

Supported formats are `json`, `python`, and `js`. Implement the transition function as a small lookup or flat guard sequence and assert every emitted row in one table-driven test.

## No-shell / prose-only fallback

When running without Python execution:

1. List all non-terminal states $S$, terminal states $T$, and events $E$.
2. Draw the complete $|S| \times |E|$ Markdown table—no blank cells, no wildcard `else` rows, and every `Next State` inside $S \cup T$.
3. Turn every table row into one case in a parameterized test array before writing the implementation.
