"""Serializable benchmark run reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class CaseRunResult:
    """The planner result and external verdict for one case."""

    case_id: str
    difficulty: str
    period: str
    status: str
    solution: dict[str, Any]
    metrics: dict[str, Any] | None = None
    runtime_ms: float = 0.0
    error: str | None = None
    route_sheet: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SuiteResult:
    """Case rows, grouped comparisons, runtime statistics, and failures."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    groups: dict[str, Any] = field(default_factory=dict)
    failures: list[dict[str, str]] = field(default_factory=list)
    runtime_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
