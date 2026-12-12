"""Typed report records and conservative outcome aggregation."""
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


@dataclass(frozen=True, order=True)
class CaseKey:
    source: str
    scope: tuple[str, ...]
    name: str

    @property
    def label(self) -> str:
        return " / ".join((*self.scope, self.name))


@dataclass
class Observations:
    outcomes: dict[Status, int] = field(default_factory=dict)

    def add(self, status: Status) -> None:
        self.outcomes[status] = self.outcomes.get(status, 0) + 1

    @property
    def worst(self) -> Status:
        return max(self.outcomes)

    @property
    def mixed(self) -> bool:
        return Status.PASS in self.outcomes and self.worst.failing

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.worst.label,
            "attempts": {s.label: self.outcomes[s] for s in sorted(self.outcomes)},
            "mixed": self.mixed,
        }


Report: TypeAlias = dict[CaseKey, Observations]
