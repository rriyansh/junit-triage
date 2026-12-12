import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_does_not_confuse_nested_error_text_with_outcome(self):
        p = self.write('<testsuite><testcase name="a"><system-out>&lt;error&gt;</system-out></testcase></testsuite>')
        self.assertEqual(read_report([p])[CaseKey("suite", (), "a")].worst, Status.PASS)

    def test_truncated_invalid_root_missing_name_or_empty(self):
        for xml in (
            '<testsuite><testcase name="a"/>', '<html><testcase name="a"/></html>',
            '<testsuite><testcase name=" "/></testsuite>', '<testsuite/>',
            '<testsuites><testcase name="a"/></testsuites>', '',
        ):
            with self.subTest(xml=xml), self.assertRaises(InputError):
                read_report([self.write(xml)])

    def test_duplicate_file_rejected(self):
        path = self.write('<testsuite><testcase name="a"/></testsuite>')
        with self.assertRaisesRegex(InputError, "more than once"):
            read_report([path, path])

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
