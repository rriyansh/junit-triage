"""Benchmark parsing and comparing two synthetic JUnit reports, entirely offline."""

import argparse
import json
import platform
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path

from junit_triage.compare import compare_reports
from junit_triage.parser import read_report


def write_report(path: Path, cases: int, head: bool) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as out:
        out.write("<testsuites><testsuite name='benchmark'>\n")
        for i in range(cases):
            opening = f"<testcase classname='integration' name='case[{i}]'"
            if i % 1000 == 0 or (head and i % 1000 == 1):
                out.write(
                    f"{opening}><failure type='AssertionError' message='Expected 200, got 503'>"
                    f'  File "test_service.py", line {71 if head else 70}, in test_response\n'
                    "AssertionError: expected 200, got 503"
                    "</failure></testcase>\n"
                )
            else:
                out.write(f"{opening}/>\n")
        out.write("</testsuite></testsuites>\n")


def exercise(base: Path, head: Path, expected: int) -> None:
    changes = compare_reports(read_report([base]), read_report([head]))
    if len(changes) != expected:
        raise RuntimeError(f"expected {expected} cases, got {len(changes)}")
    new_count = sum(change.category == "new_failure" for change in changes)
    if new_count != (expected + 998) // 1000:
        raise RuntimeError(f"unexpected number of new failures: {new_count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases", type=int, default=200_000, help="test cases per report"
    )
    parser.add_argument(
        "--repeats", type=int, default=3, help="untraced timing samples"
    )
    args = parser.parse_args()
    if args.cases < 1 or args.repeats < 1:
        parser.error("cases and repeats must be positive")
    with tempfile.TemporaryDirectory(prefix="junit-triage-bench-") as directory:
        base, head = Path(directory) / "base.xml", Path(directory) / "head.xml"
        write_report(base, args.cases, head=False)
        write_report(head, args.cases, head=True)
        samples = []
        for _ in range(args.repeats):
            start = time.perf_counter()
            exercise(base, head, args.cases)
            samples.append(time.perf_counter() - start)
        tracemalloc.start()
        try:
            exercise(base, head, args.cases)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        median = statistics.median(samples)
        print(
            json.dumps(
                {
                    "python": platform.python_version(),
                    "platform": f"{platform.system()} {platform.machine()}",
                    "cases_per_report": args.cases,
                    "baseline_bytes": base.stat().st_size,
                    "head_bytes": head.stat().st_size,
                    "seconds": [round(value, 3) for value in samples],
                    "median_seconds": round(median, 3),
                    "observations_per_second": round(2 * args.cases / median),
                    "traced_peak_mib": round(peak / (1024 * 1024), 2),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
