"""Translate composite action inputs into argv without executing shell syntax."""
from collections.abc import Mapping
import os
from pathlib import Path
import sys


class InputError(ValueError):
    """A required input is missing or invalid."""


def report_paths(raw: str, name: str, *, required: bool = True) -> list[str]:
    # Only LF is a separator; splitlines() also splits valid filename characters.
    paths = [line.strip() for line in raw.split("\n") if line.strip()]
    if required and not paths:
        raise InputError(f"'{name}' requires at least one report path")
    return paths


def boolean_input(raw: str, name: str) -> bool:
    value = raw.strip().lower()
    if value not in ("true", "false"):
        raise InputError(f"'{name}' must be true or false")
    return value == "true"


def action_arguments(environ: Mapping[str, str]) -> list[str]:
    report_args: list[str] = []
    for side in ("base", "head"):
        key = f"JUNIT_TRIAGE_{side.upper()}"
        globs = report_paths(environ.get(f"{key}_GLOB", ""), f"{side}-glob", required=False)
        paths = report_paths(environ.get(key, ""), side, required=not globs)
        report_args.extend(f"--{side}={path}" for path in paths)
        report_args.extend(f"--{side}-glob={pattern}" for pattern in globs)
    fail_on_new = boolean_input(environ.get("JUNIT_TRIAGE_FAIL_ON_NEW", "true"), "fail-on-new")
    selected_gate = environ.get("JUNIT_TRIAGE_GATE", "").strip().lower()
    gate_flags = {"new": "--fail-on-new", "any": "--fail-on-any", "off": "--exit-zero"}
    if selected_gate and selected_gate not in gate_flags:
        raise InputError("'gate' must be new, any, or off")
    fail_on_missing = boolean_input(
        environ.get("JUNIT_TRIAGE_FAIL_ON_MISSING", "false"), "fail-on-missing"
    )
    fail_on_not_run = boolean_input(
        environ.get("JUNIT_TRIAGE_FAIL_ON_NOT_RUN", "false"), "fail-on-not-run"
    )
    post_summary = boolean_input(environ.get("JUNIT_TRIAGE_POST_SUMMARY", "true"), "post-summary")
    summary_only = boolean_input(environ.get("JUNIT_TRIAGE_SUMMARY_ONLY", "false"), "summary-only")
    output_format = environ.get("JUNIT_TRIAGE_FORMAT", "text").strip().lower()
    if output_format not in ("text", "markdown", "json", "html"):
        raise InputError("'format' must be text, markdown, json, or html")
    output = environ.get("JUNIT_TRIAGE_OUTPUT", "")
    expected = environ.get("JUNIT_TRIAGE_EXPECTED_TESTS", "")
    # Using --key=value also handles a path starting with '-'.
    args = report_args
    args.append(gate_flags[selected_gate] if selected_gate else (
        "--fail-on-new" if fail_on_new else "--exit-zero"
    ))
    if expected:
        if not expected.strip():
            raise InputError("'expected-tests' requires a nonblank file path")
        args.append(f"--expected-tests={expected}")
    if fail_on_missing:
        args.append("--fail-on-missing")
    if fail_on_not_run:
        args.append("--fail-on-not-run")
    if output_format != "text":
        args.append(f"--format={output_format}")
    if output:
        if not output.strip():
            raise InputError("'output' requires a nonblank file path")
        args.append(f"--output={output}")
    if post_summary:
        args.append("--step-summary")
    if summary_only:
        args.append("--summary-only")
    return args


def main() -> int:
    try:
        args = action_arguments(os.environ)
    except InputError as error:
        print(f"junit-triage action: {error}", file=sys.stderr)
        return 2
    # Embed the CLI's source, not a package from the consumer's working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from junit_triage.cli import main as cli_main

    return cli_main(args, github_outputs=True)


if __name__ == "__main__":
    raise SystemExit(main())
