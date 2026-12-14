"""Deterministic, policy-independent test comparisons."""

from dataclasses import dataclass

from .model import CaseKey, Observations, Report, Status


@dataclass(frozen=True, slots=True)
class Change:
    category: str
    key: CaseKey
    base: Observations | None
    head: Observations | None

    def to_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "identity": {
                "source": self.key.source,
                "scope": list(self.key.scope),
                "name": self.key.name,
            },
            "base": self.base.to_dict() if self.base else None,
            "head": self.head.to_dict() if self.head else None,
        }


CATEGORIES = (
    "new_failure",
    "known_failure",
    "resolved_failure",
    "missing",
    "added",
    "not_run",
    "unchanged",
)


def compare_reports(
    base: Report, head: Report, *, expected: frozenset[CaseKey] = frozenset(),
    ordered: bool = True,
) -> list[Change]:
    changes: list[Change] = []
    keys = base.keys() | head.keys() | expected
    for key in sorted(keys) if ordered else keys:
        previous, current = base.get(key), head.get(key)
        if current is None:
            category = "expected_missing" if key in expected else "missing"
        elif current.worst.failing:
            # Missing or truncated details cannot prove that an existing failure changed.
            changed_signature = (
                previous is not None
                and previous.comparable
                and current.comparable
                and bool(current.details.keys() - previous.details.keys())
            )
            category = (
                "known_failure"
                if previous is not None
                and previous.worst.failing
                and not changed_signature
                else "new_failure"
            )
        elif previous and previous.worst.failing:
            category = "resolved_failure" if current.worst == Status.PASS else "not_run"
        elif previous is None:
            category = "added"
        else:
            category = "unchanged"
        changes.append(Change(category, key, previous, current))
    return changes


def gate_categories(
    policy: str, fail_on_missing: bool, fail_on_not_run: bool,
) -> tuple[str, ...]:
    """Return the ordered categories selected by this CLI/Action gate."""
    if policy == "zero":
        return ()
    selected = ["new_failure"]
    if policy == "any":
        selected.append("known_failure")
    if fail_on_missing:
        selected.append("missing")
    if fail_on_not_run:
        selected.append("not_run")
    return tuple(selected)


def gate_failed(
    changes: list[Change], fail_on_missing: bool, *, fail_on_not_run: bool = False,
) -> bool:
    selected = gate_categories("new", fail_on_missing, fail_on_not_run)
    return any(row.category in selected for row in changes)
