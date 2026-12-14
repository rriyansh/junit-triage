import json
import tempfile
import unittest
from pathlib import Path

from junit_triage.compare import compare_reports, gate_failed
from junit_triage.model import Status
from junit_triage.parser import read_report
from junit_triage.signature import failure_detail, normalize


class SignatureTests(unittest.TestCase):
    def detail(
        self, message, trace="", error_type="AssertionError", status=Status.FAILURE
    ):
        return failure_detail(status, error_type, message, trace)

    def test_iso_timestamps_with_zone(self):
        first = self.detail("Finished 2026-02-01T12:34:56.234Z")
        second = self.detail("Finished 2025-12-30T20:40:32+02:30")
        self.assertEqual(first.fingerprint, second.fingerprint)

    def test_labeled_epoch_timestamps(self):
        self.assertEqual(
            self.detail("Time_MS = 1710234567890").fingerprint,
            self.detail("Time_MS = 1764555555555").fingerprint,
        )

    def test_python_object_address_not_identity(self):
        self.assertEqual(
            self.detail("<thing.X object at 0x7fcb3155>").fingerprint,
            self.detail("<thing.X object at 0x7f123333>").fingerprint,
        )

    def test_bare_hex_assertion_values_preserved(self):
        self.assertNotEqual(
            self.detail("assert 0xFFAB == 0xBEEF").fingerprint,
            self.detail("assert 0x2222 == 0xBEEF").fingerprint,
        )

    def test_non_timestamp_numbers_preserved(self):
        self.assertNotEqual(
            self.detail("expected 500 got 200").fingerprint,
            self.detail("expected 500 got 404").fingerprint,
        )

    def test_numbers_in_parameterized_names_are_not_normalized(self):
        self.assertEqual(normalize("case[code=404]"), "case[code=404]")

    def test_distinct_error_types(self):
        self.assertNotEqual(
            self.detail("wrong value", error_type="TypeError").fingerprint,
            self.detail("wrong value", error_type="ValueError").fingerprint,
        )

    def test_error_and_failure_stay_distinct(self):
        self.assertNotEqual(
            self.detail("bad", status=Status.ERROR).fingerprint,
            self.detail("bad").fingerprint,
        )

    def test_python_trace_frame_lines(self):
        a = 'Traceback:\n  File "/test/a.py", line 123, in check\n    assert foo\nAssertionError'
        b = a.replace("line 123", "line 98")
        self.assertEqual(self.detail("", a).fingerprint, self.detail("", b).fingerprint)

    def test_java_trace_frame_lines(self):
        a = "NullPointerException\n\tat example.Foo.check(Foo.java:123)"
        self.assertEqual(
            self.detail("", a).fingerprint,
            self.detail("", a.replace(":123", ":88")).fingerprint,
        )

    def test_go_panic_keeps_identity_when_stack_execution_details_change(self):
        first = (
            "panic: duplicate task\n\n"
            "goroutine 7 gp=0xc0001a4000 m=1 mp=0xc000100008 [running]:\n"
            "example.com/worker.process()\n"
            "\t/tmp/go project/worker.go:31 +0x52 fp=0xc000064f18 sp=0xc000064ec0 pc=0x481052\n"
            "created by main.main in goroutine 1\n"
            "\t/tmp/go project/main.go:18 +0x25"
        )
        second = (
            "panic: duplicate task\n\n"
            "goroutine 19 gp=0xc000185000 m=2 mp=0xc000188008 [running]:\n"
            "example.com/worker.process()\n"
            "\t/tmp/go project/worker.go:88 +0x87 fp=0xc000085118 sp=0xc0000850c0 pc=0x488087\n"
            "created by main.main in goroutine 12\n"
            "\t/tmp/go project/main.go:33 +0x89"
        )
        baseline = self.detail("", first)
        self.assertEqual(baseline.fingerprint, self.detail("", second).fingerprint)
        self.assertIn(" +0x52 fp=", baseline.trace)
        for old, new in (
            ("duplicate task", "cancelled task"),
            ("worker.go", "dispatch.go"),
            ("worker.process", "worker.dispatch"),
            ("[running]", "[chan receive]"),
        ):
            with self.subTest(old=old):
                self.assertNotEqual(
                    baseline.fingerprint, self.detail("", second.replace(old, new)).fingerprint,
                )

    def test_go_panic_without_system_stack_fields(self):
        first = "goroutine 7 [running]:\nmain.main()\n\tmain.go:12 +0x34"
        second = "goroutine 8 [running]:\nmain.main()\n\tmain.go:36 +0x48"
        self.assertEqual(self.detail("", first).fingerprint, self.detail("", second).fingerprint)

    def test_go_like_assertion_numbers_are_not_stack_metadata(self):
        first = "goroutine 7 was expected\nmask.go:3 +0x34"
        second = "goroutine 7 was expected\nmask.go:3 +0xff"
        self.assertNotEqual(self.detail(first).fingerprint, self.detail(second).fingerprint)

    def test_node_trace_line_and_column(self):
        a = "Error: bad\n    at handler (/workspace/project/test.ts:12:4)"
        self.assertEqual(
            self.detail("", a).fingerprint,
            self.detail("", a.replace(":12:4", ":198:2")).fingerprint,
        )

    def test_node_trace_line_and_column_in_paths_with_spaces(self):
        frames = (
            "    at check (/tmp/JUnit quality suite/case.cjs:2:26)",
            r"    at check (C:\Program Files (x86)\Quality Suite\case.js:2:26)",
            "    at /tmp/JUnit quality suite/case.ts:2:26",
            r"    at C:\Quality (new)\case.mjs:2:26",
        )
        for frame in frames:
            with self.subTest(frame=frame):
                baseline = self.detail("", frame).fingerprint
                self.assertEqual(
                    baseline,
                    self.detail("", frame.replace(":2:26", ":3:28")).fingerprint,
                )
                self.assertNotEqual(
                    baseline, self.detail("", frame.replace("case.", "other.")).fingerprint
                )

    def test_node_commonjs_async_frame_coordinates_are_not_failure_identity(self):
        trace = "Error: bad\n    at async TestContext.outer (/workspace/fixture.cjs:1:130)"
        baseline = self.detail("", trace)
        self.assertEqual(
            baseline.fingerprint, self.detail("", trace.replace(":1:130", ":2:131")).fingerprint
        )
        self.assertEqual(baseline.trace, trace)
        self.assertNotEqual(
            baseline.fingerprint, self.detail("", trace.replace(".outer", ".other")).fingerprint
        )

    def test_node_esm_file_url_frame_coordinates_are_not_failure_identity(self):
        trace = (
            "Error: bad\n"
            "    at TestContext.<anonymous> (file:///workspace/my%20project/check.test.mjs:12:4)\n"
            "    at file:///C:/project/helper.mjs:7:8"
        )
        baseline = self.detail("", trace)
        shifted = trace.replace(":12:4", ":55:22").replace(":7:8", ":9:12")
        self.assertEqual(baseline.fingerprint, self.detail("", shifted).fingerprint)
        self.assertEqual(baseline.trace, trace)
        for change in (
            trace.replace("helper.mjs", "different.mjs"),
            trace.replace("TestContext", "OtherContext"),
            trace.replace("Error: bad", "Error: worse"),
        ):
            self.assertNotEqual(baseline.fingerprint, self.detail("", change).fingerprint)

    def test_file_locations_in_assertion_text_stay_meaningful(self):
        message = "Expected /tmp/Quality Suite/case.js:2:26"
        self.assertNotEqual(
            self.detail(message).fingerprint,
            self.detail(message.replace(":2:26", ":3:28")).fingerprint,
        )

    def test_windows_frame_drive(self):
        a = r"Error" + "\n" + r"    at handler (C:\code\test.ts:12:4)"
        self.assertEqual(
            self.detail("", a).fingerprint,
            self.detail("", a.replace(":12:4", ":198:2")).fingerprint,
        )

    def test_python_source_locations(self):
        self.assertEqual(
            self.detail("", "/home/check.py:92: ValueError").fingerprint,
            self.detail("", "/home/check.py:87: ValueError").fingerprint,
        )

    def test_distinct_source_files_and_functions(self):
        a = "Error: bad\n    at handler (/project/test.ts:12:4)"
        base = self.detail("", a).fingerprint
        self.assertNotEqual(
            base, self.detail("", a.replace("test.ts", "other.ts")).fingerprint
        )
        self.assertNotEqual(
            base, self.detail("", a.replace("handler", "other")).fingerprint
        )

    def test_crlf_and_edge_whitespace(self):
        self.assertEqual(
            self.detail("", "a\r\nb   ").fingerprint,
            self.detail("", "a\nb").fingerprint,
        )

    def test_normalization_is_idempotent(self):
        payload = "on 2026-02-01T12:34:56Z\n at handler (/x/a.ts:12:34)"
        self.assertEqual(normalize(normalize(payload)), normalize(payload))

    def test_controls_are_escaped_in_opt_in_details(self):
        raw = "\x1b\u202e"
        d = self.detail(raw, raw)
        for part in (d.message, d.trace):
            self.assertNotIn("\x1b", part)
            self.assertNotIn("\u202e", part)
            self.assertIn(r"\u{1b}", part)

    def test_field_boundaries_are_not_ambiguous(self):
        self.assertNotEqual(
            self.detail("a", "bc").fingerprint, self.detail("ab", "c").fingerprint
        )

    def test_signature_is_full_sha256_hex(self):
        self.assertRegex(self.detail("a").fingerprint, r"^[a-f0-9]{64}$")

    def test_blank_diagnostics_ignore_whitespace(self):
        blank = self.detail("").fingerprint
        self.assertEqual(blank, self.detail(" \t", "\r\n ").fingerprint)
        self.assertNotEqual(blank, self.detail("", "Error: timeout").fingerprint)


class SignatureComparisonTests(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.root = Path(data.name)

    def report(self, fragments, path="report.xml"):
        file = self.root / path
        file.write_text("<testsuite>" + fragments + "</testsuite>", encoding="utf-8")
        return read_report([file])

    def _testcase(self, result):
        return f'<testcase classname="C" name="test[404]">{result}</testcase>'

    def row(self, base_result, head_result):
        b = self.report(self._testcase(base_result), "base.xml")
        h = self.report(self._testcase(head_result), "head.xml")
        return compare_reports(b, h)[0]

    def test_known_when_only_diagnostics_noise_changed(self):
        row = self.row(
            '<failure type="E">File "a.py", line 105, in run</failure>',
            '<failure type="E">File "a.py", line 59, in run</failure>',
        )
        self.assertEqual(row.category, "known_failure")

    def test_different_signature_in_existing_failure_is_new(self):
        row = self.row(
            '<failure message="expected 12"/>', '<failure message="expected 22"/>'
        )
        self.assertEqual(row.category, "new_failure")
        self.assertTrue(gate_failed([row], False))

    def test_pass_to_unspecified_failure_always_new(self):
        self.assertEqual(self.row("", "<failure/>").category, "new_failure")

    def test_baseline_without_diagnostic_is_conservatively_known(self):
        self.assertEqual(
            self.row("<failure/>", '<failure message="new"/>').category, "known_failure"
        )

    def test_head_without_diagnostic_is_conservatively_known(self):
        self.assertEqual(
            self.row('<failure message="base"/>', "<failure/>").category,
            "known_failure",
        )

    def test_type_only_failure_can_be_compared(self):
        self.assertEqual(
            self.row('<error type="Base"/>', '<error type="New"/>').category,
            "new_failure",
        )

    def test_duplicate_attempts_and_preexisting_signature(self):
        b = self.report(self._testcase('<failure message="error 3"/>'), "base.xml")
        h = self.report(
            self._testcase('<failure message="error 3"/>') + self._testcase(""),
            "head.xml",
        )
        row = compare_reports(b, h)[0]
        self.assertEqual(row.category, "known_failure")
        self.assertTrue(row.head.mixed)

    def test_new_attempt_signature_despite_known_retry(self):
        b = self.report(self._testcase('<failure message="error 3"/>'), "base.xml")
        h = self.report(
            self._testcase('<failure message="error 3"/>')
            + self._testcase('<failure message="error 4"/>'),
            "head.xml",
        )
        self.assertEqual(compare_reports(b, h)[0].category, "new_failure")

    def test_blank_attempt_disables_signature_comparison(self):
        b = self.report(
            self._testcase('<failure message="error 3"/>')
            + self._testcase("<failure/>"),
            "base.xml",
        )
        h = self.report(self._testcase('<failure message="error 4"/>'), "head.xml")
        row = compare_reports(b, h)[0]
        self.assertFalse(row.base.comparable)
        self.assertEqual(row.category, "known_failure")

    def test_json_contains_fingerprints_not_raw_data(self):
        row = self.row(
            "", '<failure message="SECRET_SENTINEL">TRACE_SENTINEL</failure>'
        )
        output = json.dumps(row.to_dict())
        self.assertIn("failure_signatures", output)
        self.assertNotIn("SECRET_SENTINEL", output)
        self.assertNotIn("TRACE_SENTINEL", output)

    def test_only_current_signature_subset_is_known(self):
        b = self.report(
            self._testcase('<failure message="a"/>')
            + self._testcase('<failure message="b"/>'),
            "base.xml",
        )
        h = self.report(self._testcase('<failure message="b"/>'), "head.xml")
        self.assertEqual(compare_reports(b, h)[0].category, "known_failure")
