import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

from junit_triage.model import CaseKey, Status
from junit_triage.parser import InputError, read_report


class CoreBoundariesTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)

    def write(self, xml, filename="t.xml"):
        target = self.root / filename
        if isinstance(xml, str):
            xml = xml.encode("utf-8")
        target.write_bytes(xml)
        return target

    def test_nested_suites_without_classname_remain_distinct(self):
        p = self.write(
            '<testsuites><testsuite name="top"><testsuite name="nested">'
            '<testcase name="one[01]"/><testcase name="one[1]"/>'
            '</testsuite><testcase name="one[01]"/></testsuite></testsuites>'
        )
        self.assertEqual(len(read_report([p])), 3)

    def test_external_doctype_is_rejected(self):
        p = self.write('<!DOCTYPE testsuite SYSTEM "file:///unavailable"><testsuite/>')
        with self.assertRaisesRegex(InputError, "DTD"):
            read_report([p])

    def test_failure_body_spans_read_chunks(self):
        trace = "start\n" + ("x" * 200) + "\nend"
        p = self.write(
            '<testsuite><testcase name="x"><system-out>'
            + "x" * 64_500
            + "</system-out><failure>"
            + trace
            + "</failure></testcase></testsuite>"
        )
        obs = next(iter(read_report([p]).values()))
        self.assertEqual(next(iter(obs.details.values())).trace, trace)

    def test_long_diagnostic_is_clipped_and_incomparable(self):
        xml = (
            '<testsuite><testcase name="x"><failure>'
            + ("x" * 9_000)
            + "</failure></testcase></testsuite>"
        )
        obs = next(iter(read_report([self.write(xml)]).values()))
        self.assertFalse(obs.comparable)
        trace = next(iter(obs.details.values())).trace
        self.assertLess(len(trace), 8_250)
        self.assertIn("diagnostic truncated", trace)

    def test_same_signature_on_retries_does_not_consume_fingerprint_slots(self):
        body = '<testcase name="x"><failure message="same"/></testcase>' * 6
        with patch("junit_triage.parser.MAX_DETAILS_PER_CASE", 1):
            obs = next(
                iter(
                    read_report(
                        [self.write("<testsuite>" + body + "</testsuite>")]
                    ).values()
                )
            )
        self.assertEqual(len(obs.details), 1)
        self.assertEqual(obs.outcomes[Status.FAILURE], 6)

    def test_fingerprint_budget_is_applied_across_shards(self):
        a = self.write(
            '<testsuite><testcase name="x"><failure message="one"/></testcase></testsuite>'
        )
        b = self.write(
            '<testsuite><testcase name="x"><failure message="two"/></testcase></testsuite>',
            "b.xml",
        )
        with (
            patch("junit_triage.parser.MAX_DETAILS_PER_CASE", 1),
            self.assertRaisesRegex(InputError, "unique diagnostics"),
        ):
            read_report([a, b])

    def test_total_diagnostic_budget_is_applied_across_shards(self):
        a = self.write(
            '<testsuite><testcase name="x"><failure message="one"/></testcase></testsuite>'
        )
        b = self.write(
            '<testsuite><testcase name="y"><failure message="two"/></testcase></testsuite>',
            "b.xml",
        )
        with (
            patch("junit_triage.parser.MAX_DETAILS_CHARS_PER_SIDE", 100),
            self.assertRaisesRegex(InputError, "retained diagnostics"),
        ):
            read_report([a, b])

    def test_empty_failure_element_keeps_status(self):
        p = self.write(
            '<testsuite><testcase name="x"><failure> \n </failure></testcase></testsuite>'
        )
        row = next(iter(read_report([p]).values()))
        self.assertEqual(row.worst, Status.FAILURE)
        self.assertFalse(row.comparable)

    def test_cdata_inside_failure_is_captured_as_literal_text(self):
        p = self.write(
            '<testsuite><testcase name="x"><failure><![CDATA[<not-a-tag>]]></failure></testcase></testsuite>'
        )
        row = next(iter(read_report([p]).values()))
        self.assertEqual(next(iter(row.details.values())).trace, "<not-a-tag>")

    def test_cdata_outside_diagnostics_does_not_affect_signatures(self):
        p = self.write(
            '<testsuite><testcase name="x"><system-out><![CDATA[<error>]]></system-out></testcase></testsuite>'
        )
        self.assertEqual(next(iter(read_report([p]).values())).worst, Status.PASS)

    def test_malformed_junit_structures_fail_closed(self):
        samples = [
            '<testsuites><testcase name="x"><testcase name="z"/></testcase></testsuites>',
            '<testsuite><testcase name="x"><testcase name="y"/></testcase></testsuite>',
            '<testsuite><x><testsuite><testcase name="x"/></testsuite></x></testsuite>',
            '<testsuite><testcase name="x"/></testsuites>',
            '<testsuite><testcase name="x"></testsuite>',
            '<testsuite><testcase name="x"/></testsuite>trailing',
        ]
        for sample in samples:
            with self.subTest(sample=sample), self.assertRaises(InputError):
                read_report([self.write(sample)])

    def test_seeded_utf8_truncation_fuzz(self):
        data = '<testsuites><testsuite><testcase name="x_日本"><failure>unexpected</failure></testcase></testsuite></testsuites>'.encode()
        for cut in random.Random(42).sample(range(len(data)), 32):
            with self.subTest(cut=cut), self.assertRaises(InputError):
                read_report([self.write(data[:cut])])

    def test_seeded_parameter_identity_roundtrip(self):
        rng = random.Random(1337)
        names = {f"test_case[{rng.randint(-10000, 10001)} & ü]" for _ in range(64)}
        body = "".join(f'<testcase name="{escape(name)}"/>' for name in names)
        result = read_report(
            [self.write('<testsuite name="s">' + body + "</testsuite>")]
        )
        self.assertEqual(
            set(result), {CaseKey("suite", ("s",), name) for name in names}
        )
