# skills

Opinionated dev-workflow skills for [Claude Code](https://claude.com/claude-code).

[Seven portable coding skills](coding/README.md) help you find a bug, check a fix and reuse what worked. Each fits in a chat prompt. Try the optional Python example to see which test broke even as the pass count increased.

[Six execution & verification guardrails](guardrails/README.md) pair `<= 85`-line prose protocols with zero-dependency CLI gates and copy-in templates (`exit 2` on guardrail/seal/tamper/budget refusals; `exit 1` on `lock.py`/`lock.mjs` counterexamples or `vice.py` Strike 1; add `.scratch/` to `.gitignore`). Includes `contract-lock-harness` copy-in Python/Node/Go/Rust templates verified by `verify_skill_templates.py`, two-strike debugging reverts, disk-verified caller checklists, exhaustive `State x Event` decision grids, `<= 20`-line slice checkpoints, and fresh-context adversarial diff breaks.

[Six Rule Lab & specialist decision skills](rule-lab/README.md) cover constrained hybrid decision systems end to end: 5-minute pairwise cold-start interviews, leak-free counterfactual dataset & false-veto gates, symbolic AST policy X-rays & multi-stage pipeline information ceilings, 4-tier Guard Sandwich bakeoffs, paired experiment selection, interactive decision replay labs, 4-target proof-carrying edge compilation (`.py`, `.mjs`, `.go`, C99 `.h`), and live `@evaporate` teacher self-distillation.

## Install

**Recommended — [skill-sync](https://github.com/itsHabib/skill-sync):**

```bash
go install github.com/itsHabib/skill-sync@latest

# Clone this repo, then sync its skills/ tree into Claude Code
git clone https://github.com/itsHabib/skills ~/dev/skills
skill-sync sync --source-dir ~/dev/skills/skills --target-dir ~/.claude/skills

# Check for drift any time
skill-sync status --source-dir ~/dev/skills/skills --target-dir ~/.claude/skills
```

Each skill appears as `/<skill-name>` in your next session. Use `skill-sync status` to catch drift before it becomes a problem.

A single canonical skill source also feeds future Managed-Agents drivers (MA loads Agent Skills), so skills stop being machine-local copies.

**No-deps fallback:**

```bash
git clone https://github.com/itsHabib/skills ~/dev/skills
cp -r ~/dev/skills/skills/* ~/.claude/skills/
```

Copy individual dirs if you want a subset.

## Skills

| Skill | What it does |
|---|---|
| [`/measured-repair`](skills/measured-repair/SKILL.md) | Compare each test before and after a repair to catch regressions hidden by a higher pass count. |
| [`/contract-lock-lite`](skills/contract-lock-lite/SKILL.md) | Pin the expected behavior and show that a plausible wrong answer fails the check. |
| [`/trace-one-case`](skills/trace-one-case/SKILL.md) | Trace a failing example beside a working one to locate the first wrong value. |
| [`/split-hypotheses`](skills/split-hypotheses/SKILL.md) | Design one observation that distinguishes two possible causes of a bug. |
| [`/change-representation`](skills/change-representation/SKILL.md) | Find the fact a data model drops when different cases look identical. |
| [`/tiny-oracle`](skills/tiny-oracle/SKILL.md) | Check a complex algorithm against a simple calculation on small inputs. |
| [`/learn-from-a-fix`](skills/learn-from-a-fix/SKILL.md) | Turn a verified fix into a reusable example with a near miss and a check. |
| `/boost` | Unblock engineering, algorithm and research work with focused experiments, side-agent missions and a verified handback; includes questions for steering stuck investigations. |
| `/plan-work` | Turn an initiative into a vision, milestones, epics and dependency-ordered tasks with acceptance evidence and a concrete first deliverable. |
| `/first-slice` | Plan a product, its milestones and the first build. Test whether an independent agent can reproduce the result from a public brief. |
| [`/contract-lock-harness`](skills/contract-lock-harness/SKILL.md) | Seal a small read-only two-key contract (`requires`, `ensures`, seeded property generator, and planted mutants) before dispatching a builder agent, pin its SHA-256 hash in the brief, and verify delivery with an unseen-seed sweep, escape-hatch scan, and shrunk counterexamples (Python, Node, Go, Rust). |
| [`/bug-vice`](skills/bug-vice/SKILL.md) | Pin a deterministic failing reproducer before editing source, test one falsifiable single-seam hypothesis at a time, and enforce a two-strike revert and ruled-out ledger (`vice.py`). |
| [`/blast-radius-pin`](skills/blast-radius-pin/SKILL.md) | Pin verbatim symbol signatures from disk, enumerate every caller and importer into a verified checklist, and anchor changes to one existing repository exemplar before editing shared code (`pin.py`). |
| [`/state-grid`](skills/state-grid/SKILL.md) | Enumerate every `State x Event` transition in an explicit Markdown decision table before writing branching code, reject missing or wildcard cells, and emit parameterized table tests (`grid.py`). |
| [`/slice-ratchet`](skills/slice-ratchet/SKILL.md) | Cap each implementation pass to a single-seam diff budget, verify green tests at each ratchet point, and write a `<= 20`-line `STATE.md` handoff for fresh-context continuation (`ratchet.py`). |
| [`/blind-breaker`](skills/blind-breaker/SKILL.md) | Scan added diff lines for escape hatches and silent error swallowing, then generate a zero-rationale cold-read packet so an independent fresh-context reviewer attempts to construct a failing input trace (`breaker.py`). |
| [`/pairwise-coldstart-interview`](skills/pairwise-coldstart-interview/SKILL.md) | Bootstrap cold-start Rule Lab and specialist decision systems in 5 minutes via active pairwise card comparisons (`Pick A / Pick B / Tie / Pass Both` + 1-tap micro-tags), `<= 2%` false-veto checks, and warm-start table/tree bakeoffs (`coldstart_audit.py`). |
| [`/counterfactual-data-engine`](skills/counterfactual-data-engine/SKILL.md) | Instrument multi-step planners, solvers, or decision hosts to log sealed-group counterfactual candidate sets, repair pairs, stage-handoff contracts, and `@evaporate` shadow traces with automated leakage and blind-feature gates (`dataset_gate.py`). |
| [`/policy-xray`](skills/policy-xray/SKILL.md) | X-ray Python/Go/JS `if/else` policies for dead branches and non-monotone cliffs, compute stage-by-stage pipeline information ceilings, compile `< 25 KB` 4-target proof-carrying edge bundles (`.py`, `.mjs`, `.go`, C99 `.h`) with Fisher drift canaries, and self-distill slow oracles via `@evaporate` (`policy_xray.py`). |
| [`/invariant-cascade-bakeoff`](skills/invariant-cascade-bakeoff/SKILL.md) | Enforce deterministic pre/post Guard Sandwiches, X-ray and repair `Tier 0` baselines, prune ordered catalogs via monotone dominance, and enforce group-cluster Occam gates across 4-tier lookup/tree/cascade bakeoffs (`bakeoff_gate.py`). |
| [`/next-experiment`](skills/next-experiment/SKILL.md) | Choose one falsifiable experiment when a metric plateaus or two variants tie: separate per-case rescues from regressions, bound joint wins from totals, rank conjunctive blocker bundles, and diagnose pipeline ceilings (`compare.py`, `blockers.py`). |
| [`/craft-lab`](skills/craft-lab/SKILL.md) | Turn measured decision comparisons, paired regressions, or policy X-ray reports into an interactive offline browser lab with prediction-before-reveal and traceable case evidence. |
| `/consensus` | Collect independent proposals and explicit votes in a shared folder across apps and providers; optionally run a bounded Claude/Codex comparison. |
| `/course-qa` | Audit a course's teaching, assessments, projects, visuals, accessibility and writing, preserving coverage and evidence for concrete improvements. |
| `/work-driver` | Drive N parallel tasks to merge through ship's `ship driver` engine (import → dispatch → poll → judgment → land → record). The engine owns the loop; the skill keeps the policy — review-cycle cap, strategy selection, the merge call. |
| `/work-driver-prep` | Turn a backlog of dossier tasks into spec docs + a conflict-aware batched plan. |
| `/work-driver-seed` | Seed a dossier phase + PR-sized, dependency-ordered tasks from a described chunk — the front-end to `/work-driver-prep` for work too big for one task, too small for a `/tdd`. |
| `/drive` | Drive ONE ad-hoc task through the full delivery loop — repo patterns, worktree isolation, local green, PR, review-roster fold-and-converge — then stop at the last safe autonomous point and hand off. The lightweight single-task sibling of `/work-driver`; "done" is whatever you said it is. |
| `/shipped` | Retrospective: PRs merged, weighted-LOC, what's open, next moves. |
| `/status` | In-flight 4-section status (What happened / What's next / What I recommend / What I need). |
| `/track` | Give a waiting agent a sense of elapsed time — an anchor file plus a `/loop` heartbeat reporting `+10m · 47m total · waiting on X`. A session has no clock, so between two turns a 3-second reply and a 3-hour silence are identical; this makes the cumulative total visible. Reports time only — it never does the work or acts on a timeout. |
| `/skills` | Skill librarian — discover every skill on disk (personal / project / stranded in worktrees) and either lay them all out in a grouped table or recommend the best fit for a task you describe, with the exact command to type. |
| `/worktree-add` | Create a worktree at `.claude/worktrees/<branch>/`. |
| `/worktree-list` | List worktrees with dirty state + PR/CI. |
| `/worktree-remove` | Remove a worktree, dirty-state aware. |
| `/worktree-transfer` | Move a worktree's branch into root. |
| `/worktree-where` | Show current worktree, branch, cwd. |
| `/dev-workbench` | Scaffold a canonical `## Dev workbench` section into a repo's CLAUDE.md. |
| `/eng-philo` | Stamp an opinionated `## Engineering principles` house style (Dave Cheney lineage) into a repo's CLAUDE.md, paired with the lint that enforces it. |
| `/prep-public` | Pre-launch audit: secrets, LICENSE, package metadata, README, `.gitignore`, leaks. |
| `/polish` | Stack-aware portfolio hygiene audit (Rust / Go / Node / Python / Elixir / Ruby). |
| `/floor` | Render the effective Claude Code permission floor — every settings layer + guard hooks merged into one tiered view, with wildcard/asymmetry findings. |
| `/subagent-scaffold` | Write a canonical Cursor subagent set into `.cursor/`. |
| `/chip` | Spin an out-of-scope item out into its own Claude Code session. |
| `/brief` | Explore an unfamiliar code area and produce a code-anchored kickoff doc + a paste-ready handoff prompt for another agent — for POC/exploration handoffs, not a design doc. |
| `/continue` | Emit a paste-ready continuation prompt so a fresh session picks up exactly where this one left off when context fills up. |
| `/transfer-context` | Fork a mid-task thread into its own briefed session without derailing the working agent — thread-scoped and conversation-dependent (vs `/chip`'s fresh task and `/continue`'s whole-session handoff). |
| `/tdd` | Turn a feature idea into a reviewed Technical Design Document plus dossier structure — design doc and rollout tasks in one shot. |
| `/review-coordinator` | Consolidate AI PR reviewers into one deduped verdict and merge gate; the judge over the finders. |
| `/consult` | Summon another repo's steward agent for a same-turn answer — knowledge questions about a sibling repo go to a peer, not the operator. |
| `/interview` | Extract unwritten knowledge from a person via a fillable, resumable interview doc, then synthesize it into a target artifact (deck, design doc, ADR, post-mortem, onboarding guide) in their voice. |
| `/dojo` | Interactive teaching mode — diagnose silently, then drive a Socratic loop where the user runs every fix step themselves (escalating hint ladder, you only ask and verify), and close with a transferable rule + a lessons-ledger scroll. |
| `/ship-ticket` | Chain the post-implementation wrap-up: file the Jira ticket, open the PR, describe it, sync the epic. |
| `/spinup-ticket` | Create a Jira ticket under a given epic via the Jira REST API. |
| `/sync-epic` | Bring a Jira epic's child tickets in line with their GitHub PR states (draft → In Progress, open → In Review, merged → Done). |
| `/write-pr` | Write or update the current PR description in a standard format. |
| `/validation-card` | Produce the evidence CI cannot: run a branch against real infrastructure, write a card where every claim carries its re-runnable command, post it on the tracking issue, link it from the PR. A card that only lists passing tests is not a card. |
| `/ship-feature` | Take a design doc through to a PR with reviews requested — implement on a branch, open the PR, baby-sit CI to green, then address every actionable review comment. |
| `/recover` | After a crash or reboot, reconstruct interrupted Claude Code sessions — scan transcripts, classify done-vs-interrupted, detect dead background jobs, and emit a ranked resume plan with exact `--resume` commands. |
| `/wip` | Standing cross-project board of what's open or in-flight now — joins CI/driver runs, a task store, and open PRs into one liveness-ranked view. |
| `/pr-risk` | Route a PR to the right amount of review — an optional deterministic risk floor plus an escalate-only agent pass, tiered T0–T3. |
| `/review-digest` | Collapse a PR's four-bot comment pile into a line-grouped digest using a local model — each bot's own headline + severity, grouped by file:line. Offline, no cloud tokens. |
| `/ask-portfolio` | Answer questions about your own work — code, docs, notes, past decisions — via a local RAG second-brain over your corpus. Offline, cited, zero cost. |
| `/offload` | Hand a cheap, verifiable sub-task — narrowing a file list, extracting structure from noisy output, classifying log lines — to a local model. Offline, zero cloud tokens; you keep the judgment calls. |
| `/hackathon` | Run a build competition where the judge re-runs everything: one isolated builder per idea on a distinct domain x archetype cell, a facts-only `RESULT.json` contract, a hard barrier, then a judge that re-runs every test and demo from clean, applies an honesty multiplier to self-reports, and proposes PROMOTE / SEED / PARK / DROP on one scoreboard you ratify. Standalone repos or one worktree per entry inside an existing repo. |
| `/health` | Sign-on tool-health board — rolls the append-only friction log up per tool (recent friction, worst severity, one-line pain) into a "what needs attention" view. Local model, offline. |
| `/incident-learn` | Verify incident recovery, record the evidence-backed timeline, and turn gaps into owned preventive controls and safer maintenance automation. |
| `/editorial-pass` | Multi-editor editorial pass over a draft in your voice — a mechanical AI-tell scan, six editor lenses fanned out via Workflow, and an editor-in-chief consolidation with verbatim fixes + a publish verdict. |
| `/voice-learn` | Mine AI-draft → final edit pairs to converge the agent's writing on your real voice — capture the AI version before you edit, then learn the diff into a voice profile. Corpus is yours, local, never in the repo. |

These encode one developer's workflow opinions. Fork and edit to match yours — the opinions ARE the value.

## Dependencies

Several skills call MCP servers; without them you'll see missing-tool errors.

- [ship](https://github.com/itsHabib/ship) — required by `/work-driver`, `/wip`.
- dossier — required by `/work-driver`, `/work-driver-prep`, `/work-driver-seed`, `/wip`, `/polish`, `/prep-public`, `/shipped`.
- [Ollama](https://ollama.com) (local model) — required by `/ask-portfolio`, `/review-digest`, `/offload`, and `/health` (which wants `qwen2.5:7b`); optional for `/pr-risk`'s deterministic floor. These run offline with no cloud tokens.
- `toolhealth` CLI — required by `/health`: a small local binary that summarizes an append-only friction log into a per-tool board. Operator-built; supply your own on PATH or adapt the skill to your own friction log.

## License

MIT.
