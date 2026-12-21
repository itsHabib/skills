# Six Rule Lab & specialist decision skills for coding agents

Production decision systems fail in two mirror-image ways: brittle `if/else` rule spaghetti accumulates unreachable branches, IEEE-754 boundary slips, and non-monotone cliffs, while unconstrained neural or LLM policies violate hard invariants, memorize leaked `group_id`s, or waste weeks tuning Stage 3 after Stage 1 already dropped the discriminating signal.

Each skill in this bundle pairs a compact `SKILL.md` (with a prose-only fallback when no shell is available) with zero-dependency Python 3 standard-library CLI gates (`python3 -IS`, `exit 2` on guardrail/audit refusals) and direct integration with [Specialist Workshop](https://github.com/itsHabib/specialist-workshop) (`python3 -m workshop xray | ceiling | compile | evaporate-demo | studio`).

## Choose the skill that matches the decision stage

| Stage or failure mode | Skill | Zero-dep CLI gate & Workshop integration |
|---|---|---|
| Cold start with zero historical logs and blank-page rule guessing | [`/pairwise-coldstart-interview`](../skills/pairwise-coldstart-interview/SKILL.md) | `python3 skills/pairwise-coldstart-interview/scripts/coldstart_audit.py` · `workshop/pairwise_coldstart.py` |
| Single-choice logs, leaked `group_id` splits, blind candidate descriptors, or >2% guard false vetoes | [`/counterfactual-data-engine`](../skills/counterfactual-data-engine/SKILL.md) | `python3 skills/counterfactual-data-engine/scripts/dataset_gate.py` · `python3 -m workshop.preflight` |
| Legacy `if/else` rule cliffs/dead branches, multi-stage signal loss, 4-target edge export, or live oracle distillation | [`/policy-xray`](../skills/policy-xray/SKILL.md) | `python3 skills/policy-xray/scripts/policy_xray.py xray \| ceiling` · `python3 -m workshop xray \| ceiling \| compile \| evaporate-demo` |
| Unmasked model violations, un-repaired `Tier 0` baselines, or over-complex models tying a lookup table | [`/invariant-cascade-bakeoff`](../skills/invariant-cascade-bakeoff/SKILL.md) | `python3 skills/invariant-cascade-bakeoff/scripts/bakeoff_gate.py` · `workshop/dominance_quotient.py` · `workshop/holdout_wear_budget.py` |
| Plateaued scores, tied variants where per-case wins/regressions cancel, or multi-blocker bottlenecks | [`/next-experiment`](../skills/next-experiment/SKILL.md) | `python3 skills/next-experiment/scripts/compare.py` · `python3 skills/next-experiment/scripts/blockers.py` |
| Opaque aggregate metrics where humans or agents need to predict, replay, and inspect paired case diffs | [`/craft-lab`](../skills/craft-lab/SKILL.md) | `python3 -m decision_workshop lab` · `python3 -m workshop studio --out studio.html` |

## Try the zero-dependency CLI gates (`python3 -IS`)

Every bundled script uses only the Python 3.9+ standard library; the four gate/auditor scripts provide `--demo` (planted defect -> `exit 2`) and `--demo-clean` (`exit 0`), and the two diagnostic rankers accept `--demo` / `--demo-clean` (`exit 0`):

```sh
python3 -IS skills/policy-xray/scripts/policy_xray.py xray --demo-clean
python3 -IS skills/policy-xray/scripts/policy_xray.py ceiling --demo-clean
python3 -IS skills/counterfactual-data-engine/scripts/dataset_gate.py --demo-clean
python3 -IS skills/invariant-cascade-bakeoff/scripts/bakeoff_gate.py --demo-clean
python3 -IS skills/pairwise-coldstart-interview/scripts/coldstart_audit.py --demo-clean
python3 -IS skills/next-experiment/scripts/compare.py --demo-clean
python3 -IS skills/next-experiment/scripts/blockers.py --demo-clean
```

## Sparse checkout (just these six skills)

```sh
git clone --depth 1 --sparse https://github.com/itsHabib/skills.git rule-lab-skills
cd rule-lab-skills
git sparse-checkout set rule-lab skills/pairwise-coldstart-interview skills/counterfactual-data-engine skills/policy-xray skills/invariant-cascade-bakeoff skills/next-experiment skills/craft-lab
```

Copy any subset of `rule-lab-skills/skills/*` into `~/.claude/skills/`, `~/.codex/skills/`, or your project's skills directory.

## End-to-end Rule Lab flywheel

1. **Cold-start or X-ray the incumbent (`/pairwise-coldstart-interview`, `/policy-xray`):** Extract 25–30 controlled-twin pairwise judgements (`coldstart_audit.py`) or X-ray an existing `if/else` policy (`policy_xray.py xray` / `python3 -m workshop xray policy.py:decide --actions ...`) to eliminate dead branches and non-monotone cliffs before training anything.
2. **Audit data hygiene & pipeline ceilings (`/counterfactual-data-engine`, `/policy-xray`):** Verify zero `group_id` leakage, per-candidate feature variance, `<= 2%` guard false vetoes (`dataset_gate.py`), and stage-by-stage equivalence-bucket ceilings (`policy_xray.py ceiling`) so upstream dropped fields are restored before downstream tuning.
3. **Run the 4-tier Guard Sandwich bakeoff (`/invariant-cascade-bakeoff`, `/next-experiment`):** Benchmark the repaired `Tier 0` incumbent, `Tier 1` empirical lookup table, `Tier 2` `< 1 ms` tree/ranker, and `Tier 3` abstaining cascade on sealed group splits (`bakeoff_gate.py`, `compare.py`), advancing complexity only on statistically verified group-cluster lift with zero invariant violations.
4. **Compile proof-carrying edge bundles & evaporate slow oracles (`/policy-xray`, `/craft-lab`):** Emit `< 25 KB` zero-dependency `.py`, `.mjs`, `.go`, and zero-malloc C99 `.h` bundles (`python3 -m workshop compile policy.json --out-dir dist --targets py,mjs,go,c`) with SHA-256 `.contract-lock.json` verification, out-of-domain alerts, and exact Fisher drift canaries; wrap remaining slow `Tier 3` oracles in `@evaporate` (`workshop.evaporate`, `python3 -m workshop evaporate-demo`) and inspect paired replays in an offline browser studio (`python3 -m workshop studio --out studio.html`).
