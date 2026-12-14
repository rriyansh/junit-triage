"""Tests for the composite action's environment-to-argv adapter."""
import unittest
import json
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

    def test_explicit_policy_overrides_legacy_switch(self) -> None:
        args = action_arguments({
            "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
            "JUNIT_TRIAGE_FAIL_ON_NEW": "false", "JUNIT_TRIAGE_GATE": " ANY ",
            "JUNIT_TRIAGE_FAIL_ON_MISSING": "true",
        })
        self.assertEqual(args[2:], ["--fail-on-any", "--fail-on-missing", "--step-summary"])

    def test_invalid_explicit_policy_is_not_echoed(self) -> None:
        with self.assertRaisesRegex(InputError, "^'gate' must be new, any, or off$"):
            action_arguments({
                "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
                "JUNIT_TRIAGE_GATE": "invalid and private",
            })

    def test_summary_only_is_independent_of_post_summary(self) -> None:
        args = action_arguments({
            "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
            "JUNIT_TRIAGE_POST_SUMMARY": "false", "JUNIT_TRIAGE_SUMMARY_ONLY": " TRUE ",
        })
        self.assertIn("--summary-only", args)
        self.assertNotIn("--step-summary", args)

    def test_action_rejects_invalid_summary_only(self) -> None:
        with self.assertRaisesRegex(InputError, "^'summary-only' must be true or false$"):
            action_arguments({
                "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
                "JUNIT_TRIAGE_SUMMARY_ONLY": "invalid",
            })

    def test_action_validates_missing_case_switch(self) -> None:
        with self.assertRaisesRegex(InputError, "^'fail-on-missing' must be true or false$"):
            action_arguments({
                "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
                "JUNIT_TRIAGE_FAIL_ON_MISSING": "not a boolean",
            })

    def test_action_validates_and_forwards_not_run_switch(self) -> None:
        env = {"JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml"}
        self.assertIn("--fail-on-not-run", action_arguments({
            **env, "JUNIT_TRIAGE_FAIL_ON_NOT_RUN": "true",
        }))
        with self.assertRaisesRegex(InputError, "^'fail-on-not-run' must be true or false$"):
            action_arguments({**env, "JUNIT_TRIAGE_FAIL_ON_NOT_RUN": "invalid"})

    def test_output_path_remains_literal_and_format_is_explicit(self) -> None:
        env = {"JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml"}
        args = action_arguments({
            **env, "JUNIT_TRIAGE_FORMAT": " JSON ", "JUNIT_TRIAGE_OUTPUT": "-triage report.json",
        })
        self.assertIn("--format=json", args)
        self.assertIn("--output=-triage report.json", args)

    def test_action_rejects_unsupported_formats_without_echoing_values(self) -> None:
        with self.assertRaisesRegex(InputError, "^'format' must be text, markdown, json, or html$"):
            action_arguments({
                "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
                "JUNIT_TRIAGE_FORMAT": "unsupported confidential value",
            })

    def test_action_rejects_whitespace_only_output_paths(self) -> None:
        with self.assertRaisesRegex(InputError, "^'output' requires a nonblank file path$"):
            action_arguments({
                "JUNIT_TRIAGE_BASE": "a.xml", "JUNIT_TRIAGE_HEAD": "b.xml",
                "JUNIT_TRIAGE_OUTPUT": " ",
            })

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
    def test_previously_failing_case_now_skipped_can_block_action(self) -> None:
        result, summary, outputs = self.run_action(
            known_failure=True, skip_head=True, fail_on_not_run=True,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Previously failing now skipped: 1", summary or "")
        self.assertIn("Blocking results: Previous failures now skipped (1)", summary or "")
        self.assertNotIn("Failure trace", summary or "")
        self.assertIn("gate-failed=true", outputs or "")
        self.assertIn("not-run-tests=1", outputs or "")
        self.assertIn("gate-reasons=not_run", outputs or "")

    def run_action(self, *, identical: bool = False, gate: bool = True, summary: bool = True,
                   missing: bool = False, output_alias: str | None = None,
                   explicit_gate: str = "", known_failure: bool = False,
                   summary_only: bool = False, skip_head: bool = False, fail_on_not_run: bool = False
                   ) -> tuple[subprocess.CompletedProcess[str], str | None, str | None]:
        runner = Path(__file__).resolve().parents[1] / "scripts" / "action_runner.py"
        with TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            prior_failure = '<failure message="failed">trace</failure>' if known_failure else ""
            (workdir / "base file.xml").write_text(
                f'<testsuite name="CI"><testcase classname="X" name="test_x">{prior_failure}</testcase></testsuite>',
                encoding="utf-8",
            )
            if not missing:
                failure = "" if identical else '<failure message="failed">trace</failure>'
                if skip_head:
                    failure = "<skipped/>"
                (workdir / "head file.xml").write_text(
                    f'<testsuite name="CI"><testcase classname="X" name="test_x">{failure}</testcase></testsuite>',
                    encoding="utf-8",
                )
            summary_path = workdir / "summary.md"
            output_path = workdir / (output_alias or "outputs.txt")
            original = output_path.read_bytes() if output_alias and output_path.exists() else None
            result = subprocess.run(
                [sys.executable, "-I", str(runner)], cwd=workdir, capture_output=True,
                text=True, encoding="utf-8", timeout=10, check=False,
                env={
                    **os.environ,
                    "JUNIT_TRIAGE_BASE": "base file.xml",
                    "JUNIT_TRIAGE_HEAD": "head file.xml",
                    "JUNIT_TRIAGE_FAIL_ON_NEW": str(gate).lower(),
                    "JUNIT_TRIAGE_POST_SUMMARY": str(summary).lower(),
                    "JUNIT_TRIAGE_GATE": explicit_gate,
                    "JUNIT_TRIAGE_SUMMARY_ONLY": str(summary_only).lower(),
                    "JUNIT_TRIAGE_FAIL_ON_MISSING": "false",
                    "JUNIT_TRIAGE_FAIL_ON_NOT_RUN": str(fail_on_not_run).lower(),
                    "GITHUB_STEP_SUMMARY": str(summary_path),
                    "GITHUB_OUTPUT": str(output_path),
                },
            )
            if original is not None:
                self.assertEqual(output_path.read_bytes(), original)
            return (
                result,
                summary_path.read_text(encoding="utf-8") if summary_path.exists() else None,
                output_path.read_text(encoding="utf-8") if output_path.exists() and original is None else None,
            )

    def test_new_failure_fails_step_and_writes_summary(self) -> None:
        result, summary, outputs = self.run_action()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("New failures: 1", summary or "")
        self.assertEqual(dict(line.split("=", 1) for line in (outputs or "").split()), {
            "new-failures": "1", "known-failures": "0", "gate-failed": "true",
            "missing-tests": "0", "not-run-tests": "0", "gate-reasons": "new_failure",
        })

    def test_action_writes_artifact_even_when_gate_blocks(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        for fmt in ("json", "html"):
            with self.subTest(fmt=fmt), TemporaryDirectory() as tmp:
                workdir = Path(tmp)
                artifact = workdir / f"triage result.{fmt}"
                summary = workdir / "summary.md"
                outputs = workdir / "outputs.txt"
                result = subprocess.run(
                    [sys.executable, "-I", str(repo / "scripts" / "action_runner.py")],
                    cwd=workdir, capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
                    env={
                        **os.environ, "JUNIT_TRIAGE_BASE": str(repo / "examples" / "baseline.xml"),
                        "JUNIT_TRIAGE_HEAD": str(repo / "examples" / "current.xml"),
                        "JUNIT_TRIAGE_GATE": "new", "JUNIT_TRIAGE_POST_SUMMARY": "true",
                        "JUNIT_TRIAGE_FORMAT": fmt, "JUNIT_TRIAGE_OUTPUT": artifact.name,
                        "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(outputs),
                    },
                )
                self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", ""))
                content = artifact.read_text(encoding="utf-8")
                if fmt == "json":
                    self.assertEqual(json.loads(content)["gate_reasons"], ["new_failure"])
                else:
                    self.assertIn("<!doctype html>", content)
                    self.assertIn("CI gate:</strong> Failed:", content)
                self.assertIn("## JUnit Triage", summary.read_text(encoding="utf-8"))
                self.assertIn("gate-failed=true", outputs.read_text(encoding="utf-8"))

    def test_summary_only_hides_case_names_without_changing_gate_or_counts(self) -> None:
        baseline, full_summary, full_outputs = self.run_action()
        compact, compact_summary, compact_outputs = self.run_action(summary_only=True)
        self.assertEqual((baseline.returncode, compact.returncode), (1, 1))
        self.assertEqual(full_outputs, compact_outputs)
        self.assertIn("New failures: 1", compact_summary or "")
        self.assertIn("test_x", baseline.stdout)
        self.assertIn(r"test\_x", full_summary or "")
        self.assertNotIn("test_x", compact.stdout)
        self.assertNotIn(r"test\_x", compact_summary or "")

    def test_opt_out_disables_gate_and_summary(self) -> None:
        result, summary, outputs = self.run_action(gate=False, summary=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(summary)
        self.assertIn("new-failures=1", outputs or "")
        self.assertIn("gate-failed=false", outputs or "")

    def test_opt_out_does_not_mask_invalid_input(self) -> None:
        result, _, outputs = self.run_action(gate=False, missing=True)
        self.assertIsNone(outputs)
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_identical_reports_pass_gate(self) -> None:
        result, summary, outputs = self.run_action(identical=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("New failures: 0", summary or "")
        self.assertIn("new-failures=0", outputs or "")

    def test_gate_any_fails_known_failure_while_default_passes(self) -> None:
        default, _, default_out = self.run_action(known_failure=True)
        strict, _, strict_out = self.run_action(known_failure=True, explicit_gate="any")
        self.assertEqual((default.returncode, strict.returncode), (0, 1))
        self.assertIn("known-failures=1", default_out or "")
        self.assertIn("gate-reasons=\n", default_out or "")
        self.assertIn("known-failures=1", strict_out or "")
        self.assertIn("gate-reasons=known_failure", strict_out or "")

    def test_gate_off_is_explicit_and_still_reports_counts(self) -> None:
        result, _, outputs = self.run_action(explicit_gate="off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("new-failures=1", outputs or "")

    def test_output_cannot_overwrite_report(self) -> None:
        result, _, _ = self.run_action(output_alias="head file.xml")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_output_cannot_alias_summary(self) -> None:
        result, summary, outputs = self.run_action(output_alias="summary.md")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIsNone(summary)
        self.assertIsNone(outputs)
