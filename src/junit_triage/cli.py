"""Command-line entry point and report output."""
import argparse
import os
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile

from .compare import compare_reports, gate_failed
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="junit-triage", description="Compare JUnit XML reports and detect newly failing tests."
    )
    parser.add_argument("--base", type=Path, action="append", required=True, help="baseline XML; repeat for shards")
    parser.add_argument("--head", type=Path, action="append", required=True, help="current XML; repeat for shards")
    parser.add_argument("--format", choices=("text", "markdown", "json"), default="text")
    parser.add_argument("--output", type=Path, help="write the result atomically to this file")
    parser.add_argument("--fail-on-missing", action="store_true", help="also fail if a baseline case is missing")
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    options = parser.parse_args(argv)
    try:
        baseline = read_report(options.base)
        current = read_report(options.head)
        changes = compare_reports(baseline, current)
        blocked = gate_failed(changes, options.fail_on_missing)
        report = render(changes, options.format, blocked)
        if options.output:
            _write_file(options.output, report, options.base + options.head)
        else:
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
