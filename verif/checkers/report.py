"""Structured results shared by all checkers."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional


@dataclass
class Violation:
    cycle: int                 # clock cycle where the violation is observed
    check: str                 # short machine-readable name, e.g. "tSU;DAT"
    clause: str                # spec clause the check comes from
    message: str               # human-readable explanation
    measured: Optional[float] = None
    limit: Optional[float] = None

    def __str__(self) -> str:
        m = ""
        if self.measured is not None:
            m = f" (measured {self.measured:g}"
            m += f", limit {self.limit:g})" if self.limit is not None else ")"
        return f"@{self.cycle}: {self.check}: {self.message}{m} [{self.clause}]"


@dataclass
class Result:
    protocol: str
    transactions: List[Any] = field(default_factory=list)
    violations: List[Violation] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    def checks_failed(self) -> set:
        return {v.check for v in self.violations}

    def add(self, cycle, check, clause, message, measured=None, limit=None):
        self.violations.append(
            Violation(int(cycle), check, clause, message, measured, limit))

    def summary(self) -> str:
        lines = [f"{self.protocol}: {len(self.transactions)} transaction(s), "
                 f"{len(self.violations)} violation(s)"]
        lines += [f"  {v}" for v in self.violations]
        lines += [f"  note: {n}" for n in self.notes]
        return "\n".join(lines)
