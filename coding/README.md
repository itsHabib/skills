# Seven skills for a coding assistant

You're fixing a bug. Your coding assistant says the parser now passes three of four tests, up from two. Did it fix one case, or fix two and break one that used to work? Open [Measured Repair](../skills/measured-repair/SKILL.md) and give it to your assistant with the before and after results for each test. You'll see exactly which cases changed.

## Choose one skill

Each link opens a short instruction file called `SKILL.md`. You can use every skill without installing anything. Paste the text from the first heading onward into chat along with your task. Skip the header between the two `---` lines. It describes the skill for tools that load these folders. For instance, `user_invocable: true` marks a skill you can request by name in tools that support that setting.

| What just happened? | Give it this skill | What you should get back |
|---|---|---|
| It keeps rewriting things that worked | [Measured Repair](../skills/measured-repair/SKILL.md) | The exact cases fixed, broken and still failing |
| It can edit its own tests | [Contract Lock Lite](../skills/contract-lock-lite/SKILL.md) | A fixed expectation and a plausible wrong answer it rejects |
| It guessed which file to edit | [Trace One Case](../skills/trace-one-case/SKILL.md) | The first incorrect value beside a working example |
| Its second patch looks like its first | [Split Hypotheses](../skills/split-hypotheses/SKILL.md) | One observation that decides between two different causes |
| The obvious patch cannot handle both cases | [Change Representation](../skills/change-representation/SKILL.md) | Two inputs the current design confuses and the missing distinction |
| A clever algorithm looks plausible | [Tiny Oracle](../skills/tiny-oracle/SKILL.md) | An independent calculation and a small failing example if the results differ |
| Someone finally solved a recurring problem | [Learn from a Fix](../skills/learn-from-a-fix/SKILL.md) | An example, a near miss and a new case to try |

## Paste this alongside a bug report

> Keep a copy of the current result. Show me one failing example and one nearby case that already works. Find the first value that goes wrong. Make the smallest justified repair and rerun both through the same entry point. Tell me what improved, what got worse and what you couldn't run. If the evidence supports leaving the code alone, say why.

If your assistant cannot run tests, supply inputs and observed outputs you can share. Ask it to label untested predictions.

## Get just these seven skills

If your Git supports sparse checkout, you can select which folders appear on disk. These commands give you the repository's top-level files, this guide and the seven skill folders.

```sh
git clone --depth 1 --sparse https://github.com/itsHabib/skills.git coding-skills
cd coding-skills
git sparse-checkout set coding skills/measured-repair skills/contract-lock-lite skills/trace-one-case skills/split-hypotheses skills/change-representation skills/tiny-oracle skills/learn-from-a-fix
```

If your assistant uses a skills directory, copy the folders you want from `coding-skills/skills/` into it. Keep each folder intact so the examples and the script stay with their instructions. To refresh the checkout, run `git pull --ff-only` inside `coding-skills`. Refresh any copies separately.

## Try the optional comparison tool

From the root of the checkout, run this with Python 3.8 or newer. It reads two local JSON files of example results. It uses only the standard library.

```sh
python3 skills/measured-repair/scripts/case_diff.py skills/measured-repair/examples/before.json skills/measured-repair/examples/after.json
```

The parser gained support for quoted commas and empty middle fields. It also lost the last empty field in a row like `a,b,`. Look for `trailing_empty` under `regressed`. The command exits with status 1 because that test now fails.

For your own comparison, replace the two paths with [matching test results](../skills/measured-repair/SKILL.md). The tool compares reported outcomes. It cannot run your tests or tell whether a test changed meaning.

## Decide whether to keep a skill

Try several similar tasks in fresh sessions with and without the chosen skill. Use the same starting files, model, tools and budget. Give both sessions equal access to test feedback. Reserve a few additional checks until both sessions finish. That way you can see how each solution handles cases it never got to practice. Compare correct solutions, regressions, time and human interventions on the same tasks. Count incomplete runs. If a recipe only helps on its own example, narrow it or drop it.
