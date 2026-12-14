"""Fingerprint meaningful diagnostics while ignoring common volatile text."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata

from .model import FailureDetail, Status

_ISO_TIMESTAMP = re.compile(
    r"(?<!\w)\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
    r"(?:[.,]\d{1,9})?(?:Z|[+-]\d{2}:?\d{2})?(?!\w)"
)
_EPOCH_TIME_LABEL = re.compile(
    r"\b(timestamp|time_ns|time_ms)\s*[:=]\s*(?:\d{10,19})(?![\w.])",
    re.IGNORECASE,
)
_POINTER_CONTEXT = re.compile(
    r"\b(?P<label>object at|at|address|pointer|ptr|memory)\s*(?:[:=]\s*)?"
    r"0x[0-9a-fA-F]{4,}(?![\w.])",
    re.IGNORECASE,
)
_PYTHON_FRAME = re.compile(r'(?m)^(\s*File "[^"\n]+", line )\d+(?=,|\s*$)')
_RUNTIME_FRAME = re.compile(
    r"^(?P<lead>(?:at\s+|>\s+|in\s+)?)"
    r"(?P<frame>(?:(?:[^\s():]+)\s*\()?(?:[A-Za-z]:)?[^\s():]+"
    r"\.(?:py|pyx|js|jsx|mjs|cjs|ts|tsx|java|go|rs|cs|rb|kt|swift))"
    r":\d+(?::\d+)?(?=[:)\s]|$)"
)

_NODE_ABSOLUTE_FRAME = re.compile(
    r"(?P<path>(?:file:///|/|[A-Za-z]:[/\\]|\\\\)[^\n]+\.(?:[cm]?js|jsx|[cm]?ts|tsx))"
    r":[0-9]+:[0-9]+"
)


# Go's runtime emits these fixed traceback lines. Keep application numbers,
# stack paths, function names, and goroutine states; only drop execution IDs
# and machine addresses from recognized traceback records.
_GO_HEX = r"0x[0-9a-fA-F]+"
_GO_HEADER = re.compile(
    r"goroutine [0-9]+"
    rf"(?: gp={_GO_HEX} m=(?:nil|[0-9]+ mp={_GO_HEX}))?"
    r" (?P<state>\[[^\]\r\n]+\](?: \{[^\r\n]*\})?):"
)
_GO_CREATOR = re.compile(r"(?P<creator>created by .+) in goroutine [0-9]+")
_GO_SOURCE = re.compile(
    r"(?P<path>(?:[A-Za-z]:)?[^:\r\n]+\.go):[0-9]+"
    rf"(?: \+{_GO_HEX})?(?: fp={_GO_HEX} sp={_GO_HEX} pc={_GO_HEX})?"
)


def _go_traceback_line(line: str) -> str:
    stripped = line.lstrip()
    indent = line[:len(line) - len(stripped)]
    if (header := _GO_HEADER.fullmatch(stripped)) is not None:
        return f"{indent}goroutine <id> {header['state']}:"
    if (creator := _GO_CREATOR.fullmatch(stripped)) is not None:
        return f"{indent}{creator['creator']} in goroutine <id>"
    if indent and (source := _GO_SOURCE.fullmatch(stripped)) is not None:
        return f"{indent}{source['path']}:<line>"
    return _source_location(line)


def _absolute_node_location(line: str) -> str:
    """Normalize V8 async, local file URL, and spaced absolute frames."""
    if not line.startswith("at "):
        return line
    location = line[3:]
    prefix = "at "
    suffix = ""
    frame = _NODE_ABSOLUTE_FRAME.fullmatch(location)
    if frame is None:
        function, marker, wrapped = location.partition(" (")
        if not marker or not wrapped.endswith(")"):
            return line
        frame = _NODE_ABSOLUTE_FRAME.fullmatch(wrapped[:-1])
        prefix, suffix = f"at {function} (", ")"
    if frame is not None and (
        location.startswith("async ") or frame["path"].startswith("file:///") or " " in frame["path"]
    ):
        return f"{prefix}{frame['path']}:<line>{suffix}"
    return line


def _source_location(line: str) -> str:
    stripped = line.lstrip()
    return line[: len(line) - len(stripped)] + _RUNTIME_FRAME.sub(
        r"\g<lead>\g<frame>:<line>", _absolute_node_location(stripped)
    )


def _visible(text: str) -> str:
    """Strip controls that could alter the meaning of rendered diagnostics."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        ch
        if ch in "\n\t" or unicodedata.category(ch) not in {"Cc", "Cf", "Zl", "Zp"}
        else f"\\u{{{ord(ch):x}}}"
        for ch in text
    )


def normalize(text: str) -> str:
    """Normalize timestamp tokens, contextual pointers, and stack-frame locations."""
    text = _visible(text)
    text = _ISO_TIMESTAMP.sub("<timestamp>", text)
    text = _EPOCH_TIME_LABEL.sub(r"\1=<timestamp>", text)
    text = _POINTER_CONTEXT.sub(r"\g<label> <address>", text)
    text = _PYTHON_FRAME.sub(r"\g<1><line>", text)
    # Keep line structure to distinguish messages from separate stack frames.
    lines = text.strip().splitlines()
    go_traceback = "goroutine " in text and any(_GO_HEADER.fullmatch(line.strip()) for line in lines)
    normalize_location = _go_traceback_line if go_traceback else _source_location
    return "\n".join(normalize_location(line).rstrip() for line in lines)


def failure_detail(
    status: Status,
    error_type: str,
    message: str,
    trace: str,
    *,
    truncated: bool = False,
) -> FailureDetail:
    """Return a stable ID plus bounded, control-escaped raw display text."""
    parts = (
        status.label,
        error_type.strip(),
        normalize(message),
        normalize(trace),
        truncated,
    )
    payload = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode(
        "ascii"
    )
    return FailureDetail(
        status=status,
        fingerprint=hashlib.sha256(payload).hexdigest(),
        message=_visible(message),
        trace=_visible(trace) + ("\n[diagnostic truncated]" if truncated else ""),
    )
