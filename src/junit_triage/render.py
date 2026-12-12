"""Safe text, Markdown, and versioned JSON rendering."""
import html
import json
import re
import unicodedata
from collections import Counter

from .compare import CATEGORIES, Change

TITLES = {
    "new_failure": "New failures",
    "known_failure": "Known failures",
    "resolved_failure": "Resolved failures",
    "missing": "Missing cases",
    "added": "New non-failing cases",
    "not_run": "Previous failures now skipped",
}


def visible(value: str) -> str:
    """Prevent control and bidi characters in labels from affecting terminals."""
    return "".join(
        f"\\u{{{ord(char):x}}}" if unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"} else char
        for char in value
    )


def _escape_markdown(value: str) -> str:
    clean = html.escape(visible(value), quote=False).replace("@", "&#64;")
    return re.sub(r"([\\`*_{}\[\]()!~|])", r"\\\1", clean)


def render(changes: list[Change], output_format: str, blocked: bool) -> str:
    counts = Counter(row.category for row in changes)
    summary = {name: counts[name] for name in CATEGORIES}
    summary["mixed_head"] = sum(bool(row.head and row.head.mixed) for row in changes)
    if output_format == "json":
        return json.dumps(
            {
                "schema_version": 1,
                "gate_failed": blocked,
                "counts": summary,
                "cases": [row.to_dict() for row in changes],
            },
            ensure_ascii=True,
            indent=2,
        ) + "\n"

    md = output_format == "markdown"
    text = (["## JUnit Triage", ""] if md else ["JUnit Triage"]) + [
        f"CI gate: {'failed' if blocked else 'passed'}",
        f"New failures: {summary['new_failure']} | Known: {summary['known_failure']} | "
        f"Resolved: {summary['resolved_failure']} | Missing: {summary['missing']} | "
        f"Added: {summary['added']} | Previously failing now skipped: {summary['not_run']}",
    ]
    escape = _escape_markdown if md else visible
    for category, title in TITLES.items():
        entries = [row for row in changes if row.category == category]
        if entries:
            text.extend(("", f"{'### ' if md else ''}{title} ({len(entries)})"))
            for row in entries:
                previous = row.base.worst.label if row.base else "absent"
                current = row.head.worst.label if row.head else "absent"
                text.append(f"- {escape(row.key.label)} ({previous} → {current})")
    mixed = [row for row in changes if row.head and row.head.mixed]
    if mixed:
        text.extend(("", f"{'### ' if md else ''}Mixed current outcomes ({len(mixed)})"))
        text.append("These cases passed and failed across observed rows; this is not proof of flakiness.")
        text.extend(f"- {escape(row.key.label)}" for row in mixed)
    return "\n".join(text) + "\n"
