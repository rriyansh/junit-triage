"""Bounded, streaming JUnit XML parsing; no network or filesystem lookups."""
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn
from xml.parsers import expat

from .model import CaseKey, Observations, Report, Status

MAX_FILE_BYTES = 32 * 1024**2
MAX_GROUP_BYTES = 128 * 1024**2
MAX_FILES = 64
MAX_OBSERVATIONS = 250_000
MAX_DEPTH = 64
MAX_LABEL_LENGTH = 2_048
MAX_KEY_LENGTH = 4_096
ROOTS = {"testsuite", "testsuites"}
OUTCOMES = {"skipped": Status.SKIP, "failure": Status.FAILURE, "error": Status.ERROR}


class InputError(ValueError):
    """An input could not be trusted as a complete JUnit comparison."""


@dataclass
class _Frame:
    tag: str
    suite_name: str = ""


@dataclass
class _Reader:
    report: Report
    stack: list[_Frame] = field(default_factory=list)
    cases: int = 0
    case_key: CaseKey | None = None
    status: Status = Status.PASS

    def forbidden(self, *_args: object) -> NoReturn:
        raise InputError("DTD and entity declarations are not supported")

    def start(self, raw_tag: str, attributes: dict[str, str]) -> None:
        tag = raw_tag.rsplit("}", 1)[-1]
        parent = self.stack[-1].tag if self.stack else None
        if not self.stack and tag not in ROOTS:
            raise InputError("expected a <testsuite> or <testsuites> root")
        if len(self.stack) >= MAX_DEPTH:
            raise InputError(f"XML nesting exceeds {MAX_DEPTH} levels")
        if tag == "testcase":
            if parent != "testsuite" or self.case_key is not None:
                raise InputError("<testcase> must be directly inside a <testsuite>")
            name = attributes.get("name", "")
            classname = attributes.get("classname", "")
            if not name.strip():
                raise InputError("<testcase> is missing a nonempty name")
            if max(len(name), len(classname)) > MAX_LABEL_LENGTH:
                raise InputError(f"test name or classname exceeds {MAX_LABEL_LENGTH} characters")
            suites = tuple(frame.suite_name for frame in self.stack if frame.suite_name)
            scope = (classname,) if classname.strip() else suites
            if len(name) + sum(map(len, scope)) > MAX_KEY_LENGTH:
                raise InputError(f"test identity exceeds {MAX_KEY_LENGTH} characters")
            self.case_key = CaseKey("class" if classname.strip() else "suite", scope, name)
            self.status = Status.PASS
        elif tag in OUTCOMES and parent == "testcase" and self.case_key is not None:
            self.status = max(self.status, OUTCOMES[tag])
        suite_name = attributes.get("name", "") if tag == "testsuite" else ""
        if len(suite_name) > MAX_LABEL_LENGTH:
            raise InputError(f"suite name exceeds {MAX_LABEL_LENGTH} characters")
        self.stack.append(_Frame(tag, suite_name if suite_name.strip() else ""))

    def end(self, _name: str) -> None:
        frame = self.stack.pop()
        if frame.tag == "testcase":
            if self.case_key is None:
                raise InputError("testcase closed without an identity")
            self.cases += 1
            if self.cases > MAX_OBSERVATIONS:
                raise InputError(f"report side exceeds {MAX_OBSERVATIONS} test observations")
            observations = self.report.get(self.case_key)
            if observations is None:
                observations = self.report[self.case_key] = Observations()
            observations.add(self.status)
            self.case_key = None


def read_report(paths: Iterable[Path]) -> Report:
    """Merge shards; repeated logical cases are kept as separate observations."""
    report: Report = {}
    seen: set[Path] = set()
    total_bytes = total_cases = 0
    for index, path in enumerate(paths):
        if index >= MAX_FILES:
            raise InputError(f"at most {MAX_FILES} reports per side are supported")
        try:
            resolved = path.resolve(strict=True)
            if resolved in seen:
                raise InputError("the same report was supplied more than once on this side")
            seen.add(resolved)
            if not resolved.is_file():
                raise InputError("report must be a regular file")
            reader = _Reader(report)
            reader.cases = total_cases
            parser = expat.ParserCreate(namespace_separator="}")
            parser.StartElementHandler = reader.start
            parser.EndElementHandler = reader.end
            parser.StartDoctypeDeclHandler = reader.forbidden
            parser.EntityDeclHandler = reader.forbidden
            parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
            file_bytes = 0
            with resolved.open("rb") as stream:
                for chunk in iter(lambda: stream.read(65_536), b""):
                    file_bytes += len(chunk)
                    total_bytes += len(chunk)
                    if file_bytes > MAX_FILE_BYTES or total_bytes > MAX_GROUP_BYTES:
                        raise InputError("report data exceeds 32 MiB per file or 128 MiB per side")
                    parser.Parse(chunk, False)
                parser.Parse(b"", True)
            if reader.cases == total_cases:
                raise InputError("report contains no test cases")
            total_cases = reader.cases
        except (InputError, OSError, RuntimeError, expat.ExpatError) as error:
            raise InputError(f"{path}: {error}") from error
    if not report:
        raise InputError("report group contains no test cases")
    return report
