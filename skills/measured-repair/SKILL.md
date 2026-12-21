---
name: measured-repair
argument-hint: "[failing case and a working neighbor]"
user_invocable: true
description: Repair a partial solution when a retry could undo passing behavior. Compare the same cases before and after each candidate.
---

# Keep the working cases

1. Capture the current result before editing. Use stable case IDs, actual outputs and the same entry point. Include the failure and a close working neighbor. Save the best checked version separately from experiments.
2. Pick one mismatch. State the expected and observed values and what should stay unchanged. Change the smallest responsible part. If the observed result already satisfies the requirement, leave it alone.
3. Rerun the same cases. List newly passing, newly failing, still failing and unmeasured IDs. A missing result is unknown. If the requirements changed, rerun both versions under the new rule.
4. Keep the last good version available if a required case starts failing. Use the first regression to guide the next repair. Stop repeating an edit when the evidence hasn't changed. Never overwrite someone else's edits to restore a baseline.

**Example.** A parser now accepts quoted commas and empty middle fields but drops a trailing empty column. Keep the original parser as your reference. In a separate copy, retain both fixes while tracing where the last field disappears. Rerun all four tests before accepting the new parser.

With Python 3.8 or later, you can run this optional check from the skill's folder. Try the included example first. It should report two fixes and one regression, then exit with status 1.

```sh
python3 scripts/case_diff.py examples/before.json examples/after.json
```

To compare your own results, replace the two paths. Each JSON file maps unique case IDs to `true` (pass), `false` (fail) or `null` (unknown), as in `{"empty":false,"quoted":true}`. A missing ID on either side or a null value makes a comparison unknown. Exit 2 takes priority for invalid or incomplete results. With complete results, exit 1 means failures remain and exit 0 means all cases now pass. The script compares reported statuses. It cannot verify that the tests ran or stayed fixed.
