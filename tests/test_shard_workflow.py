"""Integration checks for shard discovery and the counts-only fast path."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ShardWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        for side in ("base", "head"):
            for shard in ("unit tests", "integration"):
                directory = self.directory / side / shard
                directory.mkdir(parents=True)
                outcome = (
                    '<failure message="broken"/>'
                    if side == "head" and shard == "unit tests"
                    else ""
                )
                (directory / "junit.xml").write_text(
                    f'<testsuite><testcase name="{shard}">{outcome}</testcase></testsuite>',
                    encoding="utf-8",
                )

    def call(self, *args: str, action: bool = False, **updates: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "junit_triage", *args]
        if action:
            command = [sys.executable, "-I", str(ROOT / "scripts" / "action_runner.py")]
        return subprocess.run(
            command,
            cwd=self.directory,
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT / "src"),
                "JUNIT_TRIAGE_BASE": "",
                "JUNIT_TRIAGE_HEAD": "",
                "JUNIT_TRIAGE_BASE_GLOB": "base/*/junit.xml",
                "JUNIT_TRIAGE_HEAD_GLOB": "head/*/junit.xml",
                "GITHUB_OUTPUT": str(self.directory / "outputs"),
                "GITHUB_STEP_SUMMARY": str(self.directory / "summary"),
                **updates,
            },
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )

    def test_counts_fast_path_matches_detailed_gate_and_json(self) -> None:
        options = ("--base-glob", "base/*/junit.xml", "--head-glob", "head/*/junit.xml", "--format", "json")
        detailed = self.call(*options)
        compact = self.call(*options, "--summary-only")
        self.assertEqual(detailed.returncode, 1, detailed.stderr)
        self.assertEqual(compact.returncode, 1, compact.stderr)
        expected = json.loads(detailed.stdout)
        self.assertEqual(expected.pop("cases")[0]["identity"]["name"], "integration")
        self.assertEqual(json.loads(compact.stdout), expected)
        self.assertEqual(expected["counts"]["new_failure"], 1)

    def test_missing_or_overlapping_patterns_are_input_errors(self) -> None:
        common = ("--base-glob", "base/*/junit.xml", "--head-glob", "head/*/junit.xml", "--exit-zero")
        for flags, message in (
            (("--head-glob", "not-here/*.xml"), "matched no reports"),
            (("--head", "head/integration/junit.xml"), "supplied more than once"),
            (("--base-glob", "base/**/*.xml"), "cannot use recursive"),
        ):
            with self.subTest(flags=flags):
                result = self.call(*common, *flags)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(message, result.stderr)

    def test_glob_is_capped_before_parsing(self) -> None:
        for index in range(65):
            (self.directory / "base" / f"{index}.xml").write_text("not XML", encoding="utf-8")
        result = self.call("--base-glob", "base/*.xml", "--head-glob", "head/*/junit.xml")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("at most 64 reports", result.stderr)

    def test_action_writes_outputs_for_globs_even_when_gate_blocks(self) -> None:
        result = self.call(action=True, JUNIT_TRIAGE_SUMMARY_ONLY="true")
        self.assertEqual(result.returncode, 1, result.stderr)
        outputs = (self.directory / "outputs").read_text(encoding="utf-8")
        self.assertIn("new-failures=1", outputs)
        self.assertIn("gate-failed=true", outputs)
        self.assertNotIn("unit tests", (self.directory / "summary").read_text(encoding="utf-8"))
        invalid = self.call(action=True, JUNIT_TRIAGE_HEAD_GLOB="head/not-found*.xml")
        self.assertEqual(invalid.returncode, 2, invalid.stderr)
        self.assertEqual((self.directory / "outputs").read_text(encoding="utf-8"), outputs)
