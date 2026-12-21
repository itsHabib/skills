#!/usr/bin/env python3
"""End-to-end unit tests for the execution guardrail skill bundle."""

from __future__ import annotations

import json
import os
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

            # Dirty tree without --allow-dirty is refused.
            app.write_text("VALUE = 99\n", encoding="utf-8")
            code, _, body = run_py(
                VICE_PY,
                "init",
                "--repo",
                str(repo),
                "--cmd",
                f"'{sys.executable}' -B -c 'import calc, sys; sys.exit(0 if calc.VALUE == 42 else 1)'",
            )
            self.assertEqual(code, 2)
            self.assertIn("dirty", body["error"])

            # Restore clean baseline and pin red reproducer.
            app.write_text("VALUE = 1\n", encoding="utf-8")
            repro = f"'{sys.executable}' -B -c 'import calc, sys; sys.exit(0 if calc.VALUE == 42 else 1)'"
            code, _, body = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", repro)
            self.assertEqual(code, 0)
            self.assertEqual(body["status"], "pinned_red")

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

            # Reset with --revert restores baseline and writes ruled-out ledger.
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

            # Repeating a ruled-out hypothesis (including Strike 1, not just Strike 2!) is refused.
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "  value should be 10 ")
            self.assertEqual(code, 2)
            self.assertIn("already ruled out", body["error"])
            code, _, body = run_py(VICE_PY, "try", "--repo", str(repo), "--hypothesis", "  value should be 20 ")
            self.assertEqual(code, 2)
            self.assertIn("already ruled out", body["error"])

            # Timed-out command emitting stdout bytes does not crash with TypeError.
            code, _, body = run_py(
                VICE_PY,
                "init",
                "--repo",
                str(repo),
                "--timeout",
                "1",
                "--cmd",
                f"'{sys.executable}' -B -c 'import sys, time; sys.stdout.write(\"partial\\n\"); sys.stdout.flush(); time.sleep(3)'",
            )
            self.assertEqual(code, 0)
            self.assertEqual(body["baseline_exit_code"], 124)

            # Re-init real reproducer, stage a file change with git add, and confirm --revert unstages + restores.
            code, _, _ = run_py(VICE_PY, "init", "--repo", str(repo), "--cmd", repro)
            self.assertEqual(code, 0)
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


class BlastRadiusPinTests(unittest.TestCase):
    def test_scan_mark_and_unaccounted_caller_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_temp_git_repo(repo)
            (repo / "exemplar.py").write_text("def parse_receipt(raw: str) -> int:\n    return int(raw)\n", encoding="utf-8")
            (repo / "billing.py").write_text("def parse_invoice(raw: str) -> int:\n    return int(raw)\n", encoding="utf-8")
            (repo / "api.py").write_text("from billing import parse_invoice\nx = parse_invoice('10')\n", encoding="utf-8")
            git_commit_all(repo)

            # Hallucinated symbol and path-traversal exemplar are refused with exit 2.
            code, _, body = run_py(PIN_PY, "scan", "--root", str(repo), "--symbol", "nonexistent_fn")
            self.assertEqual(code, 2)
            self.assertIn("not found", body["error"])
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

            # Mark billing.py and api.py.
            code, _, _ = run_py(PIN_PY, "mark", "--pin", str(pin_file), "--file", "billing.py", "--status", "updated")
            self.assertEqual(code, 0)
            code, _, _ = run_py(
                PIN_PY,
                "mark",
                "--pin",
                str(pin_file),
                "--file",
                "api.py",
                "--status",
                "verified-unchanged",
                "--note",
                "compatible default argument",
            )
            self.assertEqual(code, 0)

            # Verify succeeds once all sites are covered.
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 0)
            self.assertTrue(body["passed"])

            # Adding a new call inside a file marked verified-unchanged trips verify.
            (repo / "api.py").write_text(
                "from billing import parse_invoice\nx = parse_invoice('10')\ny = parse_invoice('20')\n",
                encoding="utf-8",
            )
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 2)
            self.assertIn("verified-unchanged gained new", body["error"])
            (repo / "api.py").write_text("from billing import parse_invoice\nx = parse_invoice('10')\n", encoding="utf-8")

            # Adding a new unaccounted file referencing parse_invoice trips verify.
            (repo / "cron.py").write_text("from billing import parse_invoice\nparse_invoice('5')\n", encoding="utf-8")
            code, _, body = run_py(PIN_PY, "verify", "--pin", str(pin_file))
            self.assertEqual(code, 2)
            self.assertIn("unpinned files", body["error"])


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

            wildcard = base / "wildcard.md"
            wildcard.write_text(
                "Terminal: DONE\n\n"
                "| State | Event | Next State | Action |\n"
                "|---|---|---|---|\n"
                "| IDLE | START | RUNNING | boot |\n"
                "| IDLE | * | DONE | fallback |\n"
                "| RUNNING | START | RUNNING | noop |\n"
                "| RUNNING | * | DONE | fallback |\n",
                encoding="utf-8",
            )
            code, _, body = run_py(GRID_PY, "check", str(wildcard))
            self.assertEqual(code, 2)
            self.assertIn("wildcard", body["error"])

            valid = base / "valid.md"
            valid.write_text(
                "```markdown\n| Fake | Table | Inside | Fence |\n|---|---|---|---|\n```\n\n"
                "Terminal: DONE, FAILED\n\n"
                "| State | Event | Guard | Next State | Action |\n"
                "|---|---|---|---|---|\n"
                "| IDLE | START | a \\| b | RUNNING | launch |\n"
                "| IDLE | START | neither | FAILED | reject |\n"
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


class SliceRatchetTests(unittest.TestCase):
    def test_budget_enforcement_and_state_compaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_temp_git_repo(repo)
            (repo / "mod.py").write_text("x = 1\n", encoding="utf-8")
            git_commit_all(repo)

            # Over-budget diff is refused.
            (repo / "mod.py").write_text("\n".join(f"x_{i} = {i}" for i in range(25)) + "\n", encoding="utf-8")
            code, _, body = run_py(RATCHET_PY, "check", "--repo", str(repo), "--max-lines", "10")
            self.assertEqual(code, 2)
            self.assertIn("max 10", body["error"])

            # Within budget + passing test gate passes; .scratch, lockfiles, and binary line bloat ignored.
            (repo / "mod.py").write_text("x = 2\ny = 3\n", encoding="utf-8")
            (repo / "package-lock.json").write_text("\n".join(["{"] * 200), encoding="utf-8")
            (repo / "blob.bin").write_bytes(b"\x00\xff" + (b"\n" * 500))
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
            self.assertEqual(body["changed_files"], 2)
            self.assertLessEqual(body["changed_lines"], 10)

            # Checkpoint writes <=20-line STATE.md and validate-state enforces the cap.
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
