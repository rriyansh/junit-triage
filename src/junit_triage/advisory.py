"""Conservative, trace-free baseline advisory for comparable runs."""

import json
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from .model import CaseKey, Observations, Report, Status
from .render import COMMENT_BYTES, _escape_markdown

Category = Literal["new", "existing", "unknown"]
CATEGORIES: tuple[Category, ...] = ("new", "existing", "unknown")
REASONS = {
    "missing_baseline": "Baseline test observations are missing or incomplete.",
    "missing_head": "Head test observations are missing or incomplete.",
    "missing_context": "A run context label was not provided.",
    "different_contexts": "The run context labels differ.",
    "same_report": "Both inputs refer to the same report file.",
    "missing_baseline_test": "The baseline report does not contain this test.",
    "missing_head_test": "The head report does not contain this test.",
    "ambiguous_identity": "Test identity is not uniquely observed on both sides.",
    "baseline_skipped": "The baseline skipped this test.",
    "head_skipped": "The head skipped this test.",
    "passed_in_baseline": "The same test passed in the baseline.",
    "incomparable_failure": "A single comparable failure signature is not available on each side.",
    "changed_failure": "The failure signature differs from the baseline.",
    "same_failure": "The same test has the same failure signature in the baseline.",
}


@dataclass(frozen=True, slots=True)
class AdvisoryRow:
    key: CaseKey
    category: Category
    reason: str


def classify(
    baseline: Report | None, head: Report | None, issues: list[str]
) -> list[AdvisoryRow]:
    base, current = baseline or {}, head or {}
    rows: list[AdvisoryRow] = []
    for key in sorted(base.keys() | current.keys()):
        previous, latest = base.get(key), current.get(key)
        ambiguous = (
            not key.scope
            or (previous is not None and sum(previous.outcomes.values()) != 1)
            or (latest is not None and sum(latest.outcomes.values()) != 1)
        )
        # Unique, observed passing head cases do not need advisory rows.
        if latest is not None and latest.worst == Status.PASS and not ambiguous:
            continue
        category: Category = "unknown"
        if issues:
            reason = issues[0]
        elif latest is None:
            reason = "missing_head_test"
        elif latest.worst == Status.SKIP:
            reason = "head_skipped"
        elif ambiguous:
            reason = "ambiguous_identity"
        elif previous is None:
            reason = "missing_baseline_test"
        elif previous.worst == Status.SKIP:
            reason = "baseline_skipped"
        elif previous.worst == Status.PASS:
            category, reason = "new", "passed_in_baseline"
        elif not (_comparable(previous) and _comparable(latest)):
            reason = "incomparable_failure"
        elif previous.details.keys() != latest.details.keys():
            reason = "changed_failure"
        else:
            category, reason = "existing", "same_failure"
        rows.append(AdvisoryRow(key, category, reason))
    return rows


def _comparable(observation: Observations) -> bool:
    return observation.comparable and len(observation.details) == 1


def render_advisory(rows: list[AdvisoryRow], issues: list[str], output_format: str) -> str:
    counts = Counter(row.category for row in rows)
    if output_format == "json":
        return json.dumps({
            "advisory_only": True,
            "issues": issues,
            "counts": {category: counts[category] for category in CATEGORIES},
            **{
                category: [
                    {"identity": {"source": row.key.source, "scope": row.key.scope,
                                  "name": row.key.name}, "reason": row.reason}
                    for row in rows if row.category == category
                ]
                for category in CATEGORIES
            },
        }, ensure_ascii=True, indent=2) + "\n"

    header = ["## Was Main Already Red?", "",
              "Advisory only. This report does not decide whether to merge.", ""]
    for issue in issues:
        header.append(f"- {REASONS[issue]}")
    header.extend(["", f"New: {counts['new']} · Existing: {counts['existing']} · Unknown: {counts['unknown']}", ""])
    size = len("\n".join(header).encode("utf-8"))
    lines = header
    omitted = 0
    # Reserve room for the omitted-row notice and each category header.
    budget = COMMENT_BYTES - 256
    for category in CATEGORIES:
        lines.extend([f"### {category.capitalize()}", ""])
        for row in rows:
            if row.category != category:
                continue
            label = ".".join((*row.key.scope, row.key.name))
            line = f"- {_escape_markdown(label)}: {REASONS[row.reason]}"
            encoded_size = len(line.encode("utf-8")) + 1
            if size + encoded_size > budget:
                omitted += 1
                continue
            lines.append(line)
            size += encoded_size
        lines.append("")
    if omitted:
        lines.append(f"_{omitted} rows omitted from Markdown; use JSON for the full advisory._")
    return "\n".join(lines) + "\n"
