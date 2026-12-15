"""Regression tests for apparently green, incomplete sharded test runs."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from junit_triage.manifest import read_expected_tests
from junit_triage.parser import InputError

ROOT = Path(__file__).resolve().parents[1]


class ManifestGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.base = self.report("base.xml", "first", "second", "old_baseline_only")
        self.first = self.report("shard-a.xml", "first")
        self.second = self.report("shard-b.xml", "second")
        self.manifest = self.directory / "expected.json"
        self.manifest.write_text(json.dumps([
            {"source": "class", "scope": ["Checkout"], "name": name}
            for name in ("first", "second", "omitted")
        ]), encoding="utf-8")

    def report(self, file, *tests):
        path = self.directory / file
        cases = "".join(f'<testcase classname="Checkout" name="{name}"/>' for name in tests)
        path.write_text(f"<testsuite>{cases}</testsuite>", encoding="utf-8")
        return path

    def run_cli(self, *flags):
        return subprocess.run([
            sys.executable, "-m", "junit_triage", "--base", str(self.base),
            "--head", str(self.first), "--head", str(self.second), "--format", "json", *flags,
        ], cwd=ROOT, text=True, capture_output=True, check=False)

    def test_ordinary_gate_passes_but_missing_expected_case_is_rejected(self):
        self.assertEqual(self.run_cli().returncode, 0)
        cmd = ("--expected-tests", str(self.manifest))
        result = self.run_cli(*cmd)
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        data = json.loads(result.stdout)
        self.assertEqual(data["gate_reasons"], ["expected_missing"])
        self.assertEqual(data["counts"]["expected_missing"], 1)
        self.assertEqual(data["counts"]["missing"], 1)
        missing = next(row for row in data["cases"] if row["category"] == "expected_missing")
        self.assertEqual(missing["identity"]["name"], "omitted")
        self.assertIsNone(missing["base"])
        self.assertIsNone(missing["head"])
        self.assertEqual(self.run_cli(*cmd, "--exit-zero").returncode, 0)
        self.assertEqual(self.run_cli(*cmd, "--fail-on-missing").returncode, 1)

    def test_manifest_gate_keeps_same_counts_with_shard_glob_and_summary_only(self):
        detailed = self.run_cli("--expected-tests", str(self.manifest))
        glob_summary = subprocess.run([
            sys.executable, "-m", "junit_triage", "--base", str(self.base),
            "--head-glob", str(self.directory / "shard-*.xml"),
            "--expected-tests", str(self.manifest), "--format", "json", "--summary-only",
        ], cwd=ROOT, text=True, capture_output=True, check=False)
        self.assertEqual((glob_summary.returncode, glob_summary.stderr), (1, ""))
        details = json.loads(detailed.stdout)
        details.pop("cases")
        self.assertEqual(json.loads(glob_summary.stdout), details)

    def test_complete_manifest_passes_even_with_baseline_only_removal(self):
        self.report("shard-b.xml", "second", "omitted")
        result = self.run_cli("--expected-tests", str(self.manifest))
        self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_empty_duplicate_and_invalid_manifest_fail_closed(self):
        valid = {"source": "class", "scope": ["Checkout"], "name": "first"}
        for text in ("[]", '{"tests":[]}', json.dumps([valid, valid]), json.dumps([{"name": "first"}])):
            with self.subTest(text=text):
                self.manifest.write_text(text, encoding="utf-8")
                result = self.run_cli("--expected-tests", str(self.manifest))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_malformed_manifest_diagnostics_are_actionable_without_echoing_contents(self):
        for payload, expected_error in (
            (b"[\n  private_report_value\n]", "JSON at line 2, column 3"),
            (b"[\n  \xff]", "not UTF-8 at byte 5"),
            (b'[{"name":"private_report_value","name":"duplicate"}]', "duplicate object field"),
        ):
            with self.subTest(expected_error=expected_error):
                self.manifest.write_bytes(payload)
                result = self.run_cli("--expected-tests", str(self.manifest), "--exit-zero")
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn("expected.json", result.stderr)
                self.assertIn(expected_error, result.stderr)
                self.assertNotIn("private_report_value", result.stderr)

    def test_decoder_recursion_is_reported_without_a_traceback(self):
        with patch("junit_triage.manifest.json.loads", side_effect=RecursionError):
            with self.assertRaisesRegex(InputError, "nesting is too deep"):
                read_expected_tests(self.manifest)

    def test_blank_suite_scope_is_an_invalid_identity(self):
        self.manifest.write_text(json.dumps([
            {"source": "suite", "scope": ["Checkout", "  "], "name": "first"},
        ]), encoding="utf-8")
        result = self.run_cli("--expected-tests", str(self.manifest))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid expected-test identity at entry 1", result.stderr)

    def test_composite_runner_reports_expected_missing_in_outputs(self):
        output = self.directory / "step-output.txt"
        env = {**os.environ, "JUNIT_TRIAGE_BASE": str(self.base),
               "JUNIT_TRIAGE_HEAD": f"{self.first}\n{self.second}",
               "JUNIT_TRIAGE_EXPECTED_TESTS": str(self.manifest),
               "JUNIT_TRIAGE_POST_SUMMARY": "false", "GITHUB_OUTPUT": str(output)}
        result = subprocess.run(
            [sys.executable, "-I", "scripts/action_runner.py"], cwd=ROOT,
            env=env, text=True, capture_output=True, check=False,
        )
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        text = output.read_text(encoding="utf-8")
        self.assertIn("gate-reasons=expected_missing\n", text)
        self.assertIn("expected-missing-tests=1\n", text)
