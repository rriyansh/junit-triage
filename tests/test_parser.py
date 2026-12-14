import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from junit_triage.compare import compare_reports
from junit_triage.model import CaseKey, Status
from junit_triage.parser import InputError, read_report


class ParserTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, xml, name="case.xml"):
        path = self.root / name
        path.write_bytes(xml.encode("utf-8") if isinstance(xml, str) else xml)
        return path

    def test_suite_and_suites(self):
        for xml in (
            '<testsuite><testcase name="a"/></testsuite>',
            '<testsuites><testsuite><testcase name="a"/></testsuite></testsuites>',
        ):
            with self.subTest(xml=xml):
                self.assertEqual(read_report([self.write(xml)])[CaseKey("suite", (), "a")].worst, Status.PASS)

    def test_node_reporter_root_cases_can_coexist_with_named_suites(self):
        report = self.write("""<?xml version="1.0" encoding="utf-8"?>
        <testsuites>
          <testcase name="plain" classname="test" time="0.001" file="/example/check.test.mjs">
            <failure type="testCodeFailure" message="broken">Error: broken</failure>
          </testcase>
          <testsuite name="suite">
            <testcase name="nested" classname="suite" time="0.001"/>
          </testsuite>
        </testsuites>""")
        rows = read_report([report])
        self.assertEqual(rows[CaseKey("class", ("test",), "plain")].worst, Status.FAILURE)
        self.assertEqual(rows[CaseKey("class", ("suite",), "nested")].worst, Status.PASS)

    def test_namespaced_nested_suites(self):
        path = self.write('<j:testsuites xmlns:j="urn:junit"><j:testsuite name="a"><j:testsuite name="b"><j:testcase name="works"><j:error/></j:testcase></j:testsuite></j:testsuite></j:testsuites>')
        self.assertEqual(read_report([path])[CaseKey("suite", ("a", "b"), "works")].worst, Status.ERROR)

    def test_classname_identity_is_independent_of_shard_suite(self):
        one = self.write('<testsuite name="s1"><testcase classname="C" name="abc"><failure/></testcase></testsuite>')
        two = self.write('<testsuite name="s2"><testcase classname="C" name="abc"/></testsuite>', "other.xml")
        result = read_report([one, two])
        self.assertEqual(len(result), 1)
        row = result[CaseKey("class", ("C",), "abc")]
        self.assertEqual(row.outcomes, {Status.PASS: 1, Status.FAILURE: 1})
        self.assertTrue(row.mixed)

    def test_class_and_suite_fallback_do_not_collide(self):
        p = self.write('<testsuite name="C"><testcase classname="C" name="a"/><testcase name="a"/></testsuite>')
        self.assertEqual(len(read_report([p])), 2)

    def test_counts_xml_cases_instead_of_trusting_summary(self):
        p = self.write('<testsuite tests="0" failures="0"><testcase name="a"><failure/><error/></testcase></testsuite>')
        self.assertEqual(read_report([p])[CaseKey("suite", (), "a")].worst, Status.ERROR)

    def test_surefire_rerun_diagnostics_preserve_the_primary_outcome(self):
        xml = """<testsuite><testcase name="retry">
            <failure type="AssertionError" message="original failure">first trace</failure>
            <rerunError type="IOException" message="retry error">
                <stackTrace>retry trace</stackTrace>
                <system-out>irrelevant stdout</system-out><system-err>irrelevant stderr</system-err>
            </rerunError>
        </testcase></testsuite>"""
        base = read_report([self.write(xml, "surefire-base.xml")])
        key = CaseKey("suite", (), "retry")
        self.assertEqual(base[key].outcomes, {Status.FAILURE: 1})
        self.assertTrue(base[key].comparable)
        details = {item.status: item for item in base[key].details.values()}
        self.assertEqual(details[Status.ERROR].trace, "retry trace")
        self.assertEqual(details[Status.FAILURE].trace, "first trace")
        logs_changed = xml.replace("irrelevant stdout", "different stdout")
        head = read_report([self.write(logs_changed, "surefire-head.xml")])
        self.assertEqual(compare_reports(base, head)[0].category, "known_failure")
        trace_changed = logs_changed.replace("retry trace", "new retry trace").replace(
            "rerunError", "rerunFailure"
        )
        head = read_report([self.write(trace_changed, "surefire-head.xml")])
        self.assertEqual(compare_reports(base, head)[0].category, "new_failure")

    def test_recovered_surefire_flake_remains_a_pass(self):
        path = self.write("""<testsuite><testcase name="recovered">
            <flakyFailure type="AssertionError"><stackTrace>historical failure</stackTrace></flakyFailure>
            <flakyError type="IOException"><stackTrace>historical error</stackTrace></flakyError>
        </testcase></testsuite>""")
        test = read_report([path])[CaseKey("suite", (), "recovered")]
        self.assertEqual(test.outcomes, {Status.PASS: 1})
        self.assertEqual(test.details, {})

    def test_persistent_surefire_retry_without_primary_failure_is_invalid(self):
        path = self.write('<testsuite><testcase name="broken"><rerunFailure/></testcase></testsuite>')
        with self.assertRaisesRegex(InputError, "requires a primary failure or error"):
            read_report([path])

    def test_does_not_confuse_nested_error_text_with_outcome(self):
        p = self.write('<testsuite><testcase name="a"><system-out>&lt;error&gt;</system-out></testcase></testsuite>')
        self.assertEqual(read_report([p])[CaseKey("suite", (), "a")].worst, Status.PASS)

    def test_truncated_invalid_root_missing_name_or_empty(self):
        for xml in (
            '<testsuite><testcase name="a"/>', '<html><testcase name="a"/></html>',
            '<testsuite><testcase name=" "/></testsuite>', '<testsuite/>',
            '<testsuites><properties><testcase name="a"/></properties></testsuites>',
            '<testsuite><testsuites><testcase name="a"/></testsuites></testsuite>', '',
        ):
            with self.subTest(xml=xml), self.assertRaises(InputError):
                read_report([self.write(xml)])

    def test_valid_empty_shards_do_not_discard_populated_reports(self):
        populated = self.write('<testsuite><testcase name="a"/></testsuite>')
        empty_suite = self.write('<testsuite tests="0" failures="0" errors="0"/>', "one.xml")
        empty_group = self.write('<testsuites><testsuite tests="0"/></testsuites>', "two.xml")
        result = read_report([empty_suite, populated, empty_group])
        self.assertEqual(result.keys(), {CaseKey("suite", (), "a")})

    def test_entirely_empty_side_is_rejected(self):
        first = self.write('<testsuite tests="0"/>')
        last = self.write('<testsuites/>', "other.xml")
        with self.assertRaisesRegex(InputError, "report group contains no test cases"):
            read_report([first, last])

    def test_empty_shard_claiming_results_is_rejected(self):
        populated = self.write('<testsuite><testcase name="a"/></testsuite>')
        for attr in ('tests="1"', 'failures="1"', 'errors="1"', 'skipped="1"', 'tests="unknown"'):
            with self.subTest(attr=attr):
                shard = self.write(
                    f'<testsuites><testsuite {attr}/></testsuites>', "other.xml"
                )
                with self.assertRaisesRegex(InputError, "suite counts claim results"):
                    read_report([populated, shard])

    def test_blank_or_truncated_shard_is_rejected_even_with_other_valid_tests(self):
        populated = self.write('<testsuite><testcase name="a"/></testsuite>')
        for xml in ('', '<testsuites>'):
            with self.subTest(xml=xml), self.assertRaises(InputError):
                read_report([populated, self.write(xml, "other.xml")])

    def test_duplicate_file_rejected(self):
        path = self.write('<testsuite><testcase name="a"/></testsuite>')
        with self.assertRaisesRegex(InputError, "more than once"):
            read_report([path, path])

    def test_duplicate_hard_link_rejected(self):
        source = self.write('<testsuite><testcase name="a"/></testsuite>')
        alias = self.root / "hard-link.xml"
        try:
            os.link(source, alias)
        except (OSError, NotImplementedError):
            self.skipTest("hard links unavailable on test filesystem")
        if not alias.stat().st_ino:
            self.skipTest("this filesystem does not report file identity")
        with self.assertRaisesRegex(InputError, "more than once"):
            read_report([source, alias])

    def test_identical_content_in_distinct_files_is_kept(self):
        text = '<testsuite><testcase name="a"/></testsuite>'
        source = self.write(text)
        distinct = self.write(text, "distinct.xml")
        observations = read_report([source, distinct])[CaseKey("suite", (), "a")]
        self.assertEqual(observations.outcomes, {Status.PASS: 2})

    def test_large_report_streams_across_chunks_and_keeps_order_independent_keys(self):
        size = 20_000
        with (self.root / "large.xml").open("w", encoding="utf-8") as report:
            report.write("<testsuite>")
            for n in reversed(range(size)):
                report.write(f'<testcase classname="Batch" name="item_{n:05d}"/>')
            report.write("</testsuite>")
        cases = read_report([self.root / "large.xml"])
        self.assertEqual(len(cases), size)
        for name in ("item_00000", "item_09999", "item_19999"):
            self.assertEqual(cases[CaseKey("class", ("Batch",), name)].worst, Status.PASS)

    def test_rejects_dtd_in_utf8_and_utf16(self):
        xml = '<!DOCTYPE testsuite [<!ENTITY greet "hi">]><testsuite><testcase name="&greet;"/></testsuite>'
        for encoding in ("utf-8", "utf-16"):
            with self.subTest(encoding=encoding), self.assertRaisesRegex(InputError, "DTD"):
                read_report([self.write(xml.encode(encoding))])

    def test_valid_utf16(self):
        xml = '<testsuite><testcase name="日本語"/></testsuite>'
        self.assertIn(CaseKey("suite", (), "日本語"), read_report([self.write(xml.encode("utf-16"))]))

    def test_size_depth_count_and_label_budgets(self):
        file = self.write('<testsuite><testcase name="a"/><testcase name="b"/></testsuite>')
        for constant, limit in (("MAX_FILE_BYTES", 20), ("MAX_GROUP_BYTES", 19), ("MAX_DEPTH", 1), ("MAX_OBSERVATIONS", 1), ("MAX_LABEL_LENGTH", 0), ("MAX_KEY_LENGTH", 0), ("MAX_FILES", 0)):
            with self.subTest(limit=constant), patch(f"junit_triage.parser.{constant}", limit), self.assertRaises(InputError):
                read_report([file])

    def test_missing_path_and_nonfile(self):
        for path in (self.root, self.root / "missing.xml"):
            with self.subTest(path=path), self.assertRaises(InputError):
                read_report([path])
