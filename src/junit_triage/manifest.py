"""Read and write report-native identities for completeness checks."""

import json
from collections.abc import Iterable
from pathlib import Path

from .model import CaseKey
from .parser import InputError, MAX_DEPTH, MAX_KEY_LENGTH, MAX_LABEL_LENGTH, MAX_OBSERVATIONS

MAX_MANIFEST_BYTES = 4 * 1024**2


class _DuplicateManifestField(ValueError):
    """A JSON object repeats a field name."""


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    values: dict[str, object] = {}
    for name, value in pairs:
        if name in values:
            raise _DuplicateManifestField("Duplicate field in manifest identity")
        values[name] = value
    return values


def read_expected_tests(path: Path) -> frozenset[CaseKey]:
    """Read a bounded UTF-8 JSON array, rejecting ambiguous or empty inputs."""
    if not path.is_file():
        raise InputError(f"{path}: expected-test manifest must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise InputError(f"{path}: expected-test manifest exceeds 4 MiB")
    try:
        records = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except UnicodeDecodeError as error:
        raise InputError(f"{path}: expected-test manifest is not UTF-8 at byte {error.start + 1}") from error
    except json.JSONDecodeError as error:
        raise InputError(
            f"{path}: invalid expected-test manifest JSON at line {error.lineno}, column {error.colno}"
        ) from error
    except _DuplicateManifestField as error:
        raise InputError(f"{path}: invalid expected-test manifest JSON: duplicate object field") from error
    except RecursionError as error:
        raise InputError(f"{path}: invalid expected-test manifest JSON: nesting is too deep") from error
    except ValueError as error:
        raise InputError(f"{path}: invalid expected-test manifest JSON") from error
    return _validate_identities(records, path)


def _validate_identities(records: object, path: Path) -> frozenset[CaseKey]:
    if not isinstance(records, list) or not 0 < len(records) <= MAX_OBSERVATIONS:
        raise InputError(f"{path}: expected a nonempty array of at most {MAX_OBSERVATIONS} identities")
    expected: set[CaseKey] = set()
    for index, record in enumerate(records, 1):
        prefix = f"{path}: invalid expected-test identity at entry {index}"
        if not isinstance(record, dict) or record.keys() != {"source", "scope", "name"}:
            raise InputError(prefix)
        source, scope, name = record["source"], record["scope"], record["name"]
        if (source not in ("class", "suite")
                or not isinstance(source, str)
                or not isinstance(name, str) or not name.strip() or len(name) > MAX_LABEL_LENGTH
                or not isinstance(scope, list) or len(scope) > MAX_DEPTH
                or any(not isinstance(part, str) or not part.strip() or len(part) > MAX_LABEL_LENGTH for part in scope)
                or (source == "class" and len(scope) != 1)
                or len(name) + sum(map(len, scope)) > MAX_KEY_LENGTH):
            raise InputError(prefix)
        key = CaseKey(source, tuple(scope), name)
        if key in expected:
            raise InputError(f"{path}: duplicate expected-test identity at entry {index}")
        expected.add(key)
    return frozenset(expected)


def format_expected_tests(keys: Iterable[CaseKey], path: Path) -> str:
    """Serialize stable, bounded manifest JSON without test diagnostics."""
    records = [
        {"source": key.source, "scope": list(key.scope), "name": key.name}
        for key in sorted(set(keys))
    ]
    _validate_identities(records, path)
    size = 3
    lines: list[str] = []
    for record in records:
        line = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
        size += 4 + len(line)
        if size > MAX_MANIFEST_BYTES:
            raise InputError(f"{path}: expected-test manifest exceeds 4 MiB")
        lines.append(line)
    return "[\n  " + ",\n  ".join(lines) + "\n]\n"
