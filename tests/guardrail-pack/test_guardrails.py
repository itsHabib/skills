#!/usr/bin/env python3
"""End-to-end unit tests for the execution guardrail skill bundle."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "skills"

VICE_PY = SKILLS_DIR / "bug-vice" / "scripts" / "vice.py"
PIN_PY = SKILLS_DIR / "blast-radius-pin" / "scripts" / "pin.py"
GRID_PY = SKILLS_DIR / "state-grid" / "scripts" / "grid.py"
RATCHET_PY = SKILLS_DIR / "slice-ratchet" / "scripts" / "ratchet.py"
BREAKER_PY = SKILLS_DIR / "blind-breaker" / "scripts" / "breaker.py"


def run_py(script: Path, *args: str, cwd: Path | None = None) -> tuple[int, str, dict | None]:
    proc = subprocess.run(
        [sys.executable, "-B", str(script), *args],
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
    )
    out = proc.stdout.strip()
    parsed = None
    if out.startswith("{"):
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError:
            parsed = None
    return proc.returncode, out, parsed


def init_temp_git_repo(root: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-q"], cwd=str(root), env=env, check=True)


def git_commit_all(root: Path, msg: str = "init") -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "add", "."], cwd=str(root), env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=str(root), env=env, check=True)


class BugViceTests(unittest.TestCase):
    def test_two_strike_revert_and_resolution_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_temp_git_repo(repo)
            app = repo / "calc.py"
            app.write_text("VALUE = 1\n", encoding="utf-8")
            git_commit_all(repo)

            # Passing reproducer is refused cold.
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", "python3 -c 'import sys; sys.exit(0)'")
            self.assertEqual(code, 2)
            self.assertIn("exited 0", body["error"])

            # Missing command (exit 127) and unexecutable command (exit 126) are refused cold.
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", "nonexistent_vice_binary_xyz_123")
            self.assertEqual(code, 2)
            self.assertEqual(body["exit_code"], 127)

            noexec = repo / ".scratch" / "noexec.sh"
            noexec.parent.mkdir(parents=True, exist_ok=True)
            noexec.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            noexec.chmod(0o644)
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", str(noexec))
            self.assertEqual(code, 2)
            self.assertEqual(body["exit_code"], 126)

            # Timeout (exit 124) without --allow-timeout is refused cold.
            hang_cmd = (
                f"'{sys.executable}' -B -c "
                "'import sys, time; sys.stdout.write(\"partial\\n\"); sys.stdout.flush(); time.sleep(3)'"
            )
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--timeout", "1", "--cmd", hang_cmd)
            self.assertEqual(code, 2)
            self.assertEqual(body["exit_code"], 124)
            self.assertIn("--allow-timeout", body["error"])

            # Dirty tree without --allow-dirty is refused.
            app.write_text("VALUE = 99\n", encoding="utf-8")
            repro = f"'{sys.executable}' -B -c 'import calc, sys; sys.exit(0 if calc.VALUE == 42 else 1)'"
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", repro)
            self.assertEqual(code, 2)
            self.assertIn("dirty", body["error"])

            # Restore clean baseline and pin red reproducer.
            app.write_text("VALUE = 1\n", encoding="utf-8")
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", repro)
            self.assertEqual(code, 0)
            self.assertEqual(body["status"], "pinned_red")
            self.assertEqual(body["baseline_repo"], str(repo.resolve()))

            # Re-initializing an active unresolved session without --force is refused.
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", repro)
            self.assertEqual(code, 2)
            self.assertIn("--force", body["error"])

            # Strike 1.
            app.write_text("VALUE = 10\n", encoding="utf-8")
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "VALUE should be 10")
            self.assertEqual(code, 1)
            self.assertEqual(body["strikes"], 1)

            # Strike 2 triggers revert_required (exit 2).
            app.write_text("VALUE = 20\n", encoding="utf-8")
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "VALUE should be 20")
            self.assertEqual(code, 2)
            self.assertEqual(body["status"], "revert_required")

            # Third try without reset is refused.
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "VALUE should be 30")
            self.assertEqual(code, 2)
            self.assertIn("strike limit reached", body["error"])

            # Reset with --revert restores baseline, writes backup patch, and appends ruled-out ledger.
            code, _, body = run_py(
                VICE_PY,
                "reset",
                "--repo",
                str(repo),
                "--revert",
                "--learned",
                "20 did not match expected target 42",
            )
            self.assertEqual(code, 0)
            self.assertEqual(app.read_text(encoding="utf-8"), "VALUE = 1\n")
            self.assertTrue((repo / ".scratch" / "ruled-out.md").is_file())
            backup_patch = Path(body["backup_patch"])
            self.assertTrue(backup_patch.is_file())
            self.assertIn("+VALUE = 20", backup_patch.read_text(encoding="utf-8"))

            # Repeating a ruled-out hypothesis (including Strike 1, not just Strike 2!) is refused.
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "  value should be 10 ")
            self.assertEqual(code, 2)
            self.assertIn("already ruled out", body["error"])
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "  value should be 20 ")
            self.assertEqual(code, 2)
            self.assertIn("already ruled out", body["error"])

            # Timed-out command with --allow-timeout and --force pins exit 124 and preserves ruled_out!
            code, _, body = run_py(
                VICE_PY,
                "init",
                "--repo",
                str(repo),
                "--force",
                "--allow-timeout",
                "--timeout",
                "1",
                "--cmd",
                hang_cmd,
            )
            self.assertEqual(code, 0)
            self.assertEqual(body["baseline_exit_code"], 124)
            self.assertEqual(len(body["ruled_out"]), 2)

            # Re-init real reproducer with --force preserves ruled_out; --clear-ledger clears it.
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--force", "--cmd", repro)
            self.assertEqual(code, 0)
            self.assertEqual(len(body["ruled_out"]), 2)

            app.write_text("VALUE = 77\n", encoding="utf-8")
            subprocess.run(["git", "add", "calc.py"], cwd=str(repo), check=True)
            code, _, _ = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "staged 77")
            self.assertEqual(code, 1)
            code, _, _ = run_py(VICE_PY, "reset", "--repo", str(repo), "--revert", "--learned", "77 failed even when staged")
            self.assertEqual(code, 0)
            self.assertEqual(app.read_text(encoding="utf-8"), "VALUE = 1\n")

            # Real fix resolves cleanly.
            app.write_text("VALUE = 42\n", encoding="utf-8")
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "VALUE must equal 42")
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])
            self.assertEqual(body["status"], "resolved")

            # Calling reset after resolution is refused instead of poisoning ruled_out with the winning fix!
            code, _, body = run_py(VICE_PY, "reset", "--repo", str(repo), "--learned", "accidental reset")
            self.assertEqual(code, 2)
            self.assertIn("already resolved", body["error"])

            # Resolved state allows re-init without --force (and --clear-ledger resets ruled_out).
            app.write_text("VALUE = 1\n", encoding="utf-8")
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--clear-ledger", "--cmd", repro)
            self.assertEqual(code, 0)
            self.assertEqual(body["ruled_out"], [])

    def test_head_drift_worktree_mismatch_and_git_failure_refusals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            repo = Path(tmp1)
            other_repo = Path(tmp2)
            init_temp_git_repo(repo)
            app = repo / "calc.py"
            app.write_text("VALUE = 1\n", encoding="utf-8")
            git_commit_all(repo)

            repro = f"'{sys.executable}' -B -c 'import calc, sys; sys.exit(0 if calc.VALUE == 42 else 1)'"
            code, _, _ = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", repro)
            self.assertEqual(code, 0)

            # Worktree mismatch is refused.
            state_file = repo / ".scratch" / "vice.json"
            code, _, body = run_py(
                VICE_PY, "try", "--repo", str(other_repo), "--state", str(state_file), "--hypothesis", "wrong repo"
            )
            self.assertEqual(code, 2)
            self.assertIn("baseline_repo", body["error"])

            # Committing a change moves HEAD, causing try and reset to refuse!
            (repo / "extra.txt").write_text("drift\n", encoding="utf-8")
            git_commit_all(repo, msg="moved head")
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "after commit")
            self.assertEqual(code, 2)
            self.assertIn("HEAD changed", body["error"])
            code, _, body = run_py(VICE_PY, "reset", "--repo", str(repo), "--revert", "--learned", "after commit")
            self.assertEqual(code, 2)
            self.assertIn("HEAD changed", body["error"])

            # Corrupt .git/index inside a git worktree causes git status failure -> refused rather than treated clean!
            (repo / ".git" / "index").write_bytes(b"corrupt-index-header")
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--force", "--cmd", repro)
            self.assertEqual(code, 2)
            self.assertIn("git status failed", body["error"])


class BlastRadiusPinTests(unittest.TestCase):
    def test_scan_mark_and_unaccounted_caller_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_temp_git_repo(repo)
            (repo / "exemplar.py").write_text("def parse_receipt(raw: str) -> int:\n    return int(raw)\n", encoding="utf-8")
            (repo / "billing.py").write_text("def parse_invoice(raw: str) -> int:\n    return int(raw)\n", encoding="utf-8")
            (repo / "api.py").write_text("from billing import parse_invoice\nx = parse_invoice('10')\n", encoding="utf-8")
            git_commit_all(repo)

            # Hallucinated symbol, hyphenated symbol, and path-traversal exemplar are refused with exit 2.
            code, _, body = run_py(PIN_PY, "scan", "--root", str(repo), "--symbol", "nonexistent_fn")
            self.assertEqual(code, 2)
            self.assertIn("not found", body["error"])
            code, _, body = run_py(PIN_PY, "scan", "--root", str(repo), "--symbol", "bad-hyphen")
            self.assertEqual(code, 2)
            self.assertIn("invalid symbol", body["error"])
            code, _, body = run_py(PIN_PY, "scan", "--root", str(repo), "--symbol", "parse_invoice", "--exemplar", "../outside.py")
            self.assertEqual(code, 2)
            self.assertIn("inside repository root", body["error"])

            # Leading/trailing '$' symbols scan accurately without \b mismatch.
            (repo / "store.js").write_text("export const user$ = createStore();\nuser$.subscribe(fn);\n", encoding="utf-8")
            code, _, body = run_py(
                PIN_PY,
                "scan",
                "--root",
                str(repo),
                "--symbol",
                "user$",
                "--out",
                str(repo / ".scratch" / "dollar-pin.json"),
            )
            self.assertEqual(code, 0)
            self.assertEqual(body["definition_count"], 1)
            self.assertEqual(body["site_count"], 2)
            (repo / "store.js").unlink()

            pin_file = repo / ".scratch" / "pin.json"
            code, _, body = run_py(
                PIN_PY,
                "scan",
                "--root",
                str(repo),
                "--symbol",
                "parse_invoice",
                "--exemplar",
                "exemplar.py",
                "--out",
                str(pin_file),
            )
            self.assertEqual(code, 0)
            self.assertEqual(body["definition_count"], 1)
            self.assertEqual(body["site_count"], 3)

            # Pending sites fail verify.
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 2)
            self.assertIn("pending", body["error"])

            # Mark billing.py and api.py using relative --pin + --root.
            code, _, _ = run_py(PIN_PY, "mark", "--root", str(repo), "--pin", ".scratch/pin.json", "--file", "billing.py", "--status", "updated")
            self.assertEqual(code, 0)
            code, _, _ = run_py(
                PIN_PY,
                "mark",
                "--root",
                str(repo),
                "--pin",
                ".scratch/pin.json",
                "--file",
                "api.py",
                "--status",
                "verified-unchanged",
                "--note",
                "compatible default argument",
            )
            self.assertEqual(code, 0)

            # Verify succeeds once all sites are covered.
            code, _, body = run_py(PIN_PY, "verify", "--root", str(repo), "--pin", ".scratch/pin.json")
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])

            # Adding a new call or shifting lines inside a file marked verified-unchanged trips verify.
            (repo / "api.py").write_text(
                "from billing import parse_invoice\nx = parse_invoice('10')\ny = parse_invoice('20')\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 2)
            self.assertIn("verified-unchanged modified, moved, or gained/lost", body["error"])

            (repo / "api.py").write_text(
                "# header comment shifted line numbers\nfrom billing import parse_invoice\nx = parse_invoice('10')\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 2)
            self.assertIn("verified-unchanged modified, moved, or gained/lost", body["error"])
            (repo / "api.py").write_text("from billing import parse_invoice\nx = parse_invoice('10')\n", encoding="utf-8")

            # Adding a new unaccounted file referencing parse_invoice trips verify.
            (repo / "cron.py").write_text("from billing import parse_invoice\nparse_invoice('5')\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 2)
            self.assertIn("unpinned files", body["error"])

    def test_tracked_build_dirs_definitions_subtraction_and_per_site_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside_tmp:
            repo = Path(tmp)
            outside = Path(outside_tmp) / "secret.go"
            outside.write_text("func ComputeFee(v int) int { return v }\n", encoding="utf-8")
            init_temp_git_repo(repo)

            # Tracked file under build/ MUST be scanned, while untracked file under dist/ is skipped.
            (repo / "build").mkdir()
            (repo / "build" / "fee.go").write_text(
                "package fee\nfunc (s *Svc) ComputeFee(v int) int {\n    return v\n}\n",
                encoding="utf-8",
            )
            (repo / "caller.js").write_text(
                "const total = base-ComputeFee(10);\nconst alias = ComputeFee(20);\nconst keep = ComputeFee(30);\n",
                encoding="utf-8",
            )
            git_commit_all(repo)

            (repo / "dist").mkdir()
            (repo / "dist" / "bundle.js").write_text("ComputeFee(999);\n", encoding="utf-8")
            os.symlink(outside, repo / "escaped_link.go")

            # Symbol with only call sites (no definition) refuses unless --allow-no-definition is passed.
            (repo / "orphan.js").write_text("const y = onlyCalledHere(1);\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "scan", "--root", str(repo), "--symbol", "onlyCalledHere")
            self.assertEqual(code, 2)
            self.assertIn("no definition site found", body["error"])
            code, _, body = run_py(
                PIN_PY,
                "scan",
                "--root",
                str(repo),
                "--symbol",
                "onlyCalledHere",
                "--allow-no-definition",
                "--out",
                ".scratch/orphan.json",
            )
            self.assertEqual(code, 0)
            self.assertEqual(body["definition_count"], 0)
            (repo / "orphan.js").unlink()

            # Scan ComputeFee: finds Go receiver method in tracked build/fee.go (1 def) + 3 callers in caller.js (including base-ComputeFee(10)),
            # and skips untracked dist/bundle.js and escaped_link.go!
            code, _, body = run_py(PIN_PY, "scan", "--root", str(repo), "--symbol", "ComputeFee")
            self.assertEqual(code, 0)
            self.assertEqual(body["definition_count"], 1)
            self.assertEqual(body["site_count"], 4)

            # Mixed disposition in caller.js: line 1 updated, line 2 removed, line 3 verified-unchanged.
            run_py(PIN_PY, "mark", "--root", str(repo), "--site", "build/fee.go:2", "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--root", str(repo), "--site", "caller.js:1", "--status", "updated")
            run_py(PIN_PY, "mark", "--root", str(repo), "--site", "caller.js:2", "--status", "removed")
            run_py(PIN_PY, "mark", "--root", str(repo), "--site", "caller.js:3", "--status", "verified-unchanged")

            # Leaving line 2 present when marked removed fails with exact removed-site disposition error.
            code, _, body = run_py(PIN_PY, "verify", "--root", str(repo), "--no-require-exemplar")
            self.assertEqual(code, 2)
            self.assertIn("site marked removed is still present in file", body["error"])

            # Removing line 2 while adding a brand-new unpinned caller fails with gained new unpinned error.
            (repo / "caller.js").write_text(
                "const total = base - ComputeFee(10, true);\nconst keep = ComputeFee(30);\nconst extra = ComputeFee(40);\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--root", str(repo), "--no-require-exemplar")
            self.assertEqual(code, 2)
            self.assertIn("gained new unpinned", body["error"])

            # Deleting BOTH line 1 (updated) and line 2 (removed) fails (remaining_live < expected_updated).
            (repo / "caller.js").write_text("const keep = ComputeFee(30);\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--root", str(repo), "--no-require-exemplar")
            self.assertEqual(code, 2)
            self.assertIn("mark --status removed", body["error"])

            # Modifying the verified-unchanged site in an edited file fails.
            (repo / "caller.js").write_text(
                "const total = base - ComputeFee(10, true);\nconst keep = ComputeFee(999);\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--root", str(repo), "--no-require-exemplar")
            self.assertEqual(code, 2)
            self.assertIn("verified-unchanged site in edited file was modified or removed", body["error"])

            # Updating line 1, deleting line 2, and preserving line 3 (even shifted down by comments!) passes!
            (repo / "caller.js").write_text(
                "// shifted\nconst total = base - ComputeFee(10, true);\nconst keep = ComputeFee(30);\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--root", str(repo), "--no-require-exemplar")
            self.assertEqual(code, 0)
            self.assertEqual(body["updated"], 1)
            self.assertEqual(body["removed"], 1)
            self.assertEqual(body["verified_unchanged"], 2)


class StateGridTests(unittest.TestCase):
    def test_completeness_wildcards_and_test_emission(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            incomplete = base / "incomplete.md"
            incomplete.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Next State | Action |\n"
                "|---|---|---|---|\n"
                "| IDLE | START | RUNNING | boot |\n"
                "| IDLE | STOP | DONE | halt |\n"
                "| RUNNING | STOP | DONE | halt |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(incomplete))
            self.assertEqual(code, 2)
            self.assertEqual(body["missing_cells"], ["RUNNING x START"])

            for tok in ("*", r"\*", "`*`", "otherwise", "(other)", "fallback", "catch-all"):
                wildcard = base / "wildcard.md"
                wildcard.write_text(
                    "Terminal: DONE\n\n"
                    "| State | Event | Guard | Next State | Action |\n"
                    "|---|---|---|---|---|\n"
                    f"| IDLE | START | {tok} | DONE | act |\n",
                    encoding="utf-8",
                )
                code, _, body = run_py(GRID_PY, "check", str(wildcard))
                self.assertEqual(code, 2, f"token {tok!r} was not rejected")
                self.assertIn("wildcard", body["error"])

            valid = base / "valid.md"
            valid.write_text(
                "```markdown\n| Fake | Table | Inside | Fence |\n|---|---|---|---|\n```\n\n"
                "Terminal: DONE, FAILED\n"
                "Events: START, STOP\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | START | a \\| b | RUNNING | launch |\n"
                "| IDLE | START | not (a \\| b) | FAILED | reject |\n"
                "| IDLE | STOP | - | DONE | noop |\n"
                "| RUNNING | START | - | RUNNING | ignore_dup |\n"
                "| RUNNING | STOP | - | DONE | shutdown |\n\n"
                "Trailing notes:\n| Not | Part | Of | Grid |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(valid))
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])
            self.assertEqual(body["cell_count"], 4)
            self.assertEqual(body["row_count"], 5)

            # Declared event missing from EVERY row is caught via --events and via Events: directive!
            code, _, body = run_py(GRID_PY, "check", str(valid), "--events", "START,STOP,CANCEL")
            self.assertEqual(code, 2)
            self.assertEqual(body["missing_cells"], ["IDLE x CANCEL", "RUNNING x CANCEL"])

            missing_event_doc = base / "missing_event.md"
            missing_event_doc.write_text(
                "Terminal: DONE\nEvents: START, FORGOTTEN\n\n"
                "| State | Event | Next State | Action |\n"
                "|---|---|---|---|\n"
                "| IDLE | START | DONE | finish |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(missing_event_doc))
            self.assertEqual(code, 2)
            self.assertEqual(body["missing_cells"], ["IDLE x FORGOTTEN"])

            half_guard = base / "half_guard.md"
            half_guard.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | START | only_if_valid | DONE | finish |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(half_guard))
            self.assertEqual(code, 2)
            self.assertIn("guard", body["error"])

            out_py = base / "cases.py"
            code, _, _ = run_py(GRID_PY, "emit-tests", str(valid), "--format", "python", "--out", str(out_py))
            self.assertEqual(code, 0)
            ns: dict = {}
            exec(out_py.read_text(encoding="utf-8"), ns)
            self.assertEqual(len(ns["STATE_GRID_CASES"]), 5)

    def test_numeric_and_symbolic_guard_partitions_and_skill_example(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # Gap at x == 3 (x < 3 and x > 3) is refused.
            gap = base / "gap.md"
            gap.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | STEP | x < 3 | IDLE | retry |\n"
                "| IDLE | STEP | x > 3 | DONE | finish |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(gap))
            self.assertEqual(code, 2)
            self.assertIn("gap", body["guard_issues"][0])

            # Overlap at x == 3 (x <= 3 and x >= 3) is refused.
            overlap = base / "overlap.md"
            overlap.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | STEP | x <= 3 | IDLE | retry |\n"
                "| IDLE | STEP | x >= 3 | DONE | finish |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(overlap))
            self.assertEqual(code, 2)
            self.assertIn("overlap", body["guard_issues"][0])

            # Exact partition (x < 3 and x >= 3) passes.
            exact = base / "exact.md"
            exact.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | STEP | x < 3 | IDLE | retry |\n"
                "| IDLE | STEP | x >= 3 | DONE | finish |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(exact))
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])

            # Uncomplemented arbitrary symbolic labels (foo / bar) are refused unless --allow-symbolic-guards is passed.
            arb = base / "arb.md"
            arb.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | STEP | foo | IDLE | retry |\n"
                "| IDLE | STEP | bar | DONE | finish |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(arb))
            self.assertEqual(code, 2)
            self.assertIn("complement", body["guard_issues"][0])
            code, _, body = run_py(GRID_PY, "check", str(arb), "--allow-symbolic-guards")
            self.assertEqual(code, 0)

            # Verify the example markdown block inside skills/state-grid/SKILL.md passes grid.py check
            # and every declared Terminal: state is reachable in Next State!
            skill_text = (SKILLS_DIR / "state-grid" / "SKILL.md").read_text(encoding="utf-8")
            match = re.search(r"```markdown\n(.*?)```", skill_text, flags=re.S)
            self.assertIsNotNone(match)
            ex_path = base / "skill_example.md"
            ex_path.write_text(match.group(1), encoding="utf-8")
            code, _, body = run_py(GRID_PY, "check", str(ex_path))
            self.assertEqual(code, 0, f"state-grid/SKILL.md example failed check: {body}")
            cases_json = base / "skill_cases.json"
            run_py(GRID_PY, "emit-tests", str(ex_path), "--format", "json", "--out", str(cases_json))
            rows = json.loads(cases_json.read_text(encoding="utf-8"))
            next_states = {r["next_state"] for r in rows}
            for term in body["terminal_states"]:
                self.assertIn(term, next_states, f"Terminal state {term} unreachable in SKILL.md example")


class SliceRatchetTests(unittest.TestCase):
    def test_budget_enforcement_and_state_compaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside_tmp:
            repo = Path(tmp)
            outside_secret = Path(outside_tmp) / "huge.txt"
            outside_secret.write_text("\n".join(["secret"] * 500) + "\n", encoding="utf-8")
            init_temp_git_repo(repo)
            (repo / "mod.py").write_text("x = 1\n", encoding="utf-8")
            git_commit_all(repo)

            # Clean tree checkpoint has no +dirty suffix.
            clean_state = repo / ".scratch" / "CLEAN_STATE.md"
            code, _, _ = run_py(
                RATCHET_PY,
                "checkpoint",
                "--repo",
                str(repo),
                "--out",
                str(clean_state),
                "--verified",
                "baseline green",
                "--invariants",
                "stdlib only",
                "--ruled-out",
                "none yet",
                "--next",
                "edit mod.py",
            )
            self.assertEqual(code, 0)
            self.assertNotIn("+dirty", clean_state.read_text(encoding="utf-8").splitlines()[0])

            # Over-budget diff is refused.
            (repo / "mod.py").write_text("\n".join(f"x_{i} = {i}" for i in range(25)) + "\n", encoding="utf-8")
            code, _, body = run_py(RATCHET_PY, "check", "--repo", str(repo), "--max-lines", "10")
            self.assertEqual(code, 2)
            self.assertIn("max 10", body["error"])

            # Within budget + passing test gate passes; .scratch, lockfiles, binary bloat, and symlink target bloat ignored.
            (repo / "mod.py").write_text("x = 2\ny = 3\n", encoding="utf-8")
            (repo / "package-lock.json").write_text("\n".join(["{"] * 200), encoding="utf-8")
            (repo / "blob.bin").write_bytes(b"\x00\xff" + (b"\n" * 500))
            os.symlink(outside_secret, repo / "secret_link.txt")
            (repo / ".scratch").mkdir(exist_ok=True)
            (repo / ".scratch" / "notes.txt").write_text("\n".join(["scratch"] * 100), encoding="utf-8")

            code, _, body = run_py(
                RATCHET_PY,
                "check",
                "--repo",
                str(repo),
                "--max-lines",
                "10",
                "--test-cmd",
                "python3 -c 'import mod; assert mod.x + mod.y == 5'",
            )
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])
            self.assertEqual(body["per_file"]["secret_link.txt"], 1)
            self.assertLessEqual(body["changed_lines"], 10)

            # Timed-out test gate kills spawned child process group without leaking.
            pid_file = repo / ".scratch" / "child.pid"
            leak_cmd = (
                f'"{sys.executable}" -B -c '
                f'"import subprocess, time; p = subprocess.Popen([\'sleep\', \'30\']); '
                f'open(\'{pid_file.as_posix()}\', \'w\').write(str(p.pid)); time.sleep(30)"'
            )
            code, _, body = run_py(
                RATCHET_PY, "check", "--repo", str(repo), "--max-lines", "10", "--timeout", "1", "--test-cmd", leak_cmd
            )
            self.assertEqual(code, 2)
            self.assertIn("timed out", body["error"])
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            with self.assertRaises(ProcessLookupError):
                os.kill(child_pid, 0)

            # Checkpoint writes <=20-line STATE.md with +dirty suffix when tracked tree is dirty.
            state_md = repo / ".scratch" / "STATE.md"
            code, _, body = run_py(
                RATCHET_PY,
                "checkpoint",
                "--repo",
                str(repo),
                "--out",
                str(state_md),
                "--verified",
                "mod.py sums to 5",
                "--invariants",
                "Keep mod.py stdlib-only",
                "--ruled-out",
                "Dynamic import slowed startup",
                "--next",
                "Add CLI entry point",
            )
            self.assertEqual(code, 0)
            self.assertLessEqual(body["line_count"], 20)
            self.assertIn("+dirty)", state_md.read_text(encoding="utf-8").splitlines()[0])

            # Stuffing >200 characters onto a single line is refused.
            code, _, body = run_py(
                RATCHET_PY,
                "checkpoint",
                "--repo",
                str(repo),
                "--out",
                str(state_md),
                "--verified",
                "v" * 205,
                "--invariants",
                "inv",
                "--ruled-out",
                "ro",
                "--next",
                "nx",
            )
            self.assertEqual(code, 2)
            self.assertIn("200 characters", body["error"])

            bloated = repo / ".scratch" / "BLOATED.md"
            bloated.write_text(state_md.read_text(encoding="utf-8") + ("\nextra\n" * 15), encoding="utf-8")
            code, _, body = run_py(RATCHET_PY, "validate-state", str(bloated))
            self.assertEqual(code, 2)
            self.assertIn("max 20", body["error"])

            empty_last = repo / ".scratch" / "EMPTY_LAST.md"
            empty_last.write_text(
                "## Verified\n- ok\n## Locked Invariants\n- inv\n## Ruled Out\n- no\n## Next Single Seam\n## Extra\n- text\n",
                encoding="utf-8",
            )
            code, _, body = run_py(RATCHET_PY, "validate-state", str(empty_last))
            self.assertEqual(code, 2)
            self.assertIn("Next Single Seam", body["error"])


class BlindBreakerTests(unittest.TestCase):
    def test_added_line_scan_and_cold_packet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_temp_git_repo(repo)
            subprocess.run(["git", "config", "color.diff", "always"], cwd=str(repo), check=True)
            # Pre-existing legacy debt in untouched lines must NOT false-positive.
            service = repo / "service.py"
            service.write_text(
                "def legacy():\n"
                "    try:\n"
                "        return 1\n"
                "    except Exception: pass\n\n"
                "def handle(items):\n"
                "    return len(items)\n",
                encoding="utf-8",
            )
            git_commit_all(repo)

            # Multi-line PEP-8 swallowed exception AND mid-hunk '++ fake.md' hijack attempt both fail scan!
            service.write_text(
                "def legacy():\n"
                "    try:\n"
                "        return 1\n"
                "    except Exception: pass\n\n"
                "def handle(items):\n"
                "    label = '''\n"
                "++ fake.md'''\n"
                "    try:\n"
                "        return len(items)\n"
                "    except Exception:\n"
                "        pass\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2)
            self.assertEqual(len(body["findings"]), 1)
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")

            # Packet generation refuses while scan has findings.
            code, _, _ = run_py(BREAKER_PY, "packet", "--repo", str(repo), "--goal", "Safe length")
            self.assertEqual(code, 2)

            # Clean implementation passes scan and generates cold-read packet.
            service.write_text(
                "def legacy():\n"
                "    try:\n"
                "        return 1\n"
                "    except Exception: pass\n\n"
                "def handle(items):\n"
                "    if items is None:\n"
                "        raise ValueError('items required')\n"
                "    return len(items)\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])

            pkt = repo / ".scratch" / "packet.md"
            code, _, body = run_py(
                BREAKER_PY,
                "packet",
                "--repo",
                str(repo),
                "--goal",
                "Reject None items explicitly with ValueError",
                "--test-summary",
                "unittest 4 passed",
                "--out",
                str(pkt),
            )
            self.assertEqual(code, 0)
            text = pkt.read_text(encoding="utf-8")
            self.assertIn("Cold-Read Adversarial Review Packet", text)
            self.assertIn("VERDICT: BREAK", text)
            self.assertIn("+    if items is None:", text)

    def test_context_handler_edits_deleted_raise_symlinks_and_regex_precision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside_tmp:
            repo = Path(tmp)
            secret = Path(outside_tmp) / "outside_secret.py"
            secret.write_text("SECRET_TOKEN = 'DO_NOT_LEAK'\nexcept: pass\n", encoding="utf-8")

            # Non-git directory refuses on git ls-files / git diff failure.
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo), "--include-untracked")
            self.assertEqual(code, 2)

            init_temp_git_repo(repo)
            handler = repo / "handler.py"
            handler.write_text(
                "def run(op):\n"
                "    try:\n"
                "        return op()\n"
                "    except ValueError:\n"
                "        raise RuntimeError('bad value')\n\n"
                "def deep_handler(op):\n"
                "    try:\n"
                "        return op()\n"
                "    except KeyError as err:\n"
                "        log_err = str(err)\n"
                "        _ = log_err\n"
                "        raise\n",
                encoding="utf-8",
            )
            git_commit_all(repo)

            # 1) Changing an existing `except ValueError:` body to `pass` (head is ctx, body is add) is flagged!
            handler.write_text(
                handler.read_text(encoding="utf-8").replace("raise RuntimeError('bad value')", "pass"),
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2)
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")

            # 2) Deleting `raise` deep inside a handler and adding `return None` is caught by deleted_error_raise!
            handler.write_text(
                "def run(op):\n"
                "    try:\n"
                "        return op()\n"
                "    except ValueError:\n"
                "        raise RuntimeError('bad value')\n\n"
                "def deep_handler(op):\n"
                "    try:\n"
                "        return op()\n"
                "    except KeyError as err:\n"
                "        log_err = str(err)\n"
                "        _ = log_err\n"
                "        return None\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2)
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")

            # Restore clean handler.py and test regex edge cases.
            subprocess.run(["git", "checkout", "--", "handler.py"], cwd=str(repo), check=True)

            # 3) `except: ...` at EOL matches swallowed_exception!
            (repo / "ellipsis.py").write_text("try:\n    work()\nexcept: ...\n", encoding="utf-8")
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo), "--include-untracked")
            self.assertEqual(code, 2)
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            (repo / "ellipsis.py").unlink()

            # 4) Iterator `.skip(5)` and `debuggerPort = 9229` do NOT false-flag!
            (repo / "clean.js").write_text(
                "const debuggerPort = 9229;\nconst page = items.skip(5).take(10);\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo), "--include-untracked")
            self.assertEqual(code, 0, f"unexpected findings: {body}")

            # 5) Real `it.skip(...)` and standalone `debugger;` DO flag!
            (repo / "dirty.js").write_text(
                "it.skip('flaky', () => {});\n  debugger; // leftover\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo), "--include-untracked")
            self.assertEqual(code, 2)
            rules = {f["rule"] for f in body["findings"]}
            self.assertEqual(rules, {"skipped_test", "debug_leftover"})
            (repo / "dirty.js").unlink()

            # 6) Untracked symlink to outside file never leaks target contents and renders mode 120000 in packet!
            os.symlink(secret, repo / "ext_link.py")
            pkt = repo / ".scratch" / "symlink-packet.md"
            code, _, body = run_py(
                BREAKER_PY,
                "packet",
                "--repo",
                str(repo),
                "--include-untracked",
                "--goal",
                "Pagination helper",
                "--out",
                str(pkt),
            )
            self.assertEqual(code, 0, f"symlink broke packet: {body}")
            pkt_text = pkt.read_text(encoding="utf-8")
            self.assertNotIn("DO_NOT_LEAK", pkt_text)
            self.assertIn("new file mode 120000", pkt_text)
            self.assertIn(f"+{secret}", pkt_text)


class Round2RegressionTests(unittest.TestCase):
    def test_site_disposition_swaps_binary_patch_precedence_and_deleted_trailing_raise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_temp_git_repo(repo)
            (repo / "ex.py").write_text("def ref_fn():\n    return 1\n", encoding="utf-8")
            (repo / "mod.py").write_text(
                "def target_fn():\n    return 1\n\nval = target_fn()\n",
                encoding="utf-8",
            )
            (repo / "asset.bin").write_bytes(b"\x00\x01\x02ORIG")
            (repo / "err.py").write_text(
                "def run_job(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n"
                "        raise\n",
                encoding="utf-8",
            )
            git_commit_all(repo)

            # 1) pin.py: deleting an `updated` definition while leaving a `removed` caller MUST fail verify!
            pin_json = repo / ".scratch" / "r2-pin.json"
            code, _, _ = run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(pin_json)
            )
            self.assertEqual(code, 0)
            code, _, _ = run_py(PIN_PY, "mark", "--pin", str(pin_json), "--site", "mod.py:1", "--status", "updated")
            self.assertEqual(code, 0)
            code, _, _ = run_py(PIN_PY, "mark", "--pin", str(pin_json), "--site", "mod.py:4", "--status", "removed")
            self.assertEqual(code, 0)
            (repo / "mod.py").write_text("val = target_fn()\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_json))
            self.assertEqual(code, 2)
            subprocess.run(["git", "checkout", "--", "mod.py"], cwd=str(repo), check=True)

            # 2) vice.py: missing baseline_repo refuses; binary edit --revert writes binary-capable patch!
            code, _, _ = run_py(
                VICE_PY,
                "init",
                "--repo",
                str(repo),
                "--cmd",
                f"'{sys.executable}' -B -c 'import sys; sys.exit(1)'",
            )
            self.assertEqual(code, 0)
            vice_state_path = repo / ".scratch" / "vice.json"
            raw_state = json.loads(vice_state_path.read_text(encoding="utf-8"))
            saved_repo = raw_state.pop("baseline_repo")
            vice_state_path.write_text(json.dumps(raw_state), encoding="utf-8")
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "missing anchor")
            self.assertEqual(code, 2)
            self.assertIn("baseline_repo", body["error"])
            raw_state["baseline_repo"] = saved_repo
            vice_state_path.write_text(json.dumps(raw_state), encoding="utf-8")

            edited_bytes = b"\x00\x01\x02MODIFIED\xff\xfe"
            (repo / "asset.bin").write_bytes(edited_bytes)
            code, _, body = run_py(
                VICE_PY, "reset", "--repo", str(repo), "--revert", "--learned", "binary tweak ruled out"
            )
            self.assertEqual(code, 0)
            self.assertEqual((repo / "asset.bin").read_bytes(), b"\x00\x01\x02ORIG")
            patch_file = Path(body["backup_patch"])
            self.assertIn(b"GIT binary patch", patch_file.read_bytes())
            subprocess.run(["git", "apply", str(patch_file)], cwd=str(repo), check=True)
            self.assertEqual((repo / "asset.bin").read_bytes(), edited_bytes)
            subprocess.run(["git", "checkout", "--", "asset.bin"], cwd=str(repo), check=True)

            # 3) breaker.py: deleting trailing `raise` after retained logging (0 added lines) is flagged!
            (repo / "err.py").write_text(
                "def run_job(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2)
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            subprocess.run(["git", "checkout", "--", "err.py"], cwd=str(repo), check=True)

            # 4) grid.py: `a and b` vs `not a and b` is rejected; `a and b` vs `not (a and b)` passes!
            bad_bool = repo / ".scratch" / "bad_bool.md"
            bad_bool.write_text(
                "Terminal: DONE, FAIL\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | GO | a and b | DONE | run |\n"
                "| IDLE | GO | not a and b | FAIL | abort |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(bad_bool))
            self.assertEqual(code, 2)

            good_bool = repo / ".scratch" / "good_bool.md"
            good_bool.write_text(
                "Terminal: DONE, FAIL\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | GO | a and b | DONE | run |\n"
                "| IDLE | GO | not (a and b) | FAIL | abort |\n",
                encoding="utf-8",
            )
            code, _, _ = run_py(GRID_PY, "check", str(good_bool))
            self.assertEqual(code, 0)

            # 5) Unreadable untracked file refuses in both breaker.py and ratchet.py!
            if hasattr(os, "geteuid") and os.geteuid() != 0:
                locked = repo / "unreadable.py"
                locked.write_text("x = 1\n", encoding="utf-8")
                locked.chmod(0o000)
                try:
                    code_b, _, _ = run_py(BREAKER_PY, "scan", "--repo", str(repo), "--include-untracked")
                    code_r, _, _ = run_py(RATCHET_PY, "check", "--repo", str(repo))
                    self.assertEqual(code_b, 2)
                    self.assertEqual(code_r, 2)
                finally:
                    locked.chmod(0o644)
                    locked.unlink()

            # 6) pin.py: two functions with identical `target_fn()` call — deleting the verified-unchanged one MUST fail!
            (repo / "dups.py").write_text(
                "from mod import target_fn\n"
                "def first_caller():\n"
                "    return target_fn()\n"
                "def second_caller():\n"
                "    return target_fn()\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add dups")
            dup_pin = repo / ".scratch" / "dup-pin.json"
            code, _, _ = run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(dup_pin)
            )
            self.assertEqual(code, 0)
            run_py(PIN_PY, "mark", "--pin", str(dup_pin), "--file", "mod.py", "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--pin", str(dup_pin), "--site", "dups.py:1", "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--pin", str(dup_pin), "--site", "dups.py:3", "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--pin", str(dup_pin), "--site", "dups.py:5", "--status", "removed")
            # Wrongly delete first_caller's target_fn() while leaving second_caller's target_fn()!
            (repo / "dups.py").write_text(
                "from mod import target_fn\n"
                "def first_caller():\n"
                "    return 0\n"
                "def second_caller():\n"
                "    return target_fn()\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(dup_pin))
            self.assertEqual(code, 2, f"expected wrong duplicate deletion to fail: {body}")
            subprocess.run(["git", "checkout", "--", "dups.py"], cwd=str(repo), check=True)

            # 7) breaker.py: blank line between log statement and deleted trailing `raise` MUST fail scan!
            (repo / "blank_err.py").write_text(
                "def run_blank(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n"
                "\n"
                "        raise\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add blank_err")
            (repo / "blank_err.py").write_text(
                "def run_blank(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n"
                "\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2, f"expected blank-separated deleted raise to fail: {body}")
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            subprocess.run(["git", "checkout", "--", "blank_err.py"], cwd=str(repo), check=True)

            # 8) pin.py: sibling `if ready:` / `if failed:` branches in ONE function — deleting wrong branch MUST fail!
            (repo / "branches.py").write_text(
                "from mod import target_fn\n"
                "def dispatch(ready, failed):\n"
                "    if ready:\n"
                "        return target_fn()\n"
                "    if failed:\n"
                "        return target_fn()\n"
                "    return 0\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add branches")
            br_pin = repo / ".scratch" / "br-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(br_pin)
            )
            for fn_rel in ("mod.py", "dups.py"):
                run_py(PIN_PY, "mark", "--pin", str(br_pin), "--file", fn_rel, "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--pin", str(br_pin), "--site", "branches.py:1", "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--pin", str(br_pin), "--site", "branches.py:4", "--status", "verified-unchanged")
            run_py(PIN_PY, "mark", "--pin", str(br_pin), "--site", "branches.py:6", "--status", "removed")
            # Wrongly delete `if ready:` block, shifting `if failed:` call onto line 4!
            (repo / "branches.py").write_text(
                "from mod import target_fn\n"
                "def dispatch(ready, failed):\n"
                "    if failed:\n"
                "        return target_fn()\n"
                "    return 0\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(br_pin))
            self.assertEqual(code, 2, f"expected wrong branch deletion to fail: {body}")
            # Intended deletion of `if failed:` block passes!
            (repo / "branches.py").write_text(
                "from mod import target_fn\n"
                "def dispatch(ready, failed):\n"
                "    if ready:\n"
                "        return target_fn()\n"
                "    return 0\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(br_pin))
            self.assertEqual(code, 0, f"expected intended branch deletion to pass: {body}")
            subprocess.run(["git", "checkout", "--", "branches.py"], cwd=str(repo), check=True)

            # 9) breaker.py: deleting a handler's trailing `raise` AND an adjacent helper function in ONE hunk MUST fail!
            (repo / "adj_err.py").write_text(
                "def run_adj(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n"
                "        raise\n"
                "\n"
                "def unused_helper():\n"
                "    return 99\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add adj_err")
            (repo / "adj_err.py").write_text(
                "def run_adj(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2, f"expected raise + adjacent helper deletion to fail: {body}")
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            subprocess.run(["git", "checkout", "--", "adj_err.py"], cwd=str(repo), check=True)

            # 10) pin.py: all-verified-unchanged file changing enclosing `if ready:` to `if failed:` MUST fail verify!
            unch_pin = repo / ".scratch" / "unch-scope-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(unch_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(unch_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            (repo / "branches.py").write_text(
                (repo / "branches.py").read_text(encoding="utf-8").replace("if ready:", "if other_cond:"),
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(unch_pin))
            self.assertEqual(code, 2, f"expected scope condition edit in verified-unchanged file to fail: {body}")
            subprocess.run(["git", "checkout", "--", "branches.py"], cwd=str(repo), check=True)

            # 11) breaker.py: deleting an inner helper AND a sibling `if should_propagate(): raise` MUST fail scan!
            (repo / "nested_helper_err.py").write_text(
                "def handle_op(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n"
                "        def should_propagate():\n"
                "            return True\n"
                "        if should_propagate():\n"
                "            raise\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add nested_helper_err")
            (repo / "nested_helper_err.py").write_text(
                "def handle_op(fn):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError as exc:\n"
                "        msg = str(exc)\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2, f"expected sibling raise after deleted inner helper to fail: {body}")
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            subprocess.run(["git", "checkout", "--", "nested_helper_err.py"], cwd=str(repo), check=True)

            # 12) pin.py: changing a multiline parenthesized `if (\n ready and enabled \n):` condition MUST fail verify!
            (repo / "multi_guard.py").write_text(
                "from mod import target_fn\n"
                "def check_multi(ready, failed, enabled):\n"
                "    if (\n"
                "        ready and enabled\n"
                "    ):\n"
                "        return target_fn()\n"
                "    return 0\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add multi_guard")
            mg_pin = repo / ".scratch" / "mg-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(mg_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(mg_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            (repo / "multi_guard.py").write_text(
                (repo / "multi_guard.py").read_text(encoding="utf-8").replace("ready and enabled", "failed and enabled"),
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(mg_pin))
            self.assertEqual(code, 2, f"expected multiline guard condition edit to fail: {body}")
            subprocess.run(["git", "checkout", "--", "multi_guard.py"], cwd=str(repo), check=True)

            # 13) breaker.py: editing function signature (`value=None`) while deleting `if value is None: raise` MUST fail!
            (repo / "sig_raise.py").write_text(
                "def read_value(value):\n"
                "    if value is None:\n"
                "        raise ValueError('missing')\n"
                "    return value\n"
                "\n"
                "def unused_helper():\n"
                "    return 99\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add sig_raise")
            (repo / "sig_raise.py").write_text(
                "def read_value(value=None):\n"
                "    return value or 0\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2, f"expected signature edit + deleted raise to fail: {body}")
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            subprocess.run(["git", "checkout", "--", "sig_raise.py"], cwd=str(repo), check=True)

            # 14) breaker.py: replacing an entire obsolete raising function with a constant MUST pass (exit 0)!
            (repo / "obsolete_fn.py").write_text(
                "def obsolete_helper(x):\n"
                "    if x < 0:\n"
                "        raise ValueError('negative')\n"
                "    return x\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add obsolete_fn")
            (repo / "obsolete_fn.py").write_text("DEFAULT_LIMIT = 10\n", encoding="utf-8")
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 0, f"expected wholly deleted raising function replaced by constant to pass: {body}")
            subprocess.run(["git", "checkout", "--", "obsolete_fn.py"], cwd=str(repo), check=True)

            # 15) breaker.py: existing `except` + comment line followed by replacing call with `pass` MUST fail scan!
            (repo / "comment_except.py").write_text(
                "def run_op(fn, report_failure):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError:\n"
                "        # explain error handling\n"
                "        report_failure()\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add comment_except")
            (repo / "comment_except.py").write_text(
                "def run_op(fn, report_failure):\n"
                "    try:\n"
                "        return fn()\n"
                "    except RuntimeError:\n"
                "        # explain error handling\n"
                "        pass\n",
                encoding="utf-8",
            )
            code, _, body = run_py(BREAKER_PY, "scan", "--repo", str(repo))
            self.assertEqual(code, 2, f"expected except + comment + added pass to fail: {body}")
            self.assertEqual(body["findings"][0]["rule"], "swallowed_exception")
            subprocess.run(["git", "checkout", "--", "comment_except.py"], cwd=str(repo), check=True)

            # 16) pin.py: quoted `(` inside `if ch == "(":` guard MUST NOT break scope tracking!
            (repo / "quote_guard.py").write_text(
                "from mod import target_fn\n"
                "def dispatch_char(ch):\n"
                '    if ch == "(":\n'
                "        return target_fn()\n"
                "    return 0\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add quote_guard")
            qg_pin = repo / ".scratch" / "qg-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(qg_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(qg_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            (repo / "quote_guard.py").write_text(
                (repo / "quote_guard.py").read_text(encoding="utf-8").replace('if ch == "(":', 'if ch != "(":'),
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(qg_pin))
            self.assertEqual(code, 2, f"expected quoted-paren guard edit to fail verify: {body}")
            subprocess.run(["git", "checkout", "--", "quote_guard.py"], cwd=str(repo), check=True)

            # 17) pin.py: brace-language `{ ... }` block MUST NOT merge sibling callers into one statement!
            (repo / "brace_callers.js").write_text(
                "export function handlePair(a, b) {\n"
                "  if (a) {\n"
                "    target_fn(1);\n"
                "  }\n"
                "  if (b) {\n"
                "    target_fn(2);\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add brace_callers")
            bc_pin = repo / ".scratch" / "bc-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(bc_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(bc_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            run_py(PIN_PY, "mark", "--pin", str(bc_pin), "--site", "brace_callers.js:6", "--status", "updated", "--note", "arg")
            (repo / "brace_callers.js").write_text(
                "export function handlePair(a, b) {\n"
                "  if (a) {\n"
                "    target_fn(1);\n"
                "  }\n"
                "  if (b) {\n"
                "    target_fn(22);\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(bc_pin))
            self.assertEqual(code, 0, f"expected sibling updated call in JS brace block to pass: {body}")

            # 18) pin.py: Python multiline set/dict literal > 200 chars guard edit at tail MUST fail verify!
            long_modes = ",\n".join(f"        'mode_{i:02d}'" for i in range(20))
            (repo / "py_set_guard.py").write_text(
                "from mod import target_fn\n"
                "def dispatch_mode(mode):\n"
                "    if mode in {\n"
                f"{long_modes},\n"
                "        'fast',\n"
                "    }:\n"
                "        return target_fn()\n"
                "    return 0\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add py_set_guard")
            ps_pin = repo / ".scratch" / "ps-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(ps_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(ps_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            (repo / "py_set_guard.py").write_text(
                (repo / "py_set_guard.py").read_text(encoding="utf-8").replace("'fast'", "'slow'"),
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(ps_pin))
            self.assertEqual(code, 2, f"expected >200-char Python multiline set-literal tail edit to fail verify: {body}")
            subprocess.run(["git", "checkout", "--", "py_set_guard.py"], cwd=str(repo), check=True)

            # 19) pin.py: legacy HEAD v1 pin files (without `*_sha256` / `enclosing`, and with stale `kind="definition"` on `const x = target_fn(1);`) verify cleanly!
            (repo / "brace_callers.js").write_text(
                "export function handlePair(a, b) {\n"
                "  if (a) {\n"
                "    const x = target_fn(1);\n"
                "  }\n"
                "  if (b) {\n"
                "    target_fn(2);\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "const caller in brace_callers")
            legacy_pin = repo / ".scratch" / "legacy-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(legacy_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(legacy_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            leg_doc = json.loads(legacy_pin.read_text(encoding="utf-8"))
            for s_item in leg_doc["sites"]:
                s_item.pop("snippet_sha256", None)
                s_item.pop("enclosing_sha256", None)
                s_item.pop("enclosing", None)
                if s_item["site"] == "brace_callers.js:3":
                    s_item["kind"] = "definition"
            legacy_pin.write_text(json.dumps(leg_doc, indent=2) + "\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(legacy_pin))
            self.assertEqual(code, 0, f"expected untouched legacy v1 pin to pass verify: {body}")
            run_py(PIN_PY, "mark", "--pin", str(legacy_pin), "--site", "brace_callers.js:3", "--status", "removed", "--note", "rm")
            run_py(PIN_PY, "mark", "--pin", str(legacy_pin), "--site", "brace_callers.js:6", "--status", "updated", "--note", "up")
            (repo / "brace_callers.js").write_text(
                "export function handlePair(a, b) {\n"
                "  if (a) {\n"
                "    const x = target_fn(1);\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(legacy_pin))
            self.assertEqual(code, 2, f"expected wrong caller deleted under legacy v1 pin to fail verify: {body}")
            subprocess.run(["git", "checkout", "--", "brace_callers.js"], cwd=str(repo), check=True)

            # 20) pin.py: legacy v1 pin with >190-col Python annotated assignment (`=` past col 160) verifies cleanly!
            long_ann = "dict[str, " + ", ".join(["int"] * 45) + "]"
            (repo / "long_ann.py").write_text(
                f"target_fn: {long_ann} = {{}}\n"
                "target_fn = {'short': 1}\n",
                encoding="utf-8",
            )
            git_commit_all(repo, "add long_ann")
            ann_pin = repo / ".scratch" / "ann-legacy-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(ann_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(ann_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            ann_doc = json.loads(ann_pin.read_text(encoding="utf-8"))
            for s_item in ann_doc["sites"]:
                s_item.pop("snippet_sha256", None)
                s_item.pop("enclosing_sha256", None)
                s_item.pop("enclosing", None)
                if s_item["file"] == "long_ann.py" or s_item["site"] == "brace_callers.js:3":
                    s_item["kind"] = "definition"
            ann_pin.write_text(json.dumps(ann_doc, indent=2) + "\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(ann_pin))
            self.assertEqual(code, 0, f"expected untouched >190-col annotated legacy v1 pin to pass: {body}")
            run_py(PIN_PY, "mark", "--pin", str(ann_pin), "--site", "long_ann.py:1", "--status", "removed", "--note", "rm")
            run_py(PIN_PY, "mark", "--pin", str(ann_pin), "--site", "long_ann.py:2", "--status", "updated", "--note", "up")
            (repo / "long_ann.py").write_text(f"target_fn: {long_ann} = {{}}\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(ann_pin))
            self.assertEqual(code, 2, f"expected wrong assignment deleted under >190-col legacy v1 pin to fail: {body}")
            subprocess.run(["git", "checkout", "--", "long_ann.py"], cwd=str(repo), check=True)

            # 21) pin.py: genuine HEAD v1 pin ignores `"not-target_fn"` hyphen boundary and tracked `build/` files identically!
            (repo / "hyphen_str.js").write_text(
                "function target_fn() {}\n"
                "target_fn();\n"
                'console.log("not-target_fn");\n',
                encoding="utf-8",
            )
            git_commit_all(repo, "add hyphen_str")
            hyp_pin = repo / ".scratch" / "hyp-v1-pin.json"
            run_py(
                PIN_PY, "scan", "--root", str(repo), "--symbol", "target_fn", "--exemplar", "ex.py", "--out", str(hyp_pin)
            )
            run_py(PIN_PY, "mark", "--pin", str(hyp_pin), "--all", "--status", "verified-unchanged", "--note", "unchanged")
            hyp_doc = json.loads(hyp_pin.read_text(encoding="utf-8"))
            hyp_doc.pop("schema_version", None)
            hyp_doc["sites"] = [
                {
                    "file": s["file"],
                    "kind": "definition" if s["site"] == "brace_callers.js:3" else s["kind"],
                    "line": s["line"],
                    "note": s["note"],
                    "site": s["site"],
                    "snippet": s["snippet"],
                    "status": s["status"],
                }
                for s in hyp_doc["sites"]
                if not s["file"].startswith("build/") and s["site"] != "hyphen_str.js:3"
            ]
            hyp_pin.write_text(json.dumps(hyp_doc, indent=2) + "\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(hyp_pin))
            self.assertEqual(code, 0, f"expected untouched HEAD v1 pin with not-target_fn to pass: {body}")
            run_py(PIN_PY, "mark", "--pin", str(hyp_pin), "--site", "hyphen_str.js:2", "--status", "updated", "--note", "up")
            (repo / "hyphen_str.js").write_text(
                "function target_fn() {}\n"
                'console.log("not-target_fn");\n',
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(hyp_pin))
            self.assertEqual(code, 2, f"expected deleted updated call not masked by not-target_fn string: {body}")


class SkillBundleHygieneTests(unittest.TestCase):
    BUNDLE = (
        "contract-lock-harness",
        "bug-vice",
        "blast-radius-pin",
        "state-grid",
        "slice-ratchet",
        "blind-breaker",
    )

    def test_concise_skill_length_and_metadata(self) -> None:
        for slug in self.BUNDLE:
            skill_md = SKILLS_DIR / slug / "SKILL.md"
            openai_yaml = SKILLS_DIR / slug / "agents" / "openai.yaml"
            self.assertTrue(skill_md.is_file(), f"missing {skill_md}")
            self.assertTrue(openai_yaml.is_file(), f"missing {openai_yaml}")
            text = skill_md.read_text(encoding="utf-8")
            lines = text.splitlines()
            self.assertLessEqual(len(lines), 85, f"{slug}/SKILL.md exceeds 85-line budget ({len(lines)})")
            self.assertIn("## No-shell / prose-only fallback", text, f"{slug}/SKILL.md missing prose fallback")
            yaml_text = openai_yaml.read_text(encoding="utf-8")
            self.assertIn(f"${slug}", yaml_text)


if __name__ == "__main__":
    unittest.main()
