import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from junit_triage.cli import main
from junit_triage.compare import compare_reports, gate_failed
from junit_triage.model import CaseKey, Observations, Status
from junit_triage.render import render, visible


def obs(*statuses):
    item = Observations()
    for status in statuses:
        item.add(status)
    return item


class CompareTests(unittest.TestCase):
    def test_all_categories_sorted_and_gate(self):
        keys = {name: CaseKey("class", ("Example",), name) for name in "abcdefghi"}
        p, f, s, e = Status.PASS, Status.FAILURE, Status.SKIP, Status.ERROR
        base = {keys[k]: obs(o) for k, o in zip("abcdfgh", (p, f, f, f, p, f, p))}
        head = {keys[k]: obs(o) for k, o in zip("abcefgi", (f, e, p, s, p, f, e))}
        changes = compare_reports(base, head)
        self.assertEqual(
            [(c.key.name, c.category) for c in changes],
            list(zip("abcdefghi", (
                "new_failure", "known_failure", "resolved_failure", "missing",
                "added", "unchanged", "known_failure", "missing", "new_failure",
            ))),
        )
        self.assertTrue(gate_failed(changes, False))

    def test_skipped_baseline_failure_is_not_resolved(self):
        k = CaseKey("class", ("C",), "method")
        row = compare_reports({k: obs(Status.FAILURE)}, {k: obs(Status.SKIP)})[0]
        self.assertEqual(row.category, "not_run")

    def test_missing_can_gate_but_does_not_claim_a_fix(self):
        k = CaseKey("class", ("C",), "method")
        changes = compare_reports({k: obs(Status.FAILURE)}, {})
        self.assertEqual(changes[0].category, "missing")
        self.assertFalse(gate_failed(changes, False))
        self.assertTrue(gate_failed(changes, True))

    def test_only_mixed_pass_and_failure_reported(self):
        keys = [CaseKey("class", ("C",), name) for name in ("mixed", "pass_skip")]
        changes = compare_reports(
            {}, {keys[0]: obs(Status.FAILURE, Status.PASS), keys[1]: obs(Status.SKIP, Status.PASS)}
        )
        report = json.loads(render(changes, "json", True))
        self.assertEqual(report["counts"]["mixed_head"], 1)
        self.assertEqual(report["cases"][0]["head"]["attempts"], {"pass": 1, "failure": 1})

    def test_terminal_and_markdown_cannot_interpret_case_name(self):
        raw = "a\n::error:: \x1b[31m\u202e @mention <img> [link](https://example.com)"
        changes = compare_reports({}, {CaseKey("class", (), raw): obs(Status.FAILURE)})
        text, md = render(changes, "text", True), render(changes, "markdown", True)
        self.assertIn(r"a\u{a}::error::", text)
        self.assertNotIn("\x1b", visible(raw))
        self.assertNotIn("\u202e", md)
        self.assertIn("&lt;img&gt;", md)
        self.assertIn("&#64;mention", md)
        self.assertNotIn("[link](https://example.com)", md)


class CLITests(unittest.TestCase):
    def test_googletest_suppressed_case_does_not_count_as_resolved(self):
        cases = '<testcase classname="Checkout" name="DISABLED_Busy"'
        self.base.write_text(
            f'<testsuite>{cases} status="run" result="completed"><failure/></testcase>'
            '</testsuite>',
            encoding="utf-8",
        )
        for attributes in ('status="notrun" result="suppressed"', 'status="notrun"'):
            with self.subTest(attributes=attributes):
                self.head.write_text(
                    f'<testsuite>{cases} {attributes}/></testsuite>', encoding="utf-8",
                )
                out = io.StringIO()
                with redirect_stdout(out):
                    status = main([
                        "--base", str(self.base), "--head", str(self.head),
                        "--format", "json", "--fail-on-not-run",
                    ])
                report = json.loads(out.getvalue())
                self.assertEqual(status, 1)
                self.assertEqual(report["gate_reasons"], ["not_run"])
                self.assertEqual(report["counts"]["resolved_failure"], 0)
                self.assertEqual(report["cases"][0]["head"]["attempts"], {"skip": 1})

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.base = root / "base.xml"
        self.head = root / "head.xml"
        self.out = root / "out.json"
        self.base.write_text('<testsuite><testcase name="a"/></testsuite>', encoding="utf-8")
        self.head.write_text('<testsuite><testcase name="a"><failure/></testcase></testsuite>', encoding="utf-8")

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = main(["--base", str(self.base), "--head", str(self.head), *args])
        return status, out.getvalue(), err.getvalue()

    def test_exit_one_still_writes_report(self):
        status, out, error = self.invoke("--format", "json", "--output", str(self.out))
        self.assertEqual((status, out, error), (1, "", ""))
        data = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], 1)
        self.assertTrue(data["gate_failed"])
        self.assertEqual(data["counts"]["new_failure"], 1)

    def test_oversized_literal_selection_fails_before_glob_expansion(self):
        from junit_triage.parser import MAX_FILES

        with redirect_stderr(io.StringIO()) as err:
            code = main(
                ["--base", str(self.base)] * (MAX_FILES + 1)
                + ["--base-glob", str(self.base.with_name("no-report-*")), "--head", str(self.head)]
            )
        self.assertEqual(code, 2)
        self.assertIn(f"baseline: at most {MAX_FILES} reports", err.getvalue())

    def test_no_new_failure_exits_zero(self):
        self.base.write_bytes(self.head.read_bytes())
        code, text, _ = self.invoke()
        self.assertEqual(code, 0)
        self.assertIn("Known: 1", text)

    def test_pass_in_one_shard_is_not_hidden_by_skip_in_another(self):
        self.base.write_text(
            '<testsuite><testcase name="a"><failure/></testcase></testsuite>', encoding="utf-8"
        )
        self.head.write_text('<testsuite><testcase name="a"/></testsuite>', encoding="utf-8")
        skip_shard = self.head.with_name("skip-shard.xml")
        skip_shard.write_text(
            '<testsuite><testcase name="a"><skipped/></testcase></testsuite>',
            encoding="utf-8",
        )
        code, output, error = self.invoke("--head", str(skip_shard), "--format", "json")
        self.assertEqual((code, error), (0, ""))
        report = json.loads(output)
        self.assertEqual(report["counts"]["resolved_failure"], 1)
        self.assertEqual(report["counts"]["not_run"], 0)
        row = report["cases"][0]
        self.assertEqual(row["head"]["status"], "pass")
        self.assertEqual(row["head"]["attempts"], {"pass": 1, "skip": 1})
        code, text, _ = self.invoke("--head", str(skip_shard))
        self.assertEqual(code, 0)
        self.assertIn("- a (failure → pass)", text)

    def test_not_run_gate_blocks_previous_failures_only_skipped(self):
        self.base.write_text(
            '<testsuite><testcase name="a"><failure/></testcase><testcase name="b"/></testsuite>',
            encoding="utf-8",
        )
        self.head.write_text(
            '<testsuite><testcase name="a"><skipped/></testcase>'
            '<testcase name="b"><skipped/></testcase></testsuite>',
            encoding="utf-8",
        )
        self.assertEqual(self.invoke("--fail-on-missing")[0], 0)
        for policy in ("--fail-on-new", "--fail-on-any"):
            with self.subTest(policy=policy):
                status, output, error = self.invoke(policy, "--fail-on-not-run", "--format", "json")
                self.assertEqual((status, error), (1, ""))
                self.assertEqual(json.loads(output)["counts"]["not_run"], 1)
        self.assertEqual(self.invoke("--exit-zero", "--fail-on-not-run")[0], 0)
        passing = self.head.with_name("pass-shard.xml")
        passing.write_text('<testsuite><testcase name="a"/></testsuite>', encoding="utf-8")
        self.assertEqual(self.invoke("--fail-on-not-run", "--head", str(passing))[0], 0)

    def test_json_gate_reasons_are_ordered_and_independent_of_report_counts(self):
        self.base.write_text(
            '<testsuite><testcase name="known"><failure/></testcase>'
            '<testcase name="skipped"><failure/></testcase><testcase name="missing"/></testsuite>',
            encoding="utf-8",
        )
        self.head.write_text(
            '<testsuite><testcase name="known"><failure/></testcase>'
            '<testcase name="skipped"><skipped/></testcase>'
            '<testcase name="new"><failure/></testcase></testsuite>',
            encoding="utf-8",
        )
        flags = ("--fail-on-missing", "--fail-on-not-run", "--format", "json", "--summary-only")
        for policy, expected in (
            ("--fail-on-any", ["new_failure", "known_failure", "missing", "not_run"]),
            ("--fail-on-new", ["new_failure", "missing", "not_run"]),
            ("--exit-zero", []),
        ):
            with self.subTest(policy=policy):
                code, output, error = self.invoke(policy, *flags)
                report = json.loads(output)
                self.assertEqual((code, error), (int(bool(expected)), ""))
                self.assertEqual(report["gate_reasons"], expected)
                self.assertEqual(report["counts"]["missing"], 1)
                self.assertEqual(report["counts"]["not_run"], 1)

    def test_human_reports_explain_which_categories_blocked(self):
        self.base.write_text(
            '<testsuite><testcase name="known"><failure/></testcase>'
            '<testcase name="skipped"><failure/></testcase><testcase name="missing"/></testsuite>',
            encoding="utf-8",
        )
        self.head.write_text(
            '<testsuite><testcase name="known"><failure/></testcase>'
            '<testcase name="skipped"><skipped/></testcase>'
            '<testcase name="new"><failure message="private diagnostic"/></testcase></testsuite>',
            encoding="utf-8",
        )
        reasons = "Blocking results: New failures (1); Missing cases (1); Previous failures now skipped (1)"
        for format_name in ("text", "markdown", "pr-comment", "html"):
            with self.subTest(format_name=format_name):
                flags = (
                    "--format", format_name, "--summary-only", "--fail-on-missing", "--fail-on-not-run",
                )
                code, output, error = self.invoke(*flags)
                self.assertEqual((code, error), (1, ""))
                self.assertIn(reasons, output)
                self.assertNotIn("private diagnostic", output)
                self.assertNotIn("Blocking results:", self.invoke("--exit-zero", *flags)[1])

    def test_missing_flag_exits_one_without_failures(self):
        self.head.write_text('<testsuite><testcase name="new"/></testsuite>', encoding="utf-8")
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--fail-on-missing")[0], 1)

    def test_malformed_does_not_replace_existing_output(self):
        self.out.write_text("existing", encoding="utf-8")
        self.head.write_text("<testsuite", encoding="utf-8")
        code, _, error = self.invoke("--output", str(self.out))
        self.assertEqual(code, 2)
        self.assertIn("head.xml", error)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "existing")

    def test_does_not_overwrite_input(self):
        before = self.head.read_bytes()
        code, _, error = self.invoke("--output", str(self.head))
        self.assertEqual(code, 2)
        self.assertIn("overwrite", error)
        self.assertEqual(self.head.read_bytes(), before)

    def test_missing_output_directory_is_reported(self):
        code, _, error = self.invoke("--output", str(self.out / "not-present"))
        self.assertEqual(code, 2)
        self.assertIn("not-present", error)
