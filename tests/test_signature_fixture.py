"""Check ten actual XML cases through the public comparison CLI."""

import json
import subprocess
import sys
import unittest
from pathlib import Path


class SignatureFixtureTests(unittest.TestCase):
    def test_signature_fixture_classifies_all_ten_cases(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        cli = [
            sys.executable, "-m", "junit_triage",
            "--base", str(examples / "signatures-ten-base.xml"),
            "--head", str(examples / "signatures-ten-head.xml"),
            "--format", "json",
        ]
        result = subprocess.run(cli, capture_output=True, encoding="utf-8", check=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["gate_failed"])
        self.assertEqual(len(report["cases"]), 10)
        self.assertEqual(
            {row["identity"]["name"]: row["category"] for row in report["cases"]},
            {
                "timestamp": "known_failure",
                "address": "known_failure",
                "python_trace": "known_failure",
                "node_trace": "known_failure",
                "invoice[code=404]": "new_failure",
                "source_change": "new_failure",
                "fresh_failure": "new_failure",
                "fixed": "resolved_failure",
                "skipped": "not_run",
                "stable": "unchanged",
            },
        )
        known = [row for row in report["cases"] if row["category"] == "known_failure"]
        for row in known:
            with self.subTest(name=row["identity"]["name"]):
                self.assertTrue(row["base"]["failure_signatures"])
                self.assertEqual(row["base"]["failure_signatures"], row["head"]["failure_signatures"])
        changed = next(row for row in report["cases"] if row["identity"]["name"] == "source_change")
        self.assertNotEqual(changed["base"]["failure_signatures"], changed["head"]["failure_signatures"])
