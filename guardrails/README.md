# Six execution guardrails for coding agents

Long sessions degrade in predictable ways: tests get weakened to match buggy code, failed debugging hunches stay in the working tree while a third hunch is stacked on top, two of five callers get missed during a signature change, edge transitions hide behind a catch-all `else`, context fills with stale grep noise, and same-session self-review rubber-stamps its own diff.

Each skill in this bundle pairs a compact `<= 85`-line `SKILL.md` (usable as pure prose when no shell is available) with deterministic CLI gates or copy-in verification harnesses. Guardrail, seal, tamper, vacuity, and budget gates refuse with `exit 2`; `lock.py` and `lock.mjs` return `exit 1` on counterexamples or escape hatches, and `vice.py try` returns `exit 1` on Strike 1 before escalating to `exit 2` on Strike 2.

Add `.scratch/` to your repository's `.gitignore` so ephemeral state files, backup patches, and review packets are never committed.

## Choose the guardrail that matches the failure mode

| Failure mode | Skill | CLI gate / copy-in harness |
|---|---|---|
| Agent owns both implementation and tests, or weakens assertions | [`/contract-lock-harness`](../skills/contract-lock-harness/SKILL.md) | Copy-in Python / Node / Go / Rust templates (`lock.py`, `lock.mjs`, `contract_lock_test.go`, `tests/contract_lock.rs`), verified by `verify_skill_templates.py` |
| Shotgun debugging without a pinned red reproducer or reverting failed hunches | [`/bug-vice`](../skills/bug-vice/SKILL.md) | `python3 skills/bug-vice/scripts/vice.py init \| try \| reset` |
| Guessed signatures or missed downstream call sites on shared symbols | [`/blast-radius-pin`](../skills/blast-radius-pin/SKILL.md) | `python3 skills/blast-radius-pin/scripts/pin.py scan \| mark \| verify` |
| Stateful retries, lifecycle events, or validation rules hiding holes behind `else` | [`/state-grid`](../skills/state-grid/SKILL.md) | `python3 skills/state-grid/scripts/grid.py check \| emit-tests` |
| Monolith 500-line diffs and turn-15 context drift | [`/slice-ratchet`](../skills/slice-ratchet/SKILL.md) | `python3 skills/slice-ratchet/scripts/ratchet.py check \| checkpoint` |
| Same-session self-review missing swallowed errors or boundary breaks | [`/blind-breaker`](../skills/blind-breaker/SKILL.md) | `python3 skills/blind-breaker/scripts/breaker.py scan \| packet` |

## Sparse checkout (just these six skills)

```sh
git clone --depth 1 --sparse https://github.com/itsHabib/skills.git guardrail-skills
cd guardrail-skills
git sparse-checkout set guardrails skills/contract-lock-harness skills/bug-vice skills/blast-radius-pin skills/state-grid skills/slice-ratchet skills/blind-breaker
```

Copy any subset of `guardrail-skills/skills/*` into `~/.claude/skills/`, `~/.codex/skills/`, or your project's skills directory. Every folder includes `SKILL.md` and `agents/openai.yaml`.

## Recommended three-pass loop across fresh context windows

Running three short, clean passes consistently outperforms one long monolith session:

1. **Pass 1 — Pin & Lock (read-only on implementation):**
   - Changing a shared symbol? Run `pin.py scan --symbol <Name> --exemplar <file>` to lock verbatim definitions and every caller on disk.
   - Branching state logic? Fill `.scratch/grid.md` and run `grid.py check` + `grid.py emit-tests`.
   - Delegating or implementing core logic? Author a `< 60`-line contract with 3–5 planted mutants and seal its SHA-256 (`lock.py seal` or `contract_lock_test.go` / `contract_lock.rs`).
2. **Pass 2 — Bounded Implementation or Bug Vice:**
   - For bug fixes, pin the failing command first (`vice.py init --cmd "..."`), test one single-seam hypothesis per attempt (`vice.py try`), and hard-reset after two misses (`vice.py reset --revert --learned "..."`).
   - Keep each slice within `ratchet.py check --max-lines 120 --max-files 4` and compact working state into `.scratch/STATE.md` (`<= 20` lines) via `ratchet.py checkpoint`.
3. **Pass 3 — Cold-Context Blind Break:**
   - Run `pin.py verify`, `lock.py verify --pin <SHA> --seed $RANDOM --cases 5000`, and `breaker.py packet --include-untracked --goal "..."` to scan added diff lines for swallowed exceptions/suppressions and generate a zero-rationale red-team packet for a fresh reviewer session.
