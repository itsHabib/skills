"""Exercise the command from the guide, including its exit statuses."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[2] / "skills" / "measured-repair"


def compare(before, after):
    return subprocess.run(
        [sys.executable, "scripts/case_diff.py", before, after],
        cwd=SKILL, capture_output=True, text=True, check=False,
    )


class CaseDiffTest(unittest.TestCase):
    def test_more_passes_can_hide_a_regression(self):
        run = compare("examples/before.json", "examples/after.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(json.loads(run.stdout), {
            "fixed": ["empty_middle", "quoted_comma"],
            "regressed": ["trailing_empty"],
            "kept": ["simple"],
            "still_failing": [],
            "unknown": [],
        })

    def test_only_complete_passing_results_succeed(self):
        with tempfile.TemporaryDirectory() as directory:
            before = Path(directory) / "before.json"
            after = Path(directory) / "after.json"
            before.write_text('{"a":false,"b":true}', encoding="utf-8")
            after.write_text('{"a":true,"b":true}', encoding="utf-8")
            self.assertEqual(compare(before, after).returncode, 0)
            self.assertEqual(compare(before, before).returncode, 1)

            after.write_text('{"a":null,"c":true}', encoding="utf-8")
            run = compare(before, after)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["unknown"], ["a", "b", "c"])

            for invalid in ('{"a":false,"a":true,"b":true}', '{"a":1,"b":true}', '{}'):
                after.write_text(invalid, encoding="utf-8")
                run = compare(before, after)
                self.assertEqual(run.returncode, 2)
                self.assertTrue(run.stderr)
                self.assertEqual(run.stdout, "")
