---
name: blast-radius-pin
argument-hint: "[symbol, function, type, or schema to modify]"
user_invocable: true
description: Pin verbatim symbol signatures from disk, enumerate every caller and importer into a verified checklist, and anchor changes to one existing repo exemplar before editing shared code.
---

# Pin every definition, caller, and exemplar from disk before editing

Cross-file edits fail when an agent recalls signatures from memory, updates three of five call sites, or invents error-handling idioms that clash with the surrounding codebase. Externalize the blast radius into a checked inventory before modifying shared symbols.

## Protocol (with `scripts/pin.py`)

Run these commands from your repository root, pointing at `<skill-dir>/scripts/pin.py`:

### 1. Scan the symbol and pin one golden exemplar file

```sh
python3 <skill-dir>/scripts/pin.py scan \
  --symbol parseInvoice \
  --exemplar src/billing/parse_receipt.py \
  --out .scratch/pin.json
```

`scan` refuses (`exit 2`) if `--symbol` does not exist on disk (catching guessed identifiers immediately) or if a supplied `--exemplar` path does not exist inside the repository. It records verbatim definition lines and marks every reference across the repository as `"pending"`.

### 2. Edit against the exemplar and account for every site

Follow the structural conventions of the pinned exemplar (imports, validation boundary, error return shape, test wiring). As you update or inspect each call site, record its disposition:

```sh
python3 <skill-dir>/scripts/pin.py mark \
  --pin .scratch/pin.json \
  --site src/api/checkout.py:118 \
  --status updated \
  --note "passed explicit currency parameter"

python3 <skill-dir>/scripts/pin.py mark \
  --pin .scratch/pin.json \
  --file tests/test_legacy.py \
  --status verified-unchanged \
  --note "uses default currency overload covered by test_default_usd"
```

### 3. Verify 100% blast-radius closure before finishing

```sh
python3 <skill-dir>/scripts/pin.py verify --pin .scratch/pin.json
```

`verify` refuses (`exit 2`) if no exemplar is pinned (unless `--no-require-exemplar` is passed), if any recorded site remains `"pending"`, or if per-site reconciliation detects drift in `"verified-unchanged"` sites, unremoved sites, or new unpinned references (use `--status removed` when deleting a site).

## No-shell / prose-only fallback

When running without shell execution, write a short checklist before your first edit:

1. **Verbatim signature:** Quote the exact definition line and file path read from disk—never reconstruct parameter order or types from memory.
2. **Golden exemplar:** Name one existing sibling file and mirror its error, logging, and test structure.
3. **Caller inventory:** List every caller, importer, type consumer, and test site as `- [ ] path:line`, and check off every single entry (`updated` or `verified-unchanged`) before concluding.
