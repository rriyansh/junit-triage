"""Bounded, streaming JUnit XML parsing; no network or filesystem lookups."""

from collections.abc import Iterable
from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import NoReturn
from xml.parsers import expat

from .model import CaseKey, FailureDetail, Observations, Report, Status
from .signature import failure_detail

MAX_FILE_BYTES = 32 * 1024**2
MAX_GROUP_BYTES = 128 * 1024**2
MAX_FILES = 64
MAX_OBSERVATIONS = 250_000
MAX_DEPTH = 64
MAX_LABEL_LENGTH = 2_048
MAX_KEY_LENGTH = 4_096
MAX_DIAGNOSTIC_LENGTH = 8_192
MAX_DETAILS_PER_CASE = 16
MAX_DETAILS_CHARS_PER_SIDE = 16 * 1024**2
ROOTS = {"testsuite", "testsuites"}
SUITE_COUNT_ATTRIBUTES = ("tests", "failures", "errors", "skipped", "disabled")
OUTCOMES = {"skipped": Status.SKIP, "failure": Status.FAILURE, "error": Status.ERROR}
# Surefire/Failsafe puts these only after a primary failure when all retries fail.
SUREFIRE_RERUNS = {"rerunFailure": Status.FAILURE, "rerunError": Status.ERROR}
DIAGNOSTIC_TAGS = {"failure", "error", *SUREFIRE_RERUNS}


def _is_zero_count(value: str) -> bool:
    digits = value.strip().removeprefix("+")
    return bool(digits) and not digits.strip("0")


class InputError(ValueError):
    """An input could not be trusted as a complete JUnit comparison."""


@dataclass(slots=True)
class _Frame:
    tag: str
    suite_name: str = ""


@dataclass(slots=True)
class _Diagnostic:
    status: Status
    error_type: str
    message: str
    parts: list[str] = field(default_factory=list)
    length: int = 0
    truncated: bool = False
    rerun: bool = False

    def append(self, text: str) -> None:
        available = MAX_DIAGNOSTIC_LENGTH - self.length
        if available and text:
            kept = text[:available]
            self.parts.append(kept)
            self.length += len(kept)
        if len(text) > available:
            self.truncated = True


@dataclass(slots=True)
class _Reader:
    report: Report
    stack: list[_Frame] = field(default_factory=list)
    cases: int = 0
    declares_results: bool = False
    case_key: CaseKey | None = None
    status: Status = Status.PASS
    current_diagnostic: _Diagnostic | None = None
    case_details: dict[str, FailureDetail] = field(default_factory=dict)
    incomplete_case: bool = False
    case_has_rerun: bool = False
    retained_chars: int = 0

    def characters(self, text: str) -> None:
        diagnostic = self.current_diagnostic
        if diagnostic is None:
            return
        if diagnostic.rerun:
            # Exclude embedded stdout/stderr; they are not failure diagnostics.
            # Older reporters may put the trace directly inside the rerun.
            tag = self.stack[-1].tag
            if tag not in SUREFIRE_RERUNS and not (
                tag == "stackTrace" and self.stack[-2].tag in SUREFIRE_RERUNS
            ):
                return
        diagnostic.append(text)

    def forbidden(self, *_args: object) -> NoReturn:
        raise InputError("DTD and entity declarations are not supported")

    def start(self, raw_tag: str, attributes: dict[str, str]) -> None:
        tag = raw_tag.rsplit("}", 1)[-1]
        parent = self.stack[-1].tag if self.stack else None
        if not self.stack and tag not in ROOTS:
            raise InputError("expected a <testsuite> or <testsuites> root")
        if len(self.stack) >= MAX_DEPTH:
            raise InputError(f"XML nesting exceeds {MAX_DEPTH} levels")
        if tag in ROOTS and parent is not None and parent not in ROOTS:
            raise InputError(f"<{tag}> cannot be inside <{parent}>")
        if tag in ROOTS and not self.declares_results:
            # Counts are not used for comparison. They are evidence that a shard
            # with no rows may have omitted results, not a genuine no-test shard.
            self.declares_results = any(
                not _is_zero_count(attributes[name])
                for name in SUITE_COUNT_ATTRIBUTES
                if name in attributes
            )
        if tag == "testcase":
            # Node's built-in JUnit reporter emits top-level tests directly
            # under the root <testsuites>, alongside optional named suites.
            flat_root_case = parent == "testsuites" and len(self.stack) == 1
            if (parent != "testsuite" and not flat_root_case) or self.case_key is not None:
                raise InputError("<testcase> must be inside a <testsuite> or the root <testsuites>")
            name = attributes.get("name", "")
            classname = attributes.get("classname", "")
            if not name.strip():
                raise InputError("<testcase> is missing a nonempty name")
            if max(len(name), len(classname)) > MAX_LABEL_LENGTH:
                raise InputError(
                    f"test name or classname exceeds {MAX_LABEL_LENGTH} characters"
                )
            has_class = bool(classname.strip())
            scope = (
                (classname,)
                if has_class
                else tuple(frame.suite_name for frame in self.stack if frame.suite_name)
            )
            if len(name) + sum(map(len, scope)) > MAX_KEY_LENGTH:
                raise InputError(f"test identity exceeds {MAX_KEY_LENGTH} characters")
            self.case_key = CaseKey("class" if has_class else "suite", scope, name)
            # GoogleTest writes disabled tests with status="notrun" and no
            # <skipped/> child. A real failure/error child still takes precedence.
            self.status = Status.SKIP if attributes.get("status") == "notrun" else Status.PASS
            self.case_details.clear()
            self.incomplete_case = False
            self.case_has_rerun = False
        elif (tag in OUTCOMES or tag in SUREFIRE_RERUNS) and (
            parent == "testcase" and self.case_key is not None
        ):
            rerun = tag in SUREFIRE_RERUNS
            if rerun:
                self.case_has_rerun = True
                outcome = SUREFIRE_RERUNS[tag]
            else:
                outcome = OUTCOMES[tag]
                self.status = max(self.status, outcome)
            if outcome.failing:
                error_type = attributes.get("type", "")
                message = attributes.get("message", "")
                self.current_diagnostic = _Diagnostic(
                    outcome,
                    error_type[:MAX_DIAGNOSTIC_LENGTH],
                    message[:MAX_DIAGNOSTIC_LENGTH],
                    truncated=max(len(error_type), len(message))
                    > MAX_DIAGNOSTIC_LENGTH,
                    rerun=rerun,
                )
        suite_name = attributes.get("name", "") if tag == "testsuite" else ""
        if len(suite_name) > MAX_LABEL_LENGTH:
            raise InputError(f"suite name exceeds {MAX_LABEL_LENGTH} characters")
        self.stack.append(_Frame(tag, suite_name if suite_name.strip() else ""))

    def end(self, _name: str) -> None:
        frame = self.stack.pop()
        if (
            frame.tag in DIAGNOSTIC_TAGS
            and self.stack
            and self.stack[-1].tag == "testcase"
        ):
            diagnostic, self.current_diagnostic = self.current_diagnostic, None
            if diagnostic is not None:
                trace = "".join(diagnostic.parts)
                if diagnostic.rerun:
                    trace = trace.strip()
                useful = any(
                    part.strip()
                    for part in (diagnostic.error_type, diagnostic.message, trace)
                )
                if diagnostic.truncated or not useful:
                    self.incomplete_case = True
                if useful:
                    detail = failure_detail(
                        diagnostic.status,
                        diagnostic.error_type,
                        diagnostic.message,
                        trace,
                        truncated=diagnostic.truncated,
                    )
                    self.case_details.setdefault(detail.fingerprint, detail)
                    if len(self.case_details) > MAX_DETAILS_PER_CASE:
                        raise InputError(
                            f"test has more than {MAX_DETAILS_PER_CASE} unique diagnostics"
                        )
        if frame.tag == "testcase":
            if self.case_key is None:
                raise InputError("testcase closed without an identity")
            if self.case_has_rerun and not self.status.failing:
                raise InputError("a Surefire rerun diagnostic requires a primary failure or error")
            self.cases += 1
            if self.cases > MAX_OBSERVATIONS:
                raise InputError(
                    f"report side exceeds {MAX_OBSERVATIONS} test observations"
                )
            observations = self.report.get(self.case_key)
            if observations is None:
                observations = self.report[self.case_key] = Observations()
            if self.case_details:
                existing = observations.details
                added = self.case_details.keys() - existing.keys()
                if len(existing) + len(added) > MAX_DETAILS_PER_CASE:
                    raise InputError(
                        f"test has more than {MAX_DETAILS_PER_CASE} unique diagnostics"
                    )
                self.retained_chars += sum(
                    64
                    + len(self.case_details[key].message)
                    + len(self.case_details[key].trace)
                    for key in added
                )
                if self.retained_chars > MAX_DETAILS_CHARS_PER_SIDE:
                    raise InputError(
                        f"retained diagnostics exceed {MAX_DETAILS_CHARS_PER_SIDE} characters per side"
                    )
                observations.add(
                    self.status,
                    self.case_details.values(),
                    comparable=not self.incomplete_case and bool(self.case_details),
                )
            else:
                observations.add(self.status)
            self.case_key = None


def read_report(paths: Iterable[Path], *, allow_empty: bool = False) -> Report:
    """Merge shards; repeated logical cases are kept as separate observations."""
    report: Report = {}
    seen: set[Path] = set()
    seen_files: set[tuple[int, int]] = set()
    total_bytes = total_cases = total_retained = 0
    for index, path in enumerate(paths):
        if index >= MAX_FILES:
            raise InputError(f"at most {MAX_FILES} reports per side are supported")
        try:
            resolved = path.resolve(strict=True)
            if resolved in seen:
                raise InputError(
                    "the same report was supplied more than once on this side"
                )
            seen.add(resolved)
            if not resolved.is_file():
                raise InputError("report must be a regular file")
            reader = _Reader(report)
            reader.cases = total_cases
            reader.retained_chars = total_retained
            parser = expat.ParserCreate(namespace_separator="}")
            parser.buffer_text = True
            parser.CharacterDataHandler = reader.characters
            parser.StartElementHandler = reader.start
            parser.EndElementHandler = reader.end
            parser.StartDoctypeDeclHandler = reader.forbidden
            parser.EntityDeclHandler = reader.forbidden
            parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
            file_bytes = 0
            with resolved.open("rb") as stream:
                # Check the opened file, not only its path: hard links resolve
                # to different names but still refer to the same report.
                info = os.fstat(stream.fileno())
                if info.st_ino:
                    file_id = (info.st_dev, info.st_ino)
                    if file_id in seen_files:
                        raise InputError(
                            "the same report was supplied more than once on this side"
                        )
                    seen_files.add(file_id)
                for chunk in iter(lambda: stream.read(65_536), b""):
                    file_bytes += len(chunk)
                    total_bytes += len(chunk)
                    if file_bytes > MAX_FILE_BYTES or total_bytes > MAX_GROUP_BYTES:
                        raise InputError(
                            "report data exceeds 32 MiB per file or 128 MiB per side"
                        )
                    parser.Parse(chunk, False)
                parser.Parse(b"", True)
            if reader.cases == total_cases and reader.declares_results:
                raise InputError("suite counts claim results but report contains no test cases")
            total_cases = reader.cases
            total_retained = reader.retained_chars
        except (InputError, OSError, RuntimeError, expat.ExpatError) as error:
            raise InputError(f"{path}: {error}") from error
    if not report and not allow_empty:
        raise InputError("report group contains no test cases")
    return report
