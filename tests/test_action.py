"""Tests for the composite action's environment-to-argv adapter."""
import unittest
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.action_runner import InputError, action_arguments, boolean_input, report_paths


class ActionArgumentsTests(unittest.TestCase):
    def test_default_gate_and_summary(self) -> None:
        self.assertEqual(
            action_arguments({"JUNIT_TRIAGE_BASE": "baseline.xml", "JUNIT_TRIAGE_HEAD": "current.xml"}),
            ["--base=baseline.xml", "--head=current.xml", "--fail-on-new", "--step-summary"],
        )

    def test_disabled_gate_and_summary(self) -> None:
        self.assertEqual(
            action_arguments({
                "JUNIT_TRIAGE_BASE": "a.xml",
                "JUNIT_TRIAGE_HEAD": "b.xml",
                "JUNIT_TRIAGE_FAIL_ON_NEW": "false",
                "JUNIT_TRIAGE_POST_SUMMARY": "false",
            }),
            ["--base=a.xml", "--head=b.xml", "--exit-zero"],
        )

    def test_multiline_report_inputs_preserve_order(self) -> None:
        self.assertEqual(
            action_arguments({"JUNIT_TRIAGE_BASE": "a.xml\r\n\r\nb.xml", "JUNIT_TRIAGE_HEAD": "c.xml\nd.xml"})[:4],
            ["--base=a.xml", "--base=b.xml", "--head=c.xml", "--head=d.xml"],
        )

    def test_does_not_expand_globs_or_paths_with_spaces(self) -> None:
        self.assertEqual(report_paths("reports/a b.xml\nreports/*.xml", "base"), ["reports/a b.xml", "reports/*.xml"])

    def test_dash_prefixed_filename_stays_a_value(self) -> None:
        self.assertIn("--head=--dash.xml", action_arguments({"JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "--dash.xml"}))

    def test_preserves_unicode_path(self) -> None:
        self.assertIn("--head=résultats.xml", action_arguments({"JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "résultats.xml"}))

    def test_accepts_case_insensitive_booleans(self) -> None:
        self.assertTrue(boolean_input(" TRUE ", "post-summary"))
        self.assertFalse(boolean_input("False", "post-summary"))

    def test_requires_both_report_inputs(self) -> None:
        for key in ("JUNIT_TRIAGE_BASE", "JUNIT_TRIAGE_HEAD"):
            with self.subTest(key=key), self.assertRaisesRegex(InputError, "report path"):
                action_arguments({key: "provided.xml"})

    def test_rejects_whitespace_only_input(self) -> None:
        with self.assertRaisesRegex(InputError, "'base' requires"):
            report_paths("\n \r\n", "base")

    def test_rejects_invalid_boolean_inputs_without_echoing_them(self) -> None:
        for name in ("fail-on-new", "post-summary"):
            with self.subTest(name=name), self.assertRaisesRegex(InputError, f"^'{name}' must be true or false$"):
                boolean_input("invalid value", name)


class ActionRunnerTests(unittest.TestCase):
    def run_action(self, *, identical: bool = False, gate: bool = True, summary: bool = True,
                   missing: bool = False) -> tuple[subprocess.CompletedProcess[str], str | None]:
        runner = Path(__file__).resolve().parents[1] / "scripts" / "action_runner.py"
        with TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            (workdir / "base file.xml").write_text(
                '<testsuite name="CI"><testcase classname="X" name="test_x"/></testsuite>',
                encoding="utf-8",
            )
            if not missing:
                failure = "" if identical else '<failure message="failed">trace</failure>'
                (workdir / "head file.xml").write_text(
                    f'<testsuite name="CI"><testcase classname="X" name="test_x">{failure}</testcase></testsuite>',
                    encoding="utf-8",
                )
            summary_path = workdir / "summary.md"
            result = subprocess.run(
                [sys.executable, "-I", str(runner)], cwd=workdir, capture_output=True,
                text=True, encoding="utf-8", timeout=10, check=False,
                env={
                    **os.environ,
                    "JUNIT_TRIAGE_BASE": "base file.xml",
                    "JUNIT_TRIAGE_HEAD": "head file.xml",
                    "JUNIT_TRIAGE_FAIL_ON_NEW": str(gate).lower(),
                    "JUNIT_TRIAGE_POST_SUMMARY": str(summary).lower(),
                    "GITHUB_STEP_SUMMARY": str(summary_path),
                },
            )
            return result, summary_path.read_text(encoding="utf-8") if summary_path.exists() else None

    def test_new_failure_fails_step_and_writes_summary(self) -> None:
        result, summary = self.run_action()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("New failures: 1", summary or "")

    def test_opt_out_disables_gate_and_summary(self) -> None:
        result, summary = self.run_action(gate=False, summary=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(summary)

    def test_opt_out_does_not_mask_invalid_input(self) -> None:
        result, _ = self.run_action(gate=False, missing=True)
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_identical_reports_pass_gate(self) -> None:
        result, summary = self.run_action(identical=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("New failures: 0", summary or "")
