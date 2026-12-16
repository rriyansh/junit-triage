import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from junit_triage.manifest import format_expected_tests, read_expected_tests
from junit_triage.model import CaseKey
from junit_triage.parser import InputError

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "junit_triage", *map(str, args)], cwd=ROOT,
        text=True, capture_output=True, check=False,
    )


class ManifestCommandTests(unittest.TestCase):
    def test_shard_roundtrip_is_deterministic_and_does_not_include_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first, second, manifest = (base / name for name in ("first.xml", "second.xml", "expect.json"))
            first.write_text(
                '<testsuite><testcase classname="Shop" name="coupon[10]"><failure>private trace</failure>'
                '</testcase></testsuite>', encoding="utf-8",
            )
            second.write_text(
                '<testsuite><testcase classname="Shop" name="coupon[10]"/>'
                '<testcase classname="Shop" name="refund"/></testsuite>', encoding="utf-8",
            )
            for path1, path2 in ((first, second), (second, first)):
                run = run_cli("manifest", "--report", path1, "--report", path2, "--output", manifest)
                self.assertEqual((run.returncode, run.stderr), (0, ""))
                data = manifest.read_bytes()
                if path1 == first:
                    initial = data
                else:
                    self.assertEqual(data, initial)
            self.assertNotIn(b"private trace", data)
            self.assertEqual({key.name for key in read_expected_tests(manifest)}, {"coupon[10]", "refund"})

            check = run_cli("--base", first, "--head", first, "--expected-tests", manifest, "--format", "json")
            self.assertEqual(check.returncode, 1)
            self.assertEqual(json.loads(check.stdout)["gate_reasons"], ["expected_missing"])

    def test_manifest_discovers_reference_shards_and_rejects_bad_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            first = parent / "a" / "junit.xml"
            second = parent / "b" / "junit.xml"
            output = parent / "expected.json"
            for path, name in ((first, "one"), (second, "two")):
                path.parent.mkdir()
                path.write_text(f'<testsuite><testcase classname="A" name="{name}"/></testsuite>',
                                encoding="utf-8")
            pattern = parent / "*" / "junit.xml"
            for flags in (("--report-glob", pattern),
                          ("--report", first, "--report-glob", second)):
                run = run_cli("manifest", *flags, "--output", output)
                self.assertEqual((run.returncode, run.stderr), (0, ""))
                self.assertEqual({key.name for key in read_expected_tests(output)}, {"one", "two"})

            baseline = output.read_bytes()
            for flags, message in (
                ((), "requires at least one report"),
                (("--report-glob", parent / "*.xml"), "matched no reports"),
                (("--report-glob", parent / "**" / "junit.xml"), "cannot use recursive"),
                (("--report", first, "--report-glob", pattern), "supplied more than once"),
            ):
                with self.subTest(flags=flags):
                    run = run_cli("manifest", *flags, "--output", output)
                    self.assertEqual(run.returncode, 2)
                    self.assertIn(message, run.stderr.lower())
                    self.assertEqual(output.read_bytes(), baseline)
            original = first.read_bytes()
            run = run_cli("manifest", "--report-glob", pattern, "--output", first)
            self.assertEqual(run.returncode, 2)
            self.assertIn("refusing to overwrite", run.stderr)
            self.assertEqual(first.read_bytes(), original)

    def test_manifest_glob_ignores_matching_directories_but_not_direct_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "tests.xml"
            report.write_text(
                '<testsuite><testcase classname="A" name="one"/></testsuite>', encoding="utf-8",
            )
            directory = root / "output.xml"
            directory.mkdir()
            manifest = root / "expected.json"
            run = run_cli("manifest", "--report-glob", root / "*.xml", "--output", manifest)
            self.assertEqual((run.returncode, run.stderr), (0, ""))
            self.assertEqual({key.name for key in read_expected_tests(manifest)}, {"one"})

            run = run_cli("manifest", "--report-glob", root / "output.*", "--output", manifest)
            self.assertEqual(run.returncode, 2)
            self.assertIn("matched no reports", run.stderr)

            run = run_cli("manifest", "--report", directory, "--output", manifest)
            self.assertEqual(run.returncode, 2)
            self.assertIn("regular file", run.stderr)

    def test_manifest_serialization_enforces_exact_byte_limit(self):
        keys = [CaseKey("class", ("Shop",), "rêfund"), CaseKey("class", ("Shop",), "total")]
        output = Path("expected.json")
        data = format_expected_tests(keys, output)
        exact_size = len(data.encode("utf-8"))
        with patch("junit_triage.manifest.MAX_MANIFEST_BYTES", exact_size):
            self.assertEqual(format_expected_tests(keys, output), data)
        with patch("junit_triage.manifest.MAX_MANIFEST_BYTES", exact_size - 1):
            with self.assertRaisesRegex(InputError, "exceeds 4 MiB"):
                format_expected_tests(keys, output)

    def test_rejects_writing_over_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.xml"
            original = b'<testsuite><testcase classname="A" name="x"/></testsuite>'
            path.write_bytes(original)
            run = run_cli("manifest", "--report", path, "--output", path)
            self.assertEqual(run.returncode, 2)
            self.assertIn("refusing to overwrite", run.stderr)
            self.assertEqual(path.read_bytes(), original)
