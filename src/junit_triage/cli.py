"""Command-line entry point and report output."""
import argparse
import os
import stat
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile

from .compare import Change, compare_reports, gate_failed
from .parser import InputError, read_report
from .render import render, visible


def _version() -> str:
    try:
        return version("junit-triage")
    except PackageNotFoundError:
        return "development checkout"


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


def _gate(changes: list[Change], policy: str, fail_on_missing: bool) -> bool:
    if policy == "zero":
        return False
    if policy == "any" and any(row.head and row.head.worst.failing for row in changes):
        return True
    return gate_failed(changes, fail_on_missing)


def _summary_path(inputs: list[Path], output: Path | None) -> Path:
    raw_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not raw_path or not raw_path.strip():
        raise InputError("--step-summary requires GITHUB_STEP_SUMMARY")
    path = Path(raw_path)
    if output is not None:
        try:
            same_output = path.resolve() == output.resolve() or (
                path.exists() and output.exists() and path.samefile(output)
            )
        except RuntimeError as error:
            raise InputError("invalid output or step-summary path") from error
        if same_output:
            raise InputError("--output and GITHUB_STEP_SUMMARY must be different files")
    if path.is_symlink():
        raise InputError("GITHUB_STEP_SUMMARY must not be a symbolic link")
    if path.exists() and any(path.samefile(source) for source in inputs):
        raise InputError("refusing to append a summary to an input report")
    return path


def _append_summary(path: Path, summary: str, inputs: list[Path]) -> None:
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InputError("GITHUB_STEP_SUMMARY must be a regular file")
        if any(os.path.samestat(info, source.stat()) for source in inputs):
            raise InputError("refusing to append a summary to an input report")
        payload = ("\n" + summary).encode("utf-8")
        if info.st_size + len(payload) > 1_048_576:
            raise InputError("appending would exceed the 1 MiB GitHub step-summary limit")
        with os.fdopen(fd, "ab", closefd=False) as stream:
            stream.write(payload)
    finally:
        os.close(fd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="junit-triage", description="Compare JUnit XML reports and detect newly failing tests."
    )
    parser.add_argument("--base", type=Path, action="append", required=True, help="baseline XML; repeat for shards")
    parser.add_argument("--head", type=Path, action="append", required=True, help="current XML; repeat for shards")
    parser.add_argument("--format", choices=("text", "markdown", "json", "pr-comment"), default="text")
    parser.add_argument("--output", type=Path, help="write the result atomically to this file")
    parser.add_argument("--fail-on-missing", action="store_true", help="also fail if a baseline case is missing")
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
        baseline = read_report(options.base)
        current = read_report(options.head)
        changes = compare_reports(baseline, current)
        blocked = _gate(changes, options.gate, options.fail_on_missing)
        inputs = options.base + options.head
        summary_path = _summary_path(inputs, options.output) if options.step_summary else None
        color_enabled = options.color
        if color_enabled is None:
            color_enabled = not options.output and "NO_COLOR" not in os.environ and sys.stdout.isatty()
        report = render(changes, options.format, blocked, summary_only=options.summary_only,
                        color=color_enabled, gate_disabled=options.gate == "zero")
        if options.output:
            _write_file(options.output, report, inputs)
        if summary_path is not None:
            summary = render(changes, "markdown", blocked, summary_only=options.summary_only,
                             gate_disabled=options.gate == "zero", max_bytes=60_000)
            _append_summary(summary_path, summary, inputs)
        if not options.output:
            # Pipe the Unicode report consistently, including Windows redirected output.
            stream = getattr(sys.stdout, "buffer", None)
            if stream is None:
                sys.stdout.write(report)
            else:
                stream.write(report.encode("utf-8"))
                stream.flush()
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
