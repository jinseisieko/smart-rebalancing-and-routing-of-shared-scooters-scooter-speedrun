"""Mutable runtime state and immutable execution reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core import PathResult, Stop


@dataclass
class StationRuntime:
    """Current stock at one station."""

    available: int
    low_battery: int
    collected: int = 0


@dataclass
class TruckRuntime:
    """Current position, load, and accumulated resource usage."""

    id: str
    place_id: str
    load_ready: int = 0
    load_low: int = 0
    distance_used_km: float = 0.0
    minutes_used: float = 0.0
    status: str = "idle"

    @property
    def load(self) -> int:
        return self.load_ready + self.load_low


@dataclass(frozen=True)
class ExecutionEvent:
    """One structured entry in the execution or incident log."""

    kind: str
    message: str
    truck_id: str | None = None
    place_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CompletedRoute:
    """Resource usage and detailed paths for one fully replayed route."""

    truck_id: str
    distance_km: float
    minutes: float
    stops: list[Stop]
    paths: list[PathResult]


@dataclass
class ExecutionState:
    """The only mutable stock, load, and position state in the system."""

    stations: dict[str, StationRuntime]
    trucks: dict[str, TruckRuntime]
    completed_routes: list[CompletedRoute] = field(default_factory=list)
    events: list[ExecutionEvent] = field(default_factory=list)
    depot_ready: int = 0
    depot_low: int = 0


@dataclass
class ExecutionResult:
    """A feasible result or the first violation with the partial replay state."""

    feasible: bool
    violations: list[str]
    state: ExecutionState

    @property
    def route_metrics(self) -> list[dict[str, float | str]]:
        return [
            {
                "truck_id": route.truck_id,
                "distance_km": route.distance_km,
                "minutes": route.minutes,
            }
            for route in self.state.completed_routes
        ]
