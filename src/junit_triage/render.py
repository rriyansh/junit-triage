"""Safe text, Markdown, GitHub comment, standalone HTML, and JSON rendering."""
import html
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import Protocol, cast

from .compare import CATEGORIES, Change
from .offline import render_offline

TITLES = {
    "new_failure": "New failures",
    "known_failure": "Known failures",
    "resolved_failure": "Resolved failures",
    "expected_missing": "Expected cases missing",
    "missing": "Missing cases",
    "added": "New non-failing cases",
    "not_run": "Previous failures now skipped",
}
COMMENT_BYTES = 60_000
TRACE_BYTES = 8_192
TRUNCATION = "\n_Report truncated; use JSON for the complete comparison._\n"


class _Detail(Protocol):
    @property
    def message(self) -> str: ...

    @property
    def trace(self) -> str: ...


def visible(value: str) -> str:
    """Prevent control and bidi characters in labels from affecting terminals."""
    return "".join(
        f"\\u{{{ord(char):x}}}" if unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp", "Cs"} else char
        for char in value
    )


def _escape_markdown(value: str) -> str:
    clean = html.escape(visible(value), quote=False).replace("@", "&#64;")
    return re.sub(r"([\\`*_{}\[\]()!~|])", r"\\\1", clean)


def _escape_trace(value: str) -> str:
    clean = "\n".join(visible(line) for line in value.replace("\r\n", "\n").split("\n"))
    clean = html.escape(clean, quote=False).replace("@", "&#64;")
    # A literal blank line ends a CommonMark raw HTML block, even inside <pre>.
    # The newline entity renders inside the preformatted block without ending it.
    clean = clean.replace("\n", "&#10;")
    data = clean.encode("utf-8")
    if len(data) <= TRACE_BYTES:
        return clean
    prefix = data[:TRACE_BYTES].decode("utf-8", errors="ignore")
    if prefix.rfind("&") > prefix.rfind(";"):
        prefix = prefix[:prefix.rfind("&")]
    return f"{prefix}&#10;[trace truncated]"


def _detail_blocks(change: Change) -> list[str]:
    if change.head is None or not change.head.worst.failing:
        return []
    # The compatible v1 model has no diagnostic details. The v2 model supplies
    # the same read-only message/trace interface for each fingerprint.
    details = cast(Mapping[str, _Detail], getattr(change.head, "details", {}))
    blocks: list[str] = []
    for _, detail in sorted(details.items()):
        lines = list(dict.fromkeys(line for line in (detail.message, detail.trace) if line))
        if lines:
            blocks.append(
                "<details>\n<summary>Failure trace</summary>\n\n"
                f"<pre><code>{_escape_trace(chr(10).join(lines))}</code></pre>\n\n</details>"
            )
    return blocks


def render(
    changes: list[Change],
    output_format: str,
    blocked: bool,
    *,
    summary_only: bool = False,
    color: bool = False,
    gate_disabled: bool = False,
    max_bytes: int | None = None,
    gate_reasons: tuple[str, ...] | None = None,
    category_counts: Counter[str] | None = None,
) -> str:
    counts = Counter(row.category for row in changes) if category_counts is None else category_counts
    summary = {name: counts[name] for name in CATEGORIES}
    if counts["expected_missing"]:
        summary["expected_missing"] = counts["expected_missing"]
    mixed = [row for row in changes if row.head and row.head.mixed]
    summary["mixed_head"] = len(mixed)
    if output_format == "json":
        return json.dumps(
            {
                "schema_version": 1,
                "gate_failed": blocked,
                **({} if gate_reasons is None else {"gate_reasons": list(gate_reasons)}),
                "counts": summary,
                **({} if summary_only else {"cases": [row.to_dict() for row in changes]}),
            },
            ensure_ascii=True,
            indent=2,
        ) + "\n"

    gate = "disabled" if gate_disabled else ("failed" if blocked else "passed")
    blocking_results = "; ".join(f"{TITLES[name]} ({counts[name]})" for name in gate_reasons or ())
    if output_format == "html":
        return render_offline(
            changes, summary, {key: title for key, title in TITLES.items() if key in summary},
            gate=gate, blocking_results=blocking_results,
            summary_only=summary_only, visible=visible,
        )

    comment = output_format == "pr-comment"
    md = output_format == "markdown" or comment
    if comment:
        max_bytes = min(max_bytes, COMMENT_BYTES) if max_bytes is not None else COMMENT_BYTES
    if color and not md and not gate_disabled:
        ansi = "31" if blocked else "32"
        gate = f"\x1b[{ansi}m{gate}\x1b[0m"
    text = (["## JUnit Triage", ""] if md else ["JUnit Triage"]) + [
        f"CI gate: {gate}",
        f"New failures: {summary['new_failure']} | Known: {summary['known_failure']} | "
        f"Resolved: {summary['resolved_failure']} | Missing: {summary['missing']} | "
        f"Added: {summary['added']} | Previously failing now skipped: {summary['not_run']}",
    ]
    if "expected_missing" in summary:
        text.append(f"Expected cases missing: {summary['expected_missing']}")
    if blocking_results:
        if md:
            text.append("")
        text.append(f"Blocking results: {blocking_results}")
    if summary_only:
        text.append(f"Mixed current outcomes: {len(mixed)}")
        return "\n".join(text) + "\n"

    entries: dict[str, list[Change]] = defaultdict(list)
    for row in changes:
        if row.category in TITLES:
            entries[row.category].append(row)
    escape = _escape_markdown if md else visible
    size = sum(len(line.encode("utf-8")) + 1 for line in text)
    reserve = len(TRUNCATION.encode("utf-8"))

    def append(line: str) -> bool:
        nonlocal size
        cost = len(line.encode("utf-8")) + 1
        if max_bytes is not None and size + cost + reserve > max_bytes:
            return False
        text.append(line)
        size += cost
        return True

    def truncated() -> str:
        return "\n".join(text) + TRUNCATION

    for category, title in TITLES.items():
        group = entries.get(category, [])
        if group and not append(f"\n{'### ' if md else ''}{title} ({len(group)})"):
            return truncated()
        for row in group:
            previous = row.base.worst.label if row.base else "absent"
            current = row.head.worst.label if row.head else "absent"
            if not append(f"- {escape(row.key.label)} ({previous} → {current})"):
                return truncated()
            if comment:
                for block in _detail_blocks(row):
                    if not append(f"\n{block}\n"):
                        return truncated()
    if mixed:
        if not append(f"\n{'### ' if md else ''}Mixed current outcomes ({len(mixed)})"):
            return truncated()
        if not append("These cases passed and failed across observed rows; this is not proof of flakiness."):
            return truncated()
        for row in mixed:
            if not append(f"- {escape(row.key.label)}"):
                return truncated()
    return "\n".join(text) + "\n"
