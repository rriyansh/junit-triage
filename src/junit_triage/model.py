"""Typed report records and conservative outcome aggregation."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import TypeAlias


class Status(IntEnum):
    PASS = 0
    SKIP = 1
    FAILURE = 2
    ERROR = 3

    @property
    def failing(self) -> bool:
        return self >= Status.FAILURE

    @property
    def label(self) -> str:
        return self.name.lower()


@dataclass(frozen=True, order=True, slots=True)
class CaseKey:
    source: str
    scope: tuple[str, ...]
    name: str

    @property
    def label(self) -> str:
        return " / ".join((*self.scope, self.name))


@dataclass(frozen=True, slots=True)
class FailureDetail:
    """A comparable failure signature with diagnostic text for opt-in rendering."""

    status: Status
    fingerprint: str
    message: str
    trace: str


@dataclass(slots=True)
class Observations:
    outcomes: dict[Status, int] = field(default_factory=dict)

    _details: dict[str, FailureDetail] | None = field(default=None, init=False)
    incomplete_details: bool = False

    def add(
        self,
        status: Status,
        details: Iterable[FailureDetail] = (),
        *,
        comparable: bool = False,
    ) -> None:
        self.outcomes[status] = self.outcomes.get(status, 0) + 1
        for detail in details:
            self.details.setdefault(detail.fingerprint, detail)
        if status.failing and not comparable:
            self.incomplete_details = True

    @property
    def details(self) -> dict[str, FailureDetail]:
        if self._details is None:
            self._details = {}
        return self._details

    @property
    def comparable(self) -> bool:
        return bool(self._details) and not self.incomplete_details

    @property
    def worst(self) -> Status:
        # A skip did not execute the test; it cannot override a recorded pass.
        # Real failures still take precedence over any other observation.
        worst = max(self.outcomes)
        return Status.PASS if worst == Status.SKIP and Status.PASS in self.outcomes else worst

    @property
    def mixed(self) -> bool:
        return Status.PASS in self.outcomes and self.worst.failing

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.worst.label,
            "attempts": {s.label: self.outcomes[s] for s in sorted(self.outcomes)},
            "mixed": self.mixed,
            "failure_signatures": sorted(self._details) if self._details else [],
            "signatures_comparable": self.comparable,
        }


Report: TypeAlias = dict[CaseKey, Observations]
