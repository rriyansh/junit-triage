"""The compare subcommand is advisory, context-aware, and trace-free."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.sax.saxutils import quoteattr

from junit_triage.cli import main


CONTEXT = "linux-x86_64|python-3.12|default"
DIAGNOSTIC_MARKER = "example-diagnostic-not-for-summary"
FAIL_A = f'<failure type="AssertionError" message="A: {DIAGNOSTIC_MARKER}">test/sample.py:12</failure>'
FAIL_B = '<failure type="AssertionError" message="B">test/sample.py:18</failure>'


def case(name: str, outcome: str = "", classname: str | None = "pkg.Example") -> str:
    scope = f" classname={quoteattr(classname)}" if classname is not None else ""
    return f"<testcase name={quoteattr(name)}{scope}>{outcome}</testcase>"


class AdvisoryCLITests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name, "base.xml")
        self.head = Path(directory.name, "head.xml")

    def report(self, path: Path, *cases: str) -> None:
        path.write_text(f"<testsuite>{''.join(cases)}</testsuite>", encoding="utf-8")

    def cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(list(args))
        return subprocess.CompletedProcess(args, code, stdout.getvalue(), stderr.getvalue())

    def compare(self, fmt: str | None = "json", base_context: str | None = CONTEXT,
                head_context: str | None = CONTEXT) -> subprocess.CompletedProcess[str]:
        options = ["compare"]
        for key, value in (("format", fmt), ("base-context", base_context), ("head-context", head_context)):
            if value is not None:
                options.append(f"--{key}={value}")
        return self.cli(*options, "--", str(self.base), str(self.head))

    def payload(self, process: subprocess.CompletedProcess[str]) -> dict:
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertNotIn(DIAGNOSTIC_MARKER, process.stdout + process.stderr)
        return json.loads(process.stdout)

    def test_classifies_matches_changed_signatures_and_uncertain_observations(self):
        self.report(self.base, case("new"), case("existing", FAIL_A), case("changed", FAIL_A),
                    case("duplicate"), case("duplicate", FAIL_A), case("headDuplicate", FAIL_A),
                    case("baseSkipped", "<skipped/>"), case("noDetails", "<failure/>"),
                    case("removed", FAIL_A), case("headSkipped", FAIL_A),
                    case("bothPass"), case("unscoped", classname=None))
        self.report(self.head, case("new", FAIL_A), case("existing", FAIL_A), case("changed", FAIL_B),
                    case("duplicate", FAIL_A), case("headDuplicate", FAIL_A), case("headDuplicate", FAIL_A),
                    case("baseSkipped", FAIL_A), case("noDetails", FAIL_A), case("unseen", FAIL_A),
                    case("headSkipped", "<skipped/>"), case("bothPass"),
                    case("unscoped", FAIL_A, classname=None))
        payload = self.payload(self.compare())
        self.assertTrue(payload["advisory_only"])
        self.assertEqual(payload["issues"], [])
        self.assertEqual(payload["counts"], {"new": 1, "existing": 1, "unknown": 9})
        self.assertEqual(payload["new"][0]["identity"]["name"], "new")
        self.assertEqual(payload["existing"][0]["identity"]["name"], "existing")
        self.assertEqual({row["identity"]["name"]: row["reason"] for row in payload["unknown"]}, {
            "changed": "changed_failure", "duplicate": "ambiguous_identity",
            "headDuplicate": "ambiguous_identity", "baseSkipped": "baseline_skipped",
            "noDetails": "incomparable_failure", "unseen": "missing_baseline_test",
            "removed": "missing_head_test", "headSkipped": "head_skipped",
            "unscoped": "ambiguous_identity",
        })

    def test_missing_and_different_contexts_never_infer_a_known_failure(self):
        self.report(self.base, case("failing", FAIL_A))
        self.report(self.head, case("failing", FAIL_A))
        for base, head, reason in (
            (None, CONTEXT, "missing_context"), ("  ", CONTEXT, "missing_context"),
            (CONTEXT, "darwin-arm64|python-3.12|different " + DIAGNOSTIC_MARKER, "different_contexts"),
        ):
            with self.subTest(reason=reason, base=base):
                payload = self.payload(self.compare(base_context=base, head_context=head))
                self.assertEqual(payload["counts"], {"new": 0, "existing": 0, "unknown": 1})
                self.assertEqual(payload["issues"], [reason])
                self.assertEqual(payload["unknown"][0]["reason"], reason)

    def test_missing_or_empty_artifacts_are_unknown_but_malformed_xml_returns_two(self):
        self.report(self.head, case("failing", FAIL_A))
        payload = self.payload(self.compare())
        self.assertEqual(payload["issues"], ["missing_baseline"])
        self.assertEqual(payload["unknown"][0]["reason"], "missing_baseline")
        self.report(self.base, case("failing", FAIL_A))
        self.head.unlink()
        payload = self.payload(self.compare())
        self.assertEqual(payload["issues"], ["missing_head"])
        self.assertEqual(payload["unknown"][0]["reason"], "missing_head")
        self.report(self.head)
        self.assertEqual(self.payload(self.compare())["issues"], ["missing_head"])
        self.head.write_text("<malformed " + DIAGNOSTIC_MARKER, encoding="utf-8")
        bad = self.compare()
        self.assertEqual(bad.returncode, 2)
        self.assertIn("head XML report is invalid", bad.stderr)
        self.assertEqual(bad.stdout, "")
        self.assertNotIn(DIAGNOSTIC_MARKER, bad.stderr)

    def test_module_entry_point_reports_incompatible_context_without_blocking(self):
        self.report(self.base, case("failing", FAIL_A))
        self.report(self.head, case("failing", FAIL_A))
        result = subprocess.run(
            [sys.executable, "-m", "junit_triage", "compare", str(self.base), str(self.head),
             "--base-context", CONTEXT, "--head-context", "other", "--format", "json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(self.payload(result)["unknown"][0]["reason"], "different_contexts")

    def test_module_entry_point_combines_shards_and_reports_missing_shards(self):
        self.report(self.base, case("control"))
        self.report(self.head, case("control"))
        base_extra = self.base.with_name("base-2.xml")
        head_extra = self.head.with_name("head-2.xml")
        self.report(base_extra, case("slow"), case("existing", FAIL_A))
        self.report(head_extra, case("slow", FAIL_A), case("existing", FAIL_A))
        args = [
            sys.executable, "-m", "junit_triage", "compare", str(self.base), str(self.head),
            "--base-shard", str(base_extra), "--head-shard", str(head_extra),
            "--base-context", CONTEXT, "--head-context", CONTEXT, "--format", "json",
        ]
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=False)
        payload = self.payload(result)
        self.assertEqual(payload["counts"], {"new": 1, "existing": 1, "unknown": 0})

        base_extra.unlink()
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=False)
        payload = self.payload(result)
        self.assertEqual(payload["issues"], ["missing_baseline"])
        self.assertEqual(payload["counts"], {"new": 0, "existing": 0, "unknown": 2})

    def test_reused_shard_invalidates_independent_baseline_evidence(self):
        self.report(self.base, case("new"))
        self.report(self.head, case("new", FAIL_A))
        shard = self.base.with_name("shared.xml")
        self.report(shard, case("control"))
        result = self.cli(
            "compare", str(self.base), str(self.head), "--base-shard", str(shard),
            "--head-shard", str(shard), "--base-context", CONTEXT, "--head-context", CONTEXT,
            "--format", "json",
        )
        payload = self.payload(result)
        self.assertEqual(payload["issues"], ["same_report"])
        self.assertEqual(payload["unknown"][0]["reason"], "same_report")

    def test_same_report_is_not_independent_baseline_evidence(self):
        self.report(self.base, case("failing", FAIL_A))
        self.head = self.base
        payload = self.payload(self.compare())
        self.assertEqual(payload["issues"], ["same_report"])
        self.assertEqual(payload["unknown"][0]["reason"], "same_report")

    def test_default_markdown_escapes_test_labels_and_truncates_safely(self):
        pairs = [case("test<&>@[click](https://example.com)", FAIL_A)]
        pairs.extend(case(f"long-{i}" + "<" * 1800, FAIL_A) for i in range(12))
        self.report(self.base, *pairs)
        self.report(self.head, *pairs)
        result = self.compare(fmt=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("## Was Main Already Red?"))
        self.assertIn("test&lt;&amp;&gt;&#64;\\[click\\]\\(https://example.com\\)", result.stdout)
        self.assertIn("Existing: 13", result.stdout)
        self.assertIn("rows omitted from Markdown", result.stdout)
        self.assertLessEqual(len(result.stdout.encode("utf-8")), 60_000)
        self.assertNotIn(DIAGNOSTIC_MARKER, result.stdout)
