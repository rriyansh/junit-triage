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


def _source_location(line: str) -> str:
    stripped = line.lstrip()
    return line[: len(line) - len(stripped)] + _RUNTIME_FRAME.sub(
        r"\g<lead>\g<frame>:<line>", stripped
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
    return "\n".join(
        _source_location(line).rstrip() for line in text.strip().splitlines()
    )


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
