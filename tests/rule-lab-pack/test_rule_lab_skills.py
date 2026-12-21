#!/usr/bin/env python3
"""End-to-end unit tests for the six-skill Rule Lab & specialist decision bundle."""

from __future__ import annotations

import ast
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Optional
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "skills"

POLICY_XRAY_PY = SKILLS_DIR / "policy-xray" / "scripts" / "policy_xray.py"
BAKEOFF_GATE_PY = SKILLS_DIR / "invariant-cascade-bakeoff" / "scripts" / "bakeoff_gate.py"
DATASET_GATE_PY = SKILLS_DIR / "counterfactual-data-engine" / "scripts" / "dataset_gate.py"
COLDSTART_AUDIT_PY = SKILLS_DIR / "pairwise-coldstart-interview" / "scripts" / "coldstart_audit.py"
COMPARE_PY = SKILLS_DIR / "next-experiment" / "scripts" / "compare.py"
BLOCKERS_PY = SKILLS_DIR / "next-experiment" / "scripts" / "blockers.py"

RULE_LAB_SKILLS = (
    "pairwise-coldstart-interview",
    "counterfactual-data-engine",
    "policy-xray",
    "invariant-cascade-bakeoff",
    "next-experiment",
    "craft-lab",
)

# Same encoded domain-neutrality word lists enforced in specialist-workshop.
_REPO_WIDE_ENCODED_WORDS = (
    "dm94ZWw=",
    "dm94ZWxz",
    "bWFjaGluaW5n",
    "Y2Fk",
    "bWFudWZhY3R1cmluZw==",
    "cG9ja2V0",
    "cG9ja2V0cw==",
    "bWlsbGluZw==",
    "d29ya3BpZWNl",
    "c3BpbmRsZQ==",
    "ZW5kbWlsbA==",
    "YmFsbG5vc2U=",
    "dG9vbHBhdGg=",
    "M2Q=",
    "Y25j",
    "Z2NvZGU=",
    "bGF0aGU=",
    "ZHJpbGxpbmc=",
    "cm91Z2hpbmc=",
    "YmlsbGV0",
    "Y2h1Y2s=",
    "Y2xhbXBpbmc=",
    "Y29sbGV0",
    "Y2hhbWZlcg==",
    "ZmlsbGV0",
    "c3RlcG92ZXI=",
    "c3RlcGRvd24=",
    "ZmVlZHJhdGU=",
    "cGx1bmdl",
)

_V6_EXTRA_ENCODED_WORDS = (
    "Zml4dHVyZQ==",
    "Zml4dHVyZXM=",
    "c3VyZmFjZQ==",
    "c3VyZmFjZXM=",
    "d2FsbA==",
    "d2FsbHM=",
    "Zmxvb3I=",
    "Zmxvb3Jz",
    "dG9vbA==",
    "dG9vbHM=",
    "Y3V0",
    "Y3V0cw==",
    "Z2VvbWV0cmlj",
    "Z2VvbWV0cnk=",
    "c3BhdGlhbA==",
)

_PRIVACY_ENCODED_REGEX_TOKENS = (
    "L1VzZXJzLw==",
    "L1ZvbHVtZXMv",
    "fi9wZXJzLw==",
    "QzpcXFVzZXJz",
    "d29yayBtb2RlbHM=",
    "bG93ZXIgbW9kZWxz",
    "d2VhayBtb2RlbHM=",
    "Y2Mtc2tpbGxz",
    "cm94aXE=",
    "aW50ZXJqZWN0",
    "Uk9YLQ==",
    "SGFkcmlhbg==",
    "XGJpdnlcYg==",
    "ZGVtYW5kLXRlc3Q=",
)


def run_isolated_py(
    script: Path,
    *args: str,
    stdin_text: Optional[str] = None,
    cwd: Optional[Path] = None,
) -> tuple[int, str, str, Optional[dict]]:
    proc = subprocess.run(
        [sys.executable, "-IS", "-B", str(script), *args],
        cwd=str(cwd) if cwd else None,
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=20,
    )
    out = proc.stdout.strip()
    parsed = None
    if out.startswith("{"):
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError:
            parsed = None
    return proc.returncode, out, proc.stderr.strip(), parsed


class BakeoffGateTests(unittest.TestCase):
    def test_demos_and_occam_claim_consistency(self) -> None:
        code, _, _, bad = run_isolated_py(BAKEOFF_GATE_PY, "--demo", "--json")
        self.assertEqual(code, 2)
        self.assertIsNotNone(bad)
        self.assertFalse(bad["passed"])
        self.assertEqual(bad["occam_winner"], "tier2")

        code, _, _, clean = run_isolated_py(BAKEOFF_GATE_PY, "--demo-clean", "--json")
        self.assertEqual(code, 0)
        self.assertIsNotNone(clean)
        self.assertTrue(clean["passed"])
        self.assertEqual(clean["occam_winner"], "tier2")
        self.assertTrue(clean["claim_accepted"])

        # Claiming a dominated simpler tier (--claim tier0 when occam_winner == tier2) must fail closed (exit 2).
        code_dom, _, _, dom_rep = run_isolated_py(BAKEOFF_GATE_PY, "--demo-clean", "--claim", "tier0", "--json")
        self.assertEqual(code_dom, 2)
        self.assertFalse(dom_rep["passed"])
        self.assertFalse(dom_rep["claim_accepted"])
        self.assertTrue(any("dominated by admissible occam_winner tier2" in r for r in dom_rep["refusal_reasons"]))

    def test_exact_seed_invariant_bootstrap_two_group_ci_and_huge_int(self) -> None:
        # 7 groups where tier1=[.25,.25,1,1,1,1,1] vs tier0=.5: exact P(mean<=0) = 19168/823543 = 0.023275 < 0.025.
        # Must produce identical ci95_low > 0 and exit 0 across different RNG seeds.
        t1_scores = [0.25, 0.25, 1.0, 1.0, 1.0, 1.0, 1.0]
        rows7 = "\n".join(
            json.dumps(
                {
                    "group_id": f"g-{i}",
                    "tiers": {
                        "tier0": {"score": 0.5, "violations": 0, "latency_ms": 0.1},
                        "tier1": {"score": s, "violations": 0, "latency_ms": 0.2},
                        "tier2": {"score": s, "violations": 0, "latency_ms": 0.5},
                        "tier3": {"score": s, "violations": 0, "latency_ms": 2.0},
                    },
                }
            )
            for i, s in enumerate(t1_scores)
        )
        rc_s1, _, _, rep_s1 = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--claim", "tier1", "--seed", "1", "--json", stdin_text=rows7
        )
        rc_s2, _, _, rep_s2 = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--claim", "tier1", "--seed", "2", "--json", stdin_text=rows7
        )
        self.assertEqual(rc_s1, 0)
        self.assertEqual(rc_s2, 0)
        self.assertEqual(rep_s1["occam_comparisons"], rep_s2["occam_comparisons"])

        # 2 groups with diffs [-0.4, +0.6] (mean +0.10, but ci95_low < 0) must NOT promote tier1.
        rows2 = "\n".join(
            json.dumps(
                {
                    "group_id": f"pair-{i}",
                    "tiers": {
                        "tier0": {"score": 0.5, "violations": 0, "latency_ms": 0.1},
                        "tier1": {"score": s, "violations": 0, "latency_ms": 0.2},
                        "tier2": {"score": 0.5, "violations": 0, "latency_ms": 0.5},
                        "tier3": {"score": 0.5, "violations": 0, "latency_ms": 2.0},
                    },
                }
            )
            for i, s in enumerate([0.1, 1.1])
        )
        rc_two, _, _, rep_two = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--claim", "tier1", "--json", stdin_text=rows2
        )
        self.assertEqual(rc_two, 2)
        self.assertEqual(rep_two["occam_winner"], "tier0")

        # 400-digit integer must fail schema validation cleanly with exit 2 (never OverflowError exit 1).
        huge_int = "9" * 400
        huge_line = (
            '{"group_id":"g1","tiers":{"tier0":{"score":'
            + huge_int
            + ',"violations":0,"latency_ms":0.1},"tier1":{"score":0.5,"violations":0,"latency_ms":0.1},'
            '"tier2":{"score":0.5,"violations":0,"latency_ms":0.1},"tier3":{"score":0.5,"violations":0,"latency_ms":0.1}}}\n'
        )
        rc_huge, _, _, rep_huge = run_isolated_py(BAKEOFF_GATE_PY, "-", "--json", stdin_text=huge_line)
        self.assertEqual(rc_huge, 2)
        self.assertFalse(rep_huge["passed"])

        # Pairwise diff overflow [-1e308, 1e308] must fail closed cleanly with exit 2 (never OverflowError exit 1).
        extreme_rows = "\n".join(
            json.dumps(
                {
                    "group_id": gid,
                    "tiers": {
                        "tier0": {"score": -1e308, "violations": 0, "latency_ms": 0.0},
                        "tier1": {"score": 1e308, "violations": 0, "latency_ms": 0.0},
                        "tier2": {"score": 1e308, "violations": 0, "latency_ms": 0.0},
                        "tier3": {"score": 1e308, "violations": 0, "latency_ms": 0.0},
                    },
                }
            )
            for gid in ("a", "b")
        )
        rc_ext, _, _, rep_ext = run_isolated_py(BAKEOFF_GATE_PY, "-", "--json", stdin_text=extreme_rows)
        self.assertEqual(rc_ext, 2)
        self.assertFalse(rep_ext["passed"])
        self.assertTrue(any("NUMERIC_RANGE_OVERFLOW" in r for r in rep_ext["refusal_reasons"]))

        # Exact integer precision above 2**53: scores [N, N+1, N, N] with N=2**53+1 have true lift 1 (< min-lift 2).
        big_n = (1 << 53) + 1
        rows_big_n = "\n".join(
            json.dumps(
                {
                    "group_id": gid,
                    "tiers": {
                        "tier0": {"score": big_n, "violations": 0, "latency_ms": 0.0},
                        "tier1": {"score": big_n + 1, "violations": 0, "latency_ms": 0.0},
                        "tier2": {"score": big_n, "violations": 0, "latency_ms": 0.0},
                        "tier3": {"score": big_n, "violations": 0, "latency_ms": 0.0},
                    },
                }
            )
            for gid in ("g1", "g2")
        )
        rc_bn, _, _, rep_bn = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--claim", "tier1", "--min-lift", "2", "--json", stdin_text=rows_big_n
        )
        self.assertEqual(rc_bn, 2)
        self.assertEqual(rep_bn["occam_winner"], "tier0")

        # Conservative inverse-CDF 2.5% bootstrap quantile: 2 groups with tier1=[0.49, 1.0] vs tier0=0.50
        # have 25% negative resamples (-0.01) so ci95_low == -0.01 <= 0 (refuses promotion).
        rows_q = "\n".join(
            json.dumps(
                {
                    "group_id": f"gq-{idx}",
                    "tiers": {
                        "tier0": {"score": 0.50, "violations": 0, "latency_ms": 0.0},
                        "tier1": {"score": t1_s, "violations": 0, "latency_ms": 0.0},
                        "tier2": {"score": 0.50, "violations": 0, "latency_ms": 0.0},
                        "tier3": {"score": 0.50, "violations": 0, "latency_ms": 0.0},
                    },
                }
            )
            for idx, t1_s in enumerate((0.49, 1.0))
        )
        rc_q, _, _, rep_q = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--claim", "tier1", "--json", stdin_text=rows_q
        )
        self.assertEqual(rc_q, 2)
        self.assertEqual(rep_q["occam_winner"], "tier0")

    def test_violation_latency_nan_and_simpler_near_tie_refusal(self) -> None:
        # Reject NaN in JSONL input.
        bad_nan = '{"group_id":"g1","tiers":{"tier0":{"score":NaN,"violations":0,"latency_ms":0.1},"tier1":{"score":0.5,"violations":0,"latency_ms":0.1},"tier2":{"score":0.6,"violations":0,"latency_ms":0.2},"tier3":{"score":0.7,"violations":0,"latency_ms":1.0}}}\n'
        code, _, _, body = run_isolated_py(BAKEOFF_GATE_PY, "-", "--json", stdin_text=bad_nan)
        self.assertEqual(code, 2)
        self.assertFalse(body["passed"])

        # Build 8 groups where tier0=0.80, tier1=0.886 (not promoted if min_lift=0.09, wait: let min_lift=0.02:
        # tier0=0.880, tier1=0.892 (+0.012 < 0.02 so tier1 doesn't beat tier0), tier2=0.903 (+0.023 vs tier0,
        # but only +0.011 < 0.02 vs simpler admissible tier1!)).
        # Both occam_winner and --claim must agree that tier2 cannot skip past simpler admissible tier1.
        rows = []
        for idx in range(8):
            rows.append(
                json.dumps(
                    {
                        "group_id": f"g-{idx}",
                        "tiers": {
                            "tier0": {"score": 0.880, "violations": 0, "latency_ms": 0.01},
                            "tier1": {"score": 0.892, "violations": 0, "latency_ms": 0.02},
                            "tier2": {"score": 0.903, "violations": 0, "latency_ms": 0.40},
                            "tier3": {"score": 0.960, "violations": 1, "latency_ms": 8.00},
                        },
                    }
                )
            )
        payload = "\n".join(rows) + "\n"
        code, _, _, rep = run_isolated_py(BAKEOFF_GATE_PY, "-", "--min-lift", "0.02", "--json", stdin_text=payload)
        self.assertEqual(code, 0)
        self.assertEqual(rep["occam_winner"], "tier0")
        self.assertFalse(rep["tiers"]["tier3"]["admissible"])

        # Claiming the computed occam_winner always succeeds; claiming tier2 or disqualified tier3 exits 2.
        code_ok, _, _, _ = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--min-lift", "0.02", "--claim", "tier0", "--json", stdin_text=payload
        )
        self.assertEqual(code_ok, 0)

        code_t2, _, _, _ = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--min-lift", "0.02", "--claim", "tier2", "--json", stdin_text=payload
        )
        self.assertEqual(code_t2, 2)

        code_t3, _, _, _ = run_isolated_py(
            BAKEOFF_GATE_PY, "-", "--min-lift", "0.02", "--claim", "tier3", "--json", stdin_text=payload
        )
        self.assertEqual(code_t3, 2)


class DatasetGateTests(unittest.TestCase):
    def test_demos_and_continuous_floats_vs_id_memorization(self) -> None:
        code, _, _, bad = run_isolated_py(DATASET_GATE_PY, "--demo", "--json")
        self.assertEqual(code, 2)
        codes = {v["code"] for v in bad["violations"]}
        self.assertEqual(
            codes,
            {
                "GROUP_SPLIT_LEAKAGE",
                "HIGH_CARDINALITY_MEMORIZATION",
                "CANDIDATE_BLIND_FEATURES",
                "OVER_ZEALOUS_GUARD_FALSE_VETO",
            },
        )

        code, _, _, clean = run_isolated_py(DATASET_GATE_PY, "--demo-clean", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(clean["passed"])

        # 10 rows with unique continuous float measurements (cpu_load, queue_ms) and unique non-ID integer counts
        # MUST pass (0 false positives), whereas adding an integer `request_id` column MUST fail with exit 2.
        base_rows = []
        for idx in range(10):
            base_rows.append(
                {
                    "group_id": f"fam-{idx // 2}",
                    "state_features": {
                        "cpu_load": round(0.1379 * (idx + 1), 6),
                        "queue_bytes": 1024 + 73 * idx,
                    },
                    "candidates": [
                        {
                            "id": "fast",
                            "features": {"headroom": 0.40 - 0.01 * idx},
                            "admissible": True,
                            "verified_good": True,
                        },
                        {
                            "id": "slow",
                            "features": {"headroom": 0.10 - 0.01 * idx},
                            "admissible": True,
                            "verified_good": False,
                        },
                    ],
                }
            )
        clean_jsonl = "\n".join(json.dumps(r) for r in base_rows) + "\n"
        code, _, _, body = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=clean_jsonl)
        self.assertEqual(code, 0, msg=str(body))
        self.assertTrue(body["passed"])

        for idx, r in enumerate(base_rows):
            r["state_features"]["request_id"] = 90000 + idx
        id_leak_jsonl = "\n".join(json.dumps(r) for r in base_rows) + "\n"
        code2, _, _, body2 = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=id_leak_jsonl)
        self.assertEqual(code2, 2)
        self.assertEqual(body2["metrics"]["high_cardinality_fields"], ["request_id"])

        # Vacuous single-empty-candidate row must fail closed with exit 2.
        vacuous_row = '{"group_id":"g","state_features":{},"candidates":[{}]}\n'
        rc_vac, _, _, body_vac = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=vacuous_row)
        self.assertEqual(rc_vac, 2)
        self.assertFalse(body_vac["passed"])

        # Single-candidate non-empty rows without counterfactual alternatives or verified positives must also fail closed.
        no_cf = (
            '{"group_id":"g1","state_features":{"load":1},"candidates":[{"id":"a","features":{"x":1},"admissible":true,"verified_good":false}]}\n'
        )
        rc_nocf, _, _, body_nocf = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=no_cf)
        self.assertEqual(rc_nocf, 2)
        nocf_codes = {v["code"] for v in body_nocf["violations"]}
        self.assertIn("INSUFFICIENT_COUNTERFACTUAL_COVERAGE", nocf_codes)
        self.assertIn("ZERO_VERIFIED_POSITIVES", nocf_codes)

        # Timestamp / sequence / overflowing-int detection.
        for idx, r in enumerate(base_rows):
            r["state_features"].pop("request_id", None)
            r["state_features"]["created_at"] = 1_700_000_000 + idx * 60
        ts_jsonl = "\n".join(json.dumps(r) for r in base_rows) + "\n"
        rc_ts, _, _, body_ts = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=ts_jsonl)
        self.assertEqual(rc_ts, 2)
        self.assertEqual(body_ts["metrics"]["high_cardinality_fields"], ["created_at"])

        huge_ds = (
            '{"group_id":"g1","state_features":{"load":'
            + ("9" * 400)
            + '},"candidates":[{"id":"a","admissible":true,"verified_good":true}]}\n'
        )
        rc_hds, _, _, _ = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=huge_ds)
        self.assertEqual(rc_hds, 2)

        # 1) One admissible + one inadmissible candidate with `1` vs `1.0` zero numeric variance must fail closed.
        one_adm_zero_var = (
            '{"group_id":"g","state_features":{"x":1},"candidates":['
            '{"id":"a","admissible":true,"verified_good":true,"x":1},'
            '{"id":"b","admissible":false,"x":1.0}]}\n'
        )
        rc_oaz, _, _, rep_oaz = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=one_adm_zero_var)
        self.assertEqual(rc_oaz, 2)
        oaz_codes = {v["code"] for v in rep_oaz["violations"]}
        self.assertIn("INSUFFICIENT_COUNTERFACTUAL_COVERAGE", oaz_codes)
        self.assertIn("CANDIDATE_BLIND_FEATURES", oaz_codes)

        # 2) Float epoch timestamps (`event_time: 1734567890.5 + 60 * i`) must be caught,
        # while legitimate small continuous floats named `price_index` must NOT false-positive.
        float_ts_rows = []
        price_idx_rows = []
        for i in range(10):
            base_cands = [
                {"id": "a", "features": {"h": 0.4}, "admissible": True, "verified_good": True},
                {"id": "b", "features": {"h": 0.1}, "admissible": True, "verified_good": False},
            ]
            float_ts_rows.append(
                {
                    "group_id": f"g-{i // 2}",
                    "state_features": {"event_time": 1734567890.5 + 60.0 * i, "load": i % 3},
                    "candidates": base_cands,
                }
            )
            price_idx_rows.append(
                {
                    "group_id": f"g-{i // 2}",
                    "state_features": {"price_index": round(1.0317 * (i + 1), 6), "load": i % 3},
                    "candidates": base_cands,
                }
            )
        rc_fts, _, _, rep_fts = run_isolated_py(
            DATASET_GATE_PY, "-", "--json", stdin_text="\n".join(json.dumps(r) for r in float_ts_rows)
        )
        self.assertEqual(rc_fts, 2)
        self.assertIn("event_time", rep_fts["metrics"]["high_cardinality_fields"])

        rc_pidx, _, _, rep_pidx = run_isolated_py(
            DATASET_GATE_PY, "-", "--json", stdin_text="\n".join(json.dumps(r) for r in price_idx_rows)
        )
        self.assertEqual(rc_pidx, 0, msg=str(rep_pidx))
        self.assertTrue(rep_pidx["passed"])

        # 3) Duplicate candidate IDs within a record must fail schema validation (exit 2).
        dup_cid = (
            '{"group_id":"g1","state_features":{"load":1},"candidates":['
            '{"id":"same","features":{"x":1},"admissible":true,"verified_good":true},'
            '{"id":"same","features":{"x":2},"admissible":true,"verified_good":false}]}\n'
        )
        rc_dcid, _, _, _ = run_isolated_py(DATASET_GATE_PY, "-", "--json", stdin_text=dup_cid)
        self.assertEqual(rc_dcid, 2)

        # 4) 64-bit integer IDs above 2**53 (`request_id = 10**18 + i`) must NOT collapse to 1e18 float.
        snowflake_rows = []
        for i in range(8):
            snowflake_rows.append(
                {
                    "group_id": f"g-{i // 2}",
                    "state_features": {"request_id": (10**18) + i, "load": i % 2},
                    "candidates": [
                        {"id": "a", "features": {"h": 0.5}, "admissible": True, "verified_good": True},
                        {"id": "b", "features": {"h": 0.2}, "admissible": True, "verified_good": False},
                    ],
                }
            )
        rc_sf, _, _, rep_sf = run_isolated_py(
            DATASET_GATE_PY, "-", "--json", stdin_text="\n".join(json.dumps(r) for r in snowflake_rows)
        )
        self.assertEqual(rc_sf, 2)
        self.assertIn("request_id", rep_sf["metrics"]["high_cardinality_fields"])


class ColdstartAuditTests(unittest.TestCase):
    def test_demos_and_bool_int_strictness(self) -> None:
        code, _, _, bad = run_isolated_py(COLDSTART_AUDIT_PY, "--demo", "--json")
        self.assertEqual(code, 2)
        self.assertFalse(bad["passed"])
        self.assertEqual(bad["violations"][0]["code"], "CONTRADICTED_HARD_VETO")

        code, _, _, clean = run_isolated_py(COLDSTART_AUDIT_PY, "--demo-clean", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(clean["passed"])

        # Ensure integer `1` does NOT falsely match boolean `True` in hard_veto predicate checks.
        events = []
        for rnd in range(1, 7):
            events.append(
                {
                    "round": rnd,
                    "context": {"load": "high", "sla_min": 10 * rnd},
                    "card_a": {"archetype": "alpha", "features": {"retries": 1, "cap": 4 + rnd, "unsafe_flag": False}},
                    "card_b": {"archetype": "alpha", "features": {"retries": 2, "cap": 4 + rnd, "unsafe_flag": False}},
                    "choice": "A",
                    "tag": None,
                    "veto_predicate": None,
                }
            )
        events.append(
            {
                "round": 7,
                "context": {"load": "high", "sla_min": 70},
                "card_a": {"archetype": "beta", "features": {"retries": 1, "cap": 12, "unsafe_flag": True}},
                "card_b": {"archetype": "beta", "features": {"retries": 2, "cap": 14, "unsafe_flag": True}},
                "choice": "pass_both",
                "tag": "hard_veto",
                "veto_predicate": {"field": "retries", "value": True},
            }
        )
        jsonl = "\n".join(json.dumps(e) for e in events) + "\n"
        code3, _, _, body3 = run_isolated_py(COLDSTART_AUDIT_PY, "-", "--strict-vetoes", "--json", stdin_text=jsonl)
        # Integer `1` never silently matches boolean `True` (0 winner conflicts), AND comparing bool against int
        # in a guard predicate is refused with PREDICATE_TYPE_MISMATCH (exit 2).
        self.assertEqual(code3, 2, msg=str(body3))
        self.assertEqual(body3["hard_veto_audit"][0]["conflicting_winner_count"], 0)
        self.assertEqual(body3["controlled_twin_rounds"], 6)
        self.assertTrue(any(v["code"] == "PREDICATE_TYPE_MISMATCH" for v in body3["violations"]))

    def test_duplicate_pairs_twin_archetype_and_workshop_event_compat(self) -> None:
        # 5 identical copies (even with distinct round numbers) must fail INSUFFICIENT_DISTINCT_PAIRS (exit 2).
        dup_pair_events = [
            {
                "round": rnd,
                "context": {"load": "high"},
                "card_a": {"archetype": "alpha", "features": {"cap": 4}},
                "card_b": {"archetype": "beta", "features": {"cap": 8}},
                "choice": "A",
                "tag": None,
                "veto_predicate": None,
            }
            for rnd in range(1, 6)
        ]
        rc_dup_p, _, _, rep_dup_p = run_isolated_py(
            COLDSTART_AUDIT_PY, "-", "--json", stdin_text="\n".join(json.dumps(e) for e in dup_pair_events)
        )
        self.assertEqual(rc_dup_p, 2)
        self.assertEqual(rep_dup_p["violations"][0]["code"], "INSUFFICIENT_DISTINCT_PAIRS")

        # Duplicate round IDs must fail DUPLICATE_ROUND_ID (exit 2).
        dup_round_events = []
        for idx in range(5):
            dup_round_events.append(
                {
                    "round": 1 if idx < 2 else idx + 1,
                    "context": {"sla": 10 + idx},
                    "card_a": {"archetype": "alpha", "features": {"cap": 4 + idx}},
                    "card_b": {"archetype": "alpha", "features": {"cap": 8 + idx}},
                    "choice": "A",
                }
            )
        rc_dup_r, _, _, rep_dup_r = run_isolated_py(
            COLDSTART_AUDIT_PY, "-", "--json", stdin_text="\n".join(json.dumps(e) for e in dup_round_events)
        )
        self.assertEqual(rc_dup_r, 2)
        self.assertTrue(any(v["code"] == "DUPLICATE_ROUND_ID" for v in rep_dup_r["violations"]))

        # Changing BOTH archetype AND 1 feature is a 2-factor change (0 controlled twins),
        # and Specialist Workshop InterviewEvent schema (round_index, descriptors, dose_params, pick_a, tags) works natively.
        ws_events = []
        for r_idx in range(1, 7):
            ws_events.append(
                {
                    "event_id": f"ev_{r_idx:03d}",
                    "pair_id": f"pair_{r_idx:03d}",
                    "round_index": r_idx,
                    "phase": "phase_1_space_filling",
                    "context_id": f"ctx_{r_idx}",
                    "group_id": f"grp_{r_idx}",
                    "context": {"backlog": "high", "sla_min": 5 * r_idx},
                    "card_a": {
                        "candidate_id": f"ca_{r_idx}",
                        "archetype": "staggered",
                        "descriptors": {"mode": "deadline"},
                        "dose_params": {"cap": 4.0 + r_idx},
                    },
                    "card_b": {
                        "candidate_id": f"cb_{r_idx}",
                        "archetype": "batched",
                        "descriptors": {"mode": "deadline"},
                        "dose_params": {"cap": 10.0 + r_idx},
                    },
                    "choice": "pick_a",
                    "tags": [],
                }
            )
        ws_events.append(
            {
                "event_id": "ev_007",
                "pair_id": "pair_007",
                "round_index": 7,
                "context": {"backlog": "high", "sla_min": 40},
                "card_a": {
                    "candidate_id": "ca_7",
                    "archetype": "batched",
                    "descriptors": {"mode": "fifo"},
                    "dose_params": {"cap": 32.0},
                },
                "card_b": {
                    "candidate_id": "cb_7",
                    "archetype": "eager",
                    "descriptors": {"mode": "fifo"},
                    "dose_params": {"cap": 40.0},
                },
                "choice": "pass_both",
                "tags": [{"tag_type": "hard_veto_candidate", "feature": "cap", "op": ">=", "value": 30.0}],
            }
        )
        rc_ws, _, _, rep_ws = run_isolated_py(
            COLDSTART_AUDIT_PY,
            "-",
            "--strict-vetoes",
            "--json",
            stdin_text="\n".join(json.dumps(e) for e in ws_events),
        )
        self.assertEqual(rc_ws, 0, msg=str(rep_ws))
        self.assertEqual(rep_ws["controlled_twin_rounds"], 0)
        self.assertEqual(rep_ws["hard_veto_audit"][0]["disposition"], "promoted_to_tier0_guard")

        # Dose-nudge parity with Specialist Workshop: nudging round 1's chosen card_a cap to 32
        # contradicts `cap >= 30.0` (1/6 > 0.02 -> demoted / exit 2 under --strict-vetoes).
        ws_nudged = json.loads(json.dumps(ws_events))
        ws_nudged[0]["tags"] = [{"tag_type": "dose_nudge", "param": "cap", "to_value": 32}]
        rc_dn, _, _, rep_dn = run_isolated_py(
            COLDSTART_AUDIT_PY,
            "-",
            "--strict-vetoes",
            "--json",
            stdin_text="\n".join(json.dumps(e) for e in ws_nudged),
        )
        self.assertEqual(rc_dn, 2)
        self.assertEqual(rep_dn["hard_veto_audit"][0]["disposition"], "demoted_to_soft_feature")

        # Conditional `when_context` parity with Specialist Workshop: round 1 has cap=32 at sla_min=5,
        # while veto `cap >= 30.0` is scoped to `when_context=[{"field":"sla_min","op":"==","value":40}]` -> 0 conflicts!
        ws_ctx_scoped = json.loads(json.dumps(ws_events))
        ws_ctx_scoped[0]["card_a"]["dose_params"]["cap"] = 32.0
        ws_ctx_scoped[-1]["tags"][0]["when_context"] = [{"field": "sla_min", "op": "==", "value": 40}]
        rc_wc, _, _, rep_wc = run_isolated_py(
            COLDSTART_AUDIT_PY,
            "-",
            "--strict-vetoes",
            "--json",
            stdin_text="\n".join(json.dumps(e) for e in ws_ctx_scoped),
        )
        self.assertEqual(rc_wc, 0, msg=str(rep_wc))
        self.assertEqual(rep_wc["hard_veto_audit"][0]["conflicting_winner_count"], 0)
        self.assertEqual(rep_wc["hard_veto_audit"][0]["disposition"], "promoted_to_tier0_guard")

        # Malformed `tag: []` (unhashable list) and `4` vs `4.0` identical pair cards must exit 2 cleanly (never exit 1).
        bad_list_tag = json.loads(json.dumps(ws_events[0]))
        bad_list_tag["tag"] = []
        rc_lt, _, _, _ = run_isolated_py(COLDSTART_AUDIT_PY, "-", "--json", stdin_text=json.dumps(bad_list_tag))
        self.assertEqual(rc_lt, 2)

        same_int_float = json.loads(json.dumps(ws_events))
        same_int_float[0]["card_b"] = {
            "candidate_id": "cb_clone",
            "archetype": "staggered",
            "descriptors": {"mode": "deadline"},
            "dose_params": {"cap": 5},
        }
        same_int_float[0]["card_a"]["dose_params"]["cap"] = 5.0
        rc_if, _, _, rep_if = run_isolated_py(
            COLDSTART_AUDIT_PY, "-", "--json", stdin_text="\n".join(json.dumps(e) for e in same_int_float)
        )
        self.assertEqual(rc_if, 2)
        self.assertTrue(any(v["code"] == "IDENTICAL_PAIR_CARDS" for v in rep_if["violations"]))

        # Repeated `delta=1` dose_nudges on raw cap=10 yield cap=11 (matching Workshop),
        # `dose_params` merges even alongside `features`, and `when_context` bool-vs-int mismatch refuses promotion.
        base5 = [
            {
                "round_index": i,
                "context": {"i": i},
                "card_a": {"candidate_id": f"a{i}", "archetype": "alpha", "features": {"mode": "x"}, "dose_params": {"cap": 10}},
                "card_b": {"candidate_id": f"b{i}", "archetype": "beta", "features": {"mode": "y"}, "dose_params": {"cap": 20}},
                "choice": "pick_a",
                "tags": [],
            }
            for i in range(1, 6)
        ] + [
            {
                "round_index": 6,
                "context": {"i": 6},
                "card_a": {"candidate_id": "a6", "archetype": "alpha", "features": {"mode": "x"}, "dose_params": {"cap": 11}},
                "card_b": {"candidate_id": "b6", "archetype": "beta", "features": {"mode": "y"}, "dose_params": {"cap": 20}},
                "choice": "pass_both",
                "tags": [{"tag_type": "hard_veto_candidate", "feature": "cap", "op": "==", "value": 11}],
            }
        ]

        two_deltas = json.loads(json.dumps(base5))
        two_deltas[0]["tags"] = [
            {"tag_type": "dose_nudge", "param": "cap", "delta": 1},
            {"tag_type": "dose_nudge", "param": "cap", "delta": 1},
        ]
        rc_td, _, _, rep_td = run_isolated_py(
            COLDSTART_AUDIT_PY, "-", "--strict-vetoes", "--json", stdin_text="\n".join(json.dumps(e) for e in two_deltas)
        )
        self.assertEqual(rc_td, 2)
        self.assertEqual(rep_td["hard_veto_audit"][0]["conflicting_winner_count"], 1)

        both_feat_dose = json.loads(json.dumps(base5))
        both_feat_dose[0]["card_a"]["dose_params"]["cap"] = 11
        rc_bfd, _, _, rep_bfd = run_isolated_py(
            COLDSTART_AUDIT_PY, "-", "--strict-vetoes", "--json", stdin_text="\n".join(json.dumps(e) for e in both_feat_dose)
        )
        self.assertEqual(rc_bfd, 2)
        self.assertEqual(rep_bfd["hard_veto_audit"][0]["conflicting_winner_count"], 1)

        bool_ctx_mismatch = json.loads(json.dumps(both_feat_dose))
        bool_ctx_mismatch[-1]["tags"][0]["when_context"] = [{"field": "i", "op": "==", "value": True}]
        rc_bcm, _, _, rep_bcm = run_isolated_py(
            COLDSTART_AUDIT_PY, "-", "--strict-vetoes", "--json", stdin_text="\n".join(json.dumps(e) for e in bool_ctx_mismatch)
        )
        self.assertEqual(rc_bcm, 2)
        self.assertTrue(any(v["code"] == "PREDICATE_TYPE_MISMATCH" for v in rep_bcm["violations"]))


class PolicyXRayAndPipelineCeilingTests(unittest.TestCase):
    def test_xray_and_ceiling_demos_and_custom_policies(self) -> None:
        code_bad, _, _, rep_bad = run_isolated_py(POLICY_XRAY_PY, "xray", "--demo", "--json")
        self.assertEqual(code_bad, 2)
        self.assertIsNotNone(rep_bad)
        self.assertFalse(rep_bad["passed"])

        code_ok, _, _, rep_ok = run_isolated_py(POLICY_XRAY_PY, "xray", "--demo-clean", "--json")
        self.assertEqual(code_ok, 0)
        self.assertIsNotNone(rep_ok)
        self.assertTrue(rep_ok["passed"])

        c_bad, _, _, crep_bad = run_isolated_py(POLICY_XRAY_PY, "ceiling", "--demo", "--json")
        self.assertEqual(c_bad, 2)
        self.assertIsNotNone(crep_bad)
        self.assertFalse(crep_bad["passed"])

        c_ok, _, _, crep_ok = run_isolated_py(POLICY_XRAY_PY, "ceiling", "--demo-clean", "--json")
        self.assertEqual(c_ok, 0)
        self.assertIsNotNone(crep_ok)
        self.assertTrue(crep_ok["passed"])

        buggy_src = (
            "LIMIT = 20\n\n"
            "def _scaled(x: float) -> float:\n"
            "    return 2 * x + 4\n\n"
            "def decide(row: dict) -> str:\n"
            "    if row['load'] > 100 and row['load'] < 50:\n"
            "        return 'CRITICAL'\n"
            "    if _scaled(row['load']) >= LIMIT and row['load'] < 12:\n"
            "        return 'CRITICAL'\n"
            "    if row['load'] >= 12:\n"
            "        return ' ELEVATED'.strip()\n"
            "    return 'NORMAL'\n"
        )
        clean_src = (
            "LIMIT = 20\n\n"
            "def decide(row: dict) -> str:\n"
            "    if 2 * row['load'] + 4 >= 28:\n"
            "        return 'CRITICAL'\n"
            "    if 2 * row['load'] + 4 >= LIMIT:\n"
            "        return 'ELEVATED'\n"
            "    return 'NORMAL'\n"
        )
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tdir = Path(tmp)
                buggy_py = tdir / "policy_buggy.py"
                buggy_py.write_text(buggy_src, encoding="utf-8")
                rc, _, _, custom_bad = run_isolated_py(
                    POLICY_XRAY_PY,
                    "xray",
                    str(buggy_py),
                    "--fn",
                    "decide",
                    "--action-order",
                    "NORMAL,ELEVATED,CRITICAL",
                    "--monotone",
                    "load:asc",
                    "--json",
                )
                clean_py = tdir / "policy_clean.py"
                clean_py.write_text(clean_src, encoding="utf-8")
                rc2, _, _, custom_ok = run_isolated_py(
                    POLICY_XRAY_PY,
                    "xray",
                    str(clean_py),
                    "--fn",
                    "decide",
                    "--action-order",
                    "NORMAL,ELEVATED,CRITICAL",
                    "--monotone",
                    "load:asc",
                    "--json",
                )
        except OSError:
            # Read-only sandbox fallback via stdin '-'.
            rc, _, _, custom_bad = run_isolated_py(
                POLICY_XRAY_PY,
                "xray",
                "-",
                "--fn",
                "decide",
                "--action-order",
                "NORMAL,ELEVATED,CRITICAL",
                "--monotone",
                "load:asc",
                "--json",
                stdin_text=buggy_src,
            )
            rc2, _, _, custom_ok = run_isolated_py(
                POLICY_XRAY_PY,
                "xray",
                "-",
                "--fn",
                "decide",
                "--action-order",
                "NORMAL,ELEVATED,CRITICAL",
                "--monotone",
                "load:asc",
                "--json",
                stdin_text=clean_src,
            )
        self.assertEqual(rc, 2)
        self.assertFalse(custom_bad["passed"])
        self.assertEqual(rc2, 0, msg=str(custom_ok))
        self.assertTrue(custom_ok["passed"])

    def test_xray_float_absorption_assert_mutated_const_and_truthiness_order(self) -> None:
        # 1) Float absorption `(x + 1e12) - 1e12 == 0 and x > 0.00001` must fail closed (unharvested -> exit 2).
        absorb_src = (
            "def f(x: float) -> str:\n"
            "    if (x + 1e12) - 1e12 == 0 and x > 0.00001:\n"
            "        return 'A'\n"
            "    if x > 0.001:\n"
            "        return 'B'\n"
            "    if x > 0:\n"
            "        return 'B'\n"
            "    return 'A'\n"
        )
        rc_abs, _, _, rep_abs = run_isolated_py(
            POLICY_XRAY_PY,
            "xray",
            "-",
            "--fn",
            "f",
            "--action-order",
            "A,B",
            "--monotone",
            "x:asc",
            "--json",
            stdin_text=absorb_src,
        )
        self.assertEqual(rc_abs, 2)
        self.assertFalse(rep_abs["passed"])
        self.assertTrue(len(rep_abs["unharvested_conditions"]) >= 1)

        # 2) `assert x != 17` must harvest `17` and fail totality with AssertionError (exit 2).
        assert_src = (
            "def f(x: int) -> str:\n"
            "    assert x != 17\n"
            "    return 'OK' if x > 0 else 'NO'\n"
        )
        rc_ast, _, _, rep_ast = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=assert_src
        )
        self.assertEqual(rc_ast, 2)
        self.assertFalse(rep_ast["passed"])
        self.assertTrue(any("AssertionError" in e["error"] for e in rep_ast["totality_errors"]))

        # 3) Mutated module constant `LIMIT = 20; LIMIT += 30` resolves post-init `50` (not stale `20`).
        mut_const_src = (
            "LIMIT = 20\n"
            "LIMIT += 30\n\n"
            "def decide(x: int) -> str:\n"
            "    if x >= LIMIT and x < 40:\n"
            "        return 'IMPOSSIBLE'\n"
            "    if x >= LIMIT:\n"
            "        return 'HIGH'\n"
            "    return 'LOW'\n"
        )
        rc_mc, _, _, rep_mc = run_isolated_py(
            POLICY_XRAY_PY,
            "xray",
            "-",
            "--fn",
            "decide",
            "--action-order",
            "LOW,HIGH,IMPOSSIBLE",
            "--json",
            stdin_text=mut_const_src,
        )
        # With true LIMIT=50, `x >= 50 and x < 40` is caught as a dead branch (whereas stale LIMIT=20 would miss 50).
        self.assertEqual(rc_mc, 2)
        self.assertIn(50, rep_mc["axes"][0]["thresholds"])
        self.assertEqual(rep_mc["dead_branch_lines"], [6])

        # 4) Truthiness check BEFORE numeric comparison (`if not row['count'] ... if row['count'] > 5`)
        # must include 0 on the numeric axis and catch the non-monotone cliff at count=0.
        truthy_first_src = (
            "def decide(row: dict) -> str:\n"
            "    if not row['count'] or row.get('vip', False):\n"
            "        return 'HIGH'\n"
            "    if row['count'] > 5:\n"
            "        return 'MID'\n"
            "    return 'LOW'\n"
        )
        rc_tf, _, _, rep_tf = run_isolated_py(
            POLICY_XRAY_PY,
            "xray",
            "-",
            "--fn",
            "decide",
            "--action-order",
            "LOW,MID,HIGH",
            "--monotone",
            "count:asc",
            "--json",
            stdin_text=truthy_first_src,
        )
        self.assertEqual(rc_tf, 2)
        self.assertFalse(rep_tf["passed"])
        count_ax = next(a for a in rep_tf["axes"] if a["name"] == "count")
        self.assertIn(0, count_ax["thresholds"])
        self.assertTrue(len(rep_tf["non_monotone_cliffs"]) >= 1)

        # 5) Zero-divisor inside return expression (`return 1 // (x - 17)`), missing dict key (`"vip" in row`),
        # integer-only empty open interval (`def f(x: int): return "B" if 0 < x < 1 else "A"`),
        # `SystemExit(0)` trap, decorator rejection, and mixed `.lower()` vs raw string comparison.
        zdiv_src = "def f(x: int):\n    return 1 // (x - 17)\n"
        rc_zd, _, _, rep_zd = run_isolated_py(POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=zdiv_src)
        self.assertEqual(rc_zd, 2)
        self.assertTrue(any("ZeroDivisionError" in e["error"] for e in rep_zd["totality_errors"]))

        opt_key_src = "def f(row):\n    return 'A' if 'vip' in row else None\n"
        rc_ok, _, _, rep_ok = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--action-order", "A", "--json", stdin_text=opt_key_src
        )
        self.assertEqual(rc_ok, 2)
        self.assertTrue(len(rep_ok["totality_errors"]) >= 1)

        int_gap_src = "def f(x: int) -> str:\n    return 'B' if 0 < x < 1 else 'A'\n"
        rc_ig, _, _, rep_ig = run_isolated_py(POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=int_gap_src)
        self.assertEqual(rc_ig, 2)
        # Ternary IfExp condition is harvested, or verify if-statement dead branch on `x: int`:
        int_if_src = "def f(x: int) -> str:\n    if 0 < x < 1:\n        return 'B'\n    return 'A'\n"
        rc_iif, _, _, rep_iif = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=int_if_src
        )
        self.assertEqual(rc_iif, 2)
        self.assertEqual(rep_iif["dead_branch_lines"], [3])

        sysexit_src = "def f(x: int) -> str:\n    if x > 5:\n        raise SystemExit(0)\n    return 'A'\n"
        rc_se, _, _, rep_se = run_isolated_py(POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=sysexit_src)
        self.assertEqual(rc_se, 2)
        self.assertTrue(any("SystemExit" in e["error"] for e in rep_se["totality_errors"]))

        deco_src = (
            "def _shift(fn):\n"
            "    return lambda x: fn(x + 100)\n\n"
            "@_shift\n"
            "def decide(x: int):\n"
            "    if x > 5:\n"
            "        return 'HIGH'\n"
            "    return None\n"
        )
        rc_dec, _, _, rep_dec = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "decide", "--json", stdin_text=deco_src
        )
        self.assertEqual(rc_dec, 2)
        self.assertTrue(any("decorator" in u for u in rep_dec["unharvested_conditions"]))

        mixed_case_src = (
            "def decide(tier: str):\n"
            "    if tier.lower() == 'gold':\n"
            "        if tier == 'gold':\n"
            "            return 'ALLOW'\n"
            "        return None\n"
            "    return 'DENY'\n"
        )
        rc_mc2, _, _, rep_mc2 = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "decide", "--json", stdin_text=mixed_case_src
        )
        self.assertEqual(rc_mc2, 2)
        self.assertTrue(len(rep_mc2["totality_errors"]) >= 1)
        self.assertTrue(any("mixed raw and normalized string views" in u for u in rep_mc2["unharvested_conditions"]))

        # 6) Conflicting 2-arg `.get` defaults on missing key `{}`, direct input pass-through `return x`,
        # helper parameter shadowing module constant, simultaneous tuple swap `a, b = b, a`,
        # and deep AST RecursionError emitting clean JSON with exit 2.
        two_gets_src = (
            "def f(row):\n"
            "    assert row.get('vip', True) == row.get('vip', False)\n"
            "    return 'A'\n"
        )
        rc_tg, _, _, rep_tg = run_isolated_py(POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=two_gets_src)
        self.assertEqual(rc_tg, 2)
        self.assertTrue(any("AssertionError" in e["error"] for e in rep_tg["totality_errors"]))

        passthrough_src = "def f(x: int):\n    return x\n"
        rc_pt, _, _, rep_pt = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--action-order=-1,0,1", "--json", stdin_text=passthrough_src
        )
        self.assertEqual(rc_pt, 2)
        self.assertFalse(rep_pt["passed"])

        shadow_src = (
            "threshold = 0.5\n\n"
            "def _over(row, threshold):\n"
            "    return row['risk'] > threshold\n\n"
            "def decide(row):\n"
            "    if _over(row, 0.9):\n"
            "        return 'BLOCK'\n"
            "    if _over(row, 0.6) or row.get('trusted', False):\n"
            "        return 'ALLOW'\n"
            "    return 'REVIEW'\n"
        )
        rc_sh, _, _, rep_sh = run_isolated_py(
            POLICY_XRAY_PY,
            "xray",
            "-",
            "--fn",
            "decide",
            "--action-order",
            "ALLOW,REVIEW,BLOCK",
            "--monotone",
            "risk:asc",
            "--json",
            stdin_text=shadow_src,
        )
        self.assertEqual(rc_sh, 2)
        self.assertTrue(len(rep_sh["non_monotone_cliffs"]) >= 1)

        swap_src = (
            "def decide(row):\n"
            "    a = row['risk']\n"
            "    b = row['score']\n"
            "    a, b = b, a\n"
            "    if b > 0.9:\n"
            "        return 'BLOCK'\n"
            "    if b > 0.6 or a > 10:\n"
            "        return 'ALLOW'\n"
            "    return 'REVIEW'\n"
        )
        rc_sw, _, _, rep_sw = run_isolated_py(
            POLICY_XRAY_PY,
            "xray",
            "-",
            "--fn",
            "decide",
            "--action-order",
            "ALLOW,REVIEW,BLOCK",
            "--monotone",
            "risk:asc",
            "--json",
            stdin_text=swap_src,
        )
        self.assertEqual(rc_sw, 2)
        self.assertTrue(len(rep_sw["non_monotone_cliffs"]) >= 1)

        # Left-to-right RHS tuple evaluation before LHS target binding:
        # `u, b = (a := x), a` propagates `a := x` into sibling RHS element `a` -> `b == x`, catching `b == 17`.
        walrus_tuple_src = (
            "def f(x: int) -> int:\n"
            "    a = 0\n"
            "    u, b = (a := x), a\n"
            "    assert b != 17\n"
            "    return 1\n"
        )
        rc_wt, _, _, rep_wt = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=walrus_tuple_src
        )
        self.assertEqual(rc_wt, 2)
        self.assertTrue(any("AssertionError" in e["error"] for e in rep_wt["totality_errors"]))

        # And `a, b = 1, (a := x)` binds LHS `a = 1` AFTER RHS `(a := x)`, so `a` is 1 while `b` is `x`!
        walrus_lhs_src = (
            "def f(x: int) -> int:\n"
            "    a, b = 1, (a := x)\n"
            "    assert a == 1 and b != 19\n"
            "    return 1\n"
        )
        rc_wl, _, _, rep_wl = run_isolated_py(
            POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=walrus_lhs_src
        )
        self.assertEqual(rc_wl, 2)
        self.assertIn(19, rep_wl["axes"][0]["thresholds"])
        self.assertTrue(any("AssertionError" in e["error"] for e in rep_wl["totality_errors"]))

        deep_src = "CONST = 1" + (" + 1" * 1500) + "\ndef f(x: int) -> int:\n    return 1\n"
        rc_dp, _, _, rep_dp = run_isolated_py(POLICY_XRAY_PY, "xray", "-", "--fn", "f", "--json", stdin_text=deep_src)
        self.assertEqual(rc_dp, 2)
        self.assertIsNotNone(rep_dp)
        self.assertFalse(rep_dp["passed"])

    def test_ceiling_row_and_field_order_invariance(self) -> None:
        # Row-order invariance when stage_states have optional keys ({} in row 0 vs {"x": True} in row 1).
        rec_a = {"stage_states": {"s1": {"x": True}, "s2": {}}, "outcome": "fast"}
        rec_b = {"stage_states": {"s1": {"x": False}, "s2": {"x": False}}, "outcome": "slow"}
        rc_ab, _, _, rep_ab = run_isolated_py(
            POLICY_XRAY_PY,
            "ceiling",
            "-",
            "--max-stage-drop",
            "0.1",
            "--json",
            stdin_text=f"{json.dumps(rec_a)}\n{json.dumps(rec_b)}\n",
        )
        rc_ba, _, _, rep_ba = run_isolated_py(
            POLICY_XRAY_PY,
            "ceiling",
            "-",
            "--max-stage-drop",
            "0.1",
            "--json",
            stdin_text=f"{json.dumps(rec_b)}\n{json.dumps(rec_a)}\n",
        )
        self.assertEqual(rc_ab, rc_ba)
        self.assertEqual(rep_ab["stages"], rep_ba["stages"])

        # Field-order invariance when a dropped field (`a`) and an overwritten field (`b`) share identical upstream values.
        rows_col = [
            {"stage_states": {"s1": {"a": 1, "b": 1}, "s2": {"b": 0}}, "outcome": "pos"},
            {"stage_states": {"s1": {"a": 0, "b": 0}, "s2": {"b": 0}}, "outcome": "neg"},
        ]
        rc_f1, _, _, rep_f1 = run_isolated_py(
            POLICY_XRAY_PY,
            "ceiling",
            "-",
            "--stages",
            "s1:a,b",
            "s2:b",
            "--json",
            stdin_text="\n".join(json.dumps(r) for r in rows_col),
        )
        rc_f2, _, _, rep_f2 = run_isolated_py(
            POLICY_XRAY_PY,
            "ceiling",
            "-",
            "--stages",
            "s1:b,a",
            "s2:b",
            "--json",
            stdin_text="\n".join(json.dumps(r) for r in rows_col),
        )
        self.assertEqual(rc_f1, 0)
        self.assertEqual(rc_f2, 0)
        self.assertEqual(rep_f1["field_rescues"], rep_f2["field_rescues"])
        kinds = {r["field"]: r["kind"] for r in rep_f1["field_rescues"]}
        self.assertEqual(kinds, {"a": "upstream_field_dropped", "b": "stage_feature_collision"})

        # 4-row singleton ID memorization (`{"id": i, "outcome": str(i % 2)}`) must be quarantined (exit 2).
        four_id_rows = "\n".join(json.dumps({"id": i, "outcome": str(i % 2)}) for i in range(4))
        rc_4id, _, _, rep_4id = run_isolated_py(
            POLICY_XRAY_PY, "ceiling", "-", "--stages", "intake:id", "--json", stdin_text=four_id_rows
        )
        self.assertEqual(rc_4id, 2)
        self.assertIn("id", rep_4id["quarantined_fields"])


class NextExperimentAndBundleHygieneTests(unittest.TestCase):
    def test_next_experiment_scripts_isolated(self) -> None:
        for flag in ("--demo", "--demo-clean"):
            rc1, _, _, cmp_rep = run_isolated_py(COMPARE_PY, flag, "--json")
            self.assertEqual(rc1, 0)
            self.assertEqual(cmp_rep["joint_rescues"], 2)

            rc2, _, _, blk_rep = run_isolated_py(BLOCKERS_PY, flag, "--json")
            self.assertEqual(rc2, 0)
            self.assertEqual(blk_rep["keystones"], ["intake"])

        # 3-cohort triangle (`a,a,a,` / `b,b,b,` / `c,c,c,`): pairwise cohort optimal-pair sets overlap,
        # but the 3-way intersection is empty (no single pair is optimal across all 3 cohorts -> diverges=True).
        tri_csv = "request,cohort,blockers,ungraded\na,a,a,\nb,b,b,\nc,c,c,\n"
        rc_tri, _, _, rep_tri = run_isolated_py(BLOCKERS_PY, "-", "--json", stdin_text=tri_csv)
        self.assertEqual(rc_tri, 0)
        self.assertTrue(rep_tri["cohort_second_choice_diverges"])

    def test_python39_runtime_union_safety_and_prose_fallbacks(self) -> None:
        # Ensure zero top-level runtime `A | B` type-union assignments across all bundled scripts (Python 3.9 safe).
        for sname in RULE_LAB_SKILLS:
            sdir = SKILLS_DIR / sname
            skill_txt = (sdir / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("## No-shell / prose-only fallback", skill_txt, f"missing prose fallback in {sname}/SKILL.md")
            for py_file in sorted(sdir.rglob("*.py")):
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for stmt in tree.body:
                    if isinstance(stmt, ast.Assign):
                        for node in ast.walk(stmt.value):
                            self.assertNotIsInstance(
                                node,
                                ast.BitOr,
                                f"{py_file}: top-level runtime BitOr breaks Python 3.9; use typing.Union",
                            )

    def test_domain_neutrality_and_line_budgets(self) -> None:
        repo_words = [base64.b64decode(t).decode("ascii") for t in _REPO_WIDE_ENCODED_WORDS]
        v6_words = [base64.b64decode(t).decode("ascii") for t in _REPO_WIDE_ENCODED_WORDS + _V6_EXTRA_ENCODED_WORDS]
        repo_pat = re.compile(rf"\b(?:{'|'.join(re.escape(w) for w in repo_words)})\b", re.IGNORECASE)
        v6_pat = re.compile(rf"\b(?:{'|'.join(re.escape(w) for w in v6_words)})\b", re.IGNORECASE)

        strict_v6_skills = {
            "pairwise-coldstart-interview",
            "counterfactual-data-engine",
            "policy-xray",
            "invariant-cascade-bakeoff",
            "next-experiment",
        }

        offenses: list[str] = []
        for skill_name in RULE_LAB_SKILLS:
            sdir = SKILLS_DIR / skill_name
            self.assertTrue(sdir.is_dir(), f"missing skill directory: {sdir}")
            skill_md = sdir / "SKILL.md"
            self.assertTrue(skill_md.is_file(), f"missing SKILL.md: {skill_md}")
            line_count = len(skill_md.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(line_count, 85, f"{skill_md} exceeds 85 lines ({line_count})")

            pat = v6_pat if skill_name in strict_v6_skills else repo_pat
            for path in sorted(sdir.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                txt = path.read_text(encoding="utf-8")
                for lineno, line in enumerate(txt.splitlines(), start=1):
                    m = pat.search(line)
                    if m:
                        offenses.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: matched {m.group(0)!r}")

        guide = REPO_ROOT / "rule-lab" / "README.md"
        self.assertTrue(guide.is_file())
        for lineno, line in enumerate(guide.read_text(encoding="utf-8").splitlines(), start=1):
            m = v6_pat.search(line)
            if m:
                offenses.append(f"rule-lab/README.md:{lineno}: matched {m.group(0)!r}")

        self.assertEqual(offenses, [], "Domain-neutrality offenses:\n" + "\n".join(offenses))

    def test_privacy_hygiene_no_private_paths_or_identifiers(self) -> None:
        tokens = [base64.b64decode(t).decode("ascii") for t in _PRIVACY_ENCODED_REGEX_TOKENS]
        priv_pat = re.compile(f"({'|'.join(tokens)})", re.IGNORECASE)
        probe_sample = "# " + "/" + "Users" + "/example/private"
        self.assertIsNotNone(priv_pat.search(probe_sample))

        targets: list[Path] = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "rule-lab" / "README.md",
            REPO_ROOT / ".github" / "workflows" / "ci.yml",
            Path(__file__).resolve(),
        ]
        for skill_name in RULE_LAB_SKILLS:
            targets.extend(
                p
                for p in sorted((SKILLS_DIR / skill_name).rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts
            )

        hits: list[str] = []
        for path in targets:
            txt = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(txt.splitlines(), start=1):
                m = priv_pat.search(line)
                if m:
                    hits.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: matched {m.group(0)!r}")
        self.assertEqual(hits, [], "Privacy hygiene offenses:\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
