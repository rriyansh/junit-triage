import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import quoteattr

from junit_triage.cli import main

ROOT = Path(__file__).resolve().parents[1]


class OfflineReportTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src")
        return subprocess.run(
            [sys.executable, "-m", "junit_triage", *args],
            cwd=ROOT, env=env, capture_output=True, encoding="utf-8", check=False,
        )

    def test_sample_is_generated_by_real_cli(self) -> None:
        result = self.run_cli(
            "--base", "examples/baseline.xml", "--head", "examples/current.xml", "--format", "html",
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, (ROOT / "docs/try.html").read_text(encoding="utf-8"))
        self.assertIn("New failures (1)", result.stdout)
        self.assertIn("Known failures (1)", result.stdout)
        self.assertIn("Mixed current outcomes (1)", result.stdout)

    def test_html_escapes_labels_omits_traces_and_preserves_exit_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            base, head, out = (folder / n for n in ("base.xml", "head.xml", "result.html"))
            literal = '<CASE & "checkout">'
            case = f"<testcase name={quoteattr(literal)} classname='cart'>"
            base.write_text(f"<testsuite>{case}</testcase></testsuite>", encoding="utf-8")
            head.write_text(
                f"<testsuite>{case}<failure message='private diagnostic'>private trace</failure>"
                "</testcase></testsuite>",
                encoding="utf-8",
            )
            common = ("--base", str(base), "--head", str(head), "--format", "html")
            self.assertEqual(main([*common, "--output", str(out)]), 1)
            doc = out.read_text(encoding="utf-8")
            self.assertIn("&lt;CASE &amp; &quot;checkout&quot;&gt;", doc)
            self.assertNotIn(literal, doc)
            self.assertNotIn("private diagnostic", doc)
            self.assertNotIn("private trace", doc)
            self.assertNotIn("<script", doc)
            self.assertIn("default-src 'none'", doc)
            self.assertEqual(main([*common, "--exit-zero", "--summary-only", "--output", str(out)]), 0)
            compact = out.read_text(encoding="utf-8")
            self.assertIn("gate-disabled", compact)
            self.assertNotIn("&lt;CASE", compact)
            self.assertNotIn("<details", compact)
            self.assertEqual(main([
                "--base", str(base), "--head", str(base), "--format", "html", "--output", str(out),
            ]), 0)
            same = out.read_text(encoding="utf-8")
            self.assertIn("gate-passed", same)
            self.assertIn("No changes were found", same)

