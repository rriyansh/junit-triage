"""CLI contracts for CI policy, summaries, and safe Markdown."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from junit_triage.cli import main
from junit_triage.compare import Change
from junit_triage.model import CaseKey, FailureDetail, Observations, Status
from junit_triage.render import COMMENT_BYTES, render


class _TTY(io.StringIO):
    def isatty(self) -> bool:
        return True


class CLIOptionsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "baseline.xml"
        self.head = self.root / "current.xml"
        self.summary = self.root / "summary.md"
        self.xml(self.base, "<testcase name='a'/>")
        self.xml(self.head, "<testcase name='a'><failure/></testcase>")

    def xml(self, path: Path, cases: str) -> None:
        path.write_text(f"<testsuite>{cases}</testsuite>", encoding="utf-8")

    def call(self, *flags: str, tty: bool = False) -> tuple[int, str, str]:
        with (
            redirect_stdout(_TTY() if tty else io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
        ):
            try:
                code = main(
                    ["--base", str(self.base), "--head", str(self.head), *flags]
                )
            except SystemExit as exc:
                code = int(exc.code)
        return code, out.getvalue(), err.getvalue()

    def test_explicit_new_gate(self) -> None:
        self.assertEqual(self.call("--fail-on-new")[0], 1)

    def test_fail_on_any_gates_known_failures(self) -> None:
        self.base.write_bytes(self.head.read_bytes())
        self.assertEqual(self.call()[0], 0)
        self.assertEqual(self.call("--fail-on-any")[0], 1)

    def test_exit_zero_does_not_hide_counts(self) -> None:
        code, stdout, _ = self.call("--exit-zero", "--format", "json")
        self.assertEqual(code, 0)
        result = json.loads(stdout)
        self.assertFalse(result["gate_failed"])
        self.assertEqual(result["counts"]["new_failure"], 1)

    def test_exit_zero_overrides_missing_gate(self) -> None:
        self.xml(self.head, "<testcase name='b'/>")
        self.assertEqual(self.call("--exit-zero", "--fail-on-missing")[0], 0)

    def test_exit_zero_never_suppresses_input_error(self) -> None:
        self.head.write_text("<testsuite>")
        self.assertEqual(self.call("--exit-zero")[0], 2)

    def test_conflicting_gate_flags_are_usage_errors(self) -> None:
        self.assertEqual(self.call("--fail-on-any", "--fail-on-new")[0], 2)

    def test_summary_only_json_omits_cases(self) -> None:
        code, stdout, _ = self.call("--summary-only", "--format", "json")
        self.assertEqual(code, 1)
        result = json.loads(stdout)
        self.assertEqual(result["schema_version"], 1)
        self.assertNotIn("cases", result)

    def test_summary_only_text_omits_case_labels(self) -> None:
        _, stdout, _ = self.call("--summary-only", "--format", "text")
        self.assertNotIn("(pass → failure)", stdout)
        self.assertIn("New failures: 1", stdout)

    def test_summary_only_pr_comment_omits_trace_and_cases(self) -> None:
        _, stdout, _ = self.call("--summary-only", "--format", "pr-comment")
        self.assertNotIn("<details>", stdout)
        self.assertNotIn("(pass → failure)", stdout)

    def test_ansi_only_for_text(self) -> None:
        self.assertIn("\x1b[31m", self.call("--color")[1])
        self.assertNotIn("\x1b", self.call("--color", "--format", "markdown")[1])
        self.assertNotIn("\x1b", self.call("--no-color")[1])

    def test_auto_color_honors_no_color(self) -> None:
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertNotIn("\x1b", self.call(tty=True)[1])
        with patch.dict(os.environ, clear=True):
            self.assertIn("\x1b[31m", self.call(tty=True)[1])

    def test_conflicting_color_flags_are_usage_errors(self) -> None:
        self.assertEqual(self.call("--color", "--no-color")[0], 2)

    def test_summary_appends_even_on_gate_failure(self) -> None:
        self.summary.write_text("Already here\n", encoding="utf-8")
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.summary)}):
            self.assertEqual(self.call("--step-summary", "--format", "json")[0], 1)
        value = self.summary.read_text(encoding="utf-8")
        self.assertTrue(value.startswith("Already here\n"))
        self.assertIn("## JUnit Triage", value)
        self.assertNotIn("<details>", value)

    def test_summary_missing_env_is_input_error(self) -> None:
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}):
            code, _, error = self.call("--exit-zero", "--step-summary")
        self.assertEqual(code, 2)
        self.assertIn("GITHUB_STEP_SUMMARY", error)

    def test_summary_over_input_is_rejected(self) -> None:
        original = self.head.read_bytes()
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.head)}):
            self.assertEqual(self.call("--step-summary")[0], 2)
        self.assertEqual(self.head.read_bytes(), original)

    def test_same_summary_and_output_path_rejected(self) -> None:
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.summary)}):
            self.assertEqual(
                self.call("--step-summary", "--output", str(self.summary))[0], 2
            )

    def test_summary_file_limit(self) -> None:
        self.summary.write_bytes(b"a" * 1_048_576)
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.summary)}):
            self.assertEqual(self.call("--step-summary")[0], 2)
        self.assertEqual(self.summary.stat().st_size, 1_048_576)

    def test_summary_directory_is_output_error(self) -> None:
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.root)}):
            self.assertEqual(self.call("--step-summary")[0], 2)


class CommentSafetyTests(unittest.TestCase):
    @staticmethod
    def row(name: str, trace: str) -> Change:
        head = Observations()
        head.add(
            Status.FAILURE,
            (FailureDetail(Status.FAILURE, "id", "Synthetic failure", trace),),
            comparable=True,
        )
        return Change("new_failure", CaseKey("class", ("pkg",), name), None, head)

    def test_comment_explicitly_includes_escaped_detail(self) -> None:
        row = self.row(
            "a", "</details><script>x</script>\n\n@team\n::error::\u202e\x1b[31m"
        )
        comment = render([row], "pr-comment", True)
        self.assertEqual(comment.count("<details>"), 1)
        self.assertEqual(comment.count("</details>"), 1)
        self.assertIn("&lt;/details&gt;&lt;script&gt;", comment)
        self.assertIn("&#10;&#10;&#64;team&#10;", comment)
        self.assertNotIn("<script>", comment)
        self.assertNotIn("\u202e", comment)
        self.assertNotIn("\x1b", comment)
        self.assertNotIn("\n::error::", comment)

    def test_normal_markdown_does_not_expose_trace(self) -> None:
        row = self.row("a", "sensitive stack content")
        self.assertNotIn("sensitive stack", render([row], "markdown", True))
        self.assertNotIn(
            "sensitive stack", render([row], "pr-comment", True, summary_only=True)
        )

    def test_long_trace_truncates_and_keeps_tags_balanced(self) -> None:
        rows = [self.row(f"test-{i}", "🎁&" * 5_000) for i in range(20)]
        body = render(rows, "pr-comment", True)
        self.assertLessEqual(len(body.encode("utf-8")), COMMENT_BYTES)
        self.assertIn("[trace truncated]", body)
        self.assertIn("Report truncated", body)
        self.assertEqual(body.count("<details>"), body.count("</details>"))
