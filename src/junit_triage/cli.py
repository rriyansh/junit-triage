"""Command-line entry point and report output."""
import argparse
import os
import stat
import sys
from collections import Counter
from glob import iglob
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile

from .advisory import classify, render_advisory
from .compare import compare_reports, gate_categories
from .manifest import format_expected_tests, read_expected_tests
from .model import Report
from .parser import MAX_FILES, InputError, read_report
from .render import render, visible


def _version() -> str:
    try:
        return version("junit-triage")
    except PackageNotFoundError:
        return "development checkout"


def _report_paths(paths: list[Path], patterns: list[str], side: str) -> list[Path]:
    if len(paths) > MAX_FILES:
        raise InputError(f"{side}: at most {MAX_FILES} reports per side are supported")
    selected = list(paths)
    for pattern in patterns:
        if not pattern.strip() or "**" in pattern:
            raise InputError(f"{side} glob must be nonempty and cannot use recursive '**'")
        matches: list[str] = []
        for match in iglob(pattern):
            if Path(match).is_dir():
                continue
            if len(selected) + len(matches) >= MAX_FILES:
                raise InputError(f"{side}: at most {MAX_FILES} reports per side are supported")
            matches.append(match)
        if not matches:
            raise InputError(f"{side} glob matched no reports: {pattern}")
        selected.extend(Path(match) for match in sorted(matches))
    if not selected:
        raise InputError(f"{side} requires at least one report path or glob")
    return selected


def _write_file(path: Path, data: str, inputs: list[Path]) -> None:
    if path.exists() and any(path.samefile(source) for source in inputs):
        raise InputError("refusing to overwrite an input report")
    if not path.parent.is_dir():
        raise InputError(f"{path}: output directory does not exist")
    tmp: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as out:
            tmp = Path(out.name)
            out.write(data)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _github_path(name: str, inputs: list[Path], conflicts: list[Path]) -> Path:
    raw_path = os.environ.get(name)
    if not raw_path or not raw_path.strip():
        raise InputError(f"{name} is required but not configured")
    path = Path(raw_path)
    for output in conflicts:
        try:
            same_output = path.resolve() == output.resolve() or (
                path.exists() and output.exists() and path.samefile(output)
            )
        except RuntimeError as error:
            raise InputError(f"invalid output or {name} path") from error
        if same_output:
            raise InputError(f"{name} and other outputs must be different files")
    if path.is_symlink():
        raise InputError(f"{name} must not be a symbolic link")
    if path.exists() and any(path.samefile(source) for source in inputs):
        raise InputError(f"refusing to append {name} to an input report")
    return path


def _append_github(path: Path, data: str, inputs: list[Path], name: str) -> None:
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InputError(f"{name} must be a regular file")
        if any(os.path.samestat(info, source.stat()) for source in inputs):
            raise InputError(f"refusing to append {name} to an input report")
        payload = ("\n" + data).encode("utf-8")
        if info.st_size + len(payload) > 1_048_576:
            raise InputError(f"appending would exceed the 1 MiB {name} limit")
        with os.fdopen(fd, "ab", closefd=False) as stream:
            stream.write(payload)
    finally:
        os.close(fd)


def _manifest_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="junit-triage manifest",
        description="Save expected test identities from a known-complete reference run.",
    )
    parser.add_argument("--report", type=Path, action="append", default=[],
                        help="reference XML report; repeat for shards")
    parser.add_argument("--report-glob", action="append", default=[],
                        help="quoted reference shard pattern; repeatable")
    parser.add_argument("--output", type=Path, required=True,
                        help="atomically write manifest JSON to this file")
    options = parser.parse_args(argv)
    try:
        paths = _report_paths(options.report, options.report_glob, "reference")
        report = read_report(paths)
        _write_file(options.output, format_expected_tests(report, options.output), paths)
    except (InputError, OSError) as error:
        print(f"junit-triage manifest: {visible(str(error))}", file=sys.stderr)
        return 2
    return 0


def _advisory_report(
    paths: list[Path], side: str
) -> tuple[Report | None, bool, set[tuple[int, int]], set[Path]]:
    if len(paths) > MAX_FILES:
        raise InputError(f"{side}: at most {MAX_FILES} reports are supported")

    present, file_ids, resolved = [], set(), set()
    missing = False
    for path in paths:
        try:
            canonical = path.resolve(strict=True)
            info = canonical.stat()
        except FileNotFoundError:
            missing = True
            continue
        except (OSError, RuntimeError) as error:
            raise InputError(f"{side} XML report could not be read") from error
        present.append(canonical)
        resolved.add(canonical)
        if info.st_ino:
            file_ids.add((info.st_dev, info.st_ino))

    try:
        report = read_report(present, allow_empty=True) or None
    except InputError as error:
        # The parser diagnostic may contain local paths or report content.
        raise InputError(f"{side} XML report is invalid or unreadable") from error
    return report, missing or report is None, file_ids, resolved


def _compare_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="junit-triage compare",
        description="Advise whether head failures were already present in a comparable baseline run.",
    )
    parser.add_argument("base_xml", type=Path, metavar="BASE_XML")
    parser.add_argument("head_xml", type=Path, metavar="HEAD_XML")
    for side in ("base", "head"):
        parser.add_argument(f"--{side}-shard", type=Path, action="append", default=[],
                            metavar="XML", help="additional report for this run; repeat for shards")
        parser.add_argument(f"--{side}-context", default="",
                            help="same label for comparable runner OS, architecture, runtime and test configuration")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    options = parser.parse_args(argv)
    try:
        baseline, missing_base, base_ids, base_paths = _advisory_report(
            [options.base_xml, *options.base_shard], "baseline"
        )
        head, missing_head, head_ids, head_paths = _advisory_report(
            [options.head_xml, *options.head_shard], "head"
        )
        issues = []
        if missing_base:
            issues.append("missing_baseline")
        if missing_head:
            issues.append("missing_head")
        if not options.base_context.strip() or not options.head_context.strip():
            issues.append("missing_context")
        elif options.base_context != options.head_context:
            issues.append("different_contexts")
        if base_ids & head_ids or base_paths & head_paths:
            issues.append("same_report")
        _write_stdout(render_advisory(classify(baseline, head, issues), issues, options.format))
    except (InputError, OSError) as error:
        message = str(error) if isinstance(error, InputError) else "could not read inputs or write the advisory"
        print(f"junit-triage compare: {message}", file=sys.stderr)
        return 2
    return 0


def _write_stdout(report: str) -> None:
    # Pipe Unicode consistently, including Windows redirected output.
    stream = getattr(sys.stdout, "buffer", None)
    if stream is None:
        sys.stdout.write(report)
    else:
        stream.write(report.encode("utf-8"))
        stream.flush()


def main(argv: list[str] | None = None, *, github_outputs: bool = False) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not github_outputs and argv[:1] == ["manifest"]:
        return _manifest_main(argv[1:])
    if not github_outputs and argv[:1] == ["compare"]:
        return _compare_main(argv[1:])
    parser = argparse.ArgumentParser(
        prog="junit-triage", description="Compare JUnit XML reports and detect newly failing tests.",
        epilog="To save expected test identities, run junit-triage manifest --help."
    )
    parser.add_argument("--base", type=Path, action="append", default=[], help="baseline XML; repeat for shards")
    parser.add_argument("--head", type=Path, action="append", default=[], help="current XML; repeat for shards")
    parser.add_argument("--base-glob", action="append", default=[], help="quoted baseline shard pattern; repeatable")
    parser.add_argument("--head-glob", action="append", default=[], help="quoted current shard pattern; repeatable")
    parser.add_argument("--format", choices=("text", "markdown", "json", "pr-comment", "html"), default="text")
    parser.add_argument("--output", type=Path, help="write the result atomically to this file")
    parser.add_argument("--expected-tests", type=Path, metavar="MANIFEST",
                        help="check expected JSON identities and gate on missing cases")
    parser.add_argument("--fail-on-missing", action="store_true", help="also fail if a baseline case is missing")
    parser.add_argument("--fail-on-not-run", action="store_true",
                        help="also fail if a previously failing case was only skipped")
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument("--fail-on-new", dest="gate", action="store_const", const="new", default="new",
                        help="gate on new failures (default)")
    policy.add_argument("--fail-on-any", dest="gate", action="store_const", const="any",
                        help="gate on any failure or error in the head reports")
    policy.add_argument("--exit-zero", dest="gate", action="store_const", const="zero",
                        help="disable test-result gates, but retain input/output errors")
    color = parser.add_mutually_exclusive_group()
    color.add_argument("--color", dest="color", action="store_true", default=None,
                       help="force color for text output")
    color.add_argument("--no-color", dest="color", action="store_false",
                       help="disable color")
    parser.add_argument("--summary-only", action="store_true", help="show counts without individual cases")
    parser.add_argument("--step-summary", action="store_true",
                        help="append trace-free Markdown to GITHUB_STEP_SUMMARY")
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    options = parser.parse_args(argv)
    try:
        base_paths = _report_paths(options.base, options.base_glob, "baseline")
        head_paths = _report_paths(options.head, options.head_glob, "current")
        baseline = read_report(base_paths)
        current = read_report(head_paths)
        expected = read_expected_tests(options.expected_tests) if options.expected_tests is not None else frozenset()
        changes = compare_reports(baseline, current, expected=expected, ordered=not options.summary_only)
        counts = Counter(row.category for row in changes)
        selected = gate_categories(options.gate, options.fail_on_missing, options.fail_on_not_run)
        if expected and options.gate != "zero":
            selected += ("expected_missing",)
        gate_reasons = tuple(category for category in selected if counts[category])
        blocked = bool(gate_reasons)
        inputs = base_paths + head_paths
        if options.expected_tests is not None:
            inputs.append(options.expected_tests)
        conflicts = [options.output] if options.output is not None else []
        summary_path = _github_path("GITHUB_STEP_SUMMARY", inputs, conflicts) if options.step_summary else None
        if summary_path is not None:
            conflicts.append(summary_path)
        outputs_path = _github_path("GITHUB_OUTPUT", inputs, conflicts) if github_outputs else None
        color_enabled = options.color
        if color_enabled is None:
            color_enabled = not options.output and "NO_COLOR" not in os.environ and sys.stdout.isatty()
        report = render(changes, options.format, blocked, summary_only=options.summary_only,
                        color=color_enabled, gate_disabled=options.gate == "zero",
                        gate_reasons=gate_reasons, category_counts=counts)
        if options.output:
            _write_file(options.output, report, inputs)
        if summary_path is not None:
            summary = render(changes, "markdown", blocked, summary_only=options.summary_only,
                             gate_disabled=options.gate == "zero", max_bytes=60_000,
                             gate_reasons=gate_reasons, category_counts=counts)
            _append_github(summary_path, summary, inputs, "GITHUB_STEP_SUMMARY")
        if outputs_path is not None:
            outputs = (
                f"new-failures={counts['new_failure']}\n"
                f"known-failures={counts['known_failure']}\n"
                f"gate-failed={str(blocked).lower()}\n"
                f"missing-tests={counts['missing']}\n"
                f"not-run-tests={counts['not_run']}\n"
                f"gate-reasons={','.join(gate_reasons)}\n"
            )
            if options.expected_tests is not None:
                outputs += f"expected-missing-tests={counts['expected_missing']}\n"
            _append_github(outputs_path, outputs, inputs, "GITHUB_OUTPUT")
        if not options.output:
            _write_stdout(report)
    except BrokenPipeError:
        # Detach the closed pipe so interpreter shutdown does not retry the flush.
        try:
            with open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        return 2
    except (InputError, OSError) as error:
        print(f"junit-triage: {visible(str(error))}", file=sys.stderr)
        return 2
    return int(blocked)
