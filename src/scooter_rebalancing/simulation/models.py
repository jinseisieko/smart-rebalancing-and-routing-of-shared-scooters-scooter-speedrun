"""Ready-to-render dynamic simulation contracts and road events."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RoadBlocked:
    edge_id: str


@dataclass(frozen=True)
class TrafficChanged:
    edge_id: str
    multiplier: float


@dataclass
class SimulationView:
    """A complete UI snapshot; the browser performs no domain calculations."""

    status: str
    network_revision: int
    stations: list[dict[str, Any]] = field(default_factory=list)
    trucks: list[dict[str, Any]] = field(default_factory=list)
    paths: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    routes: list[dict[str, Any]] = field(default_factory=list)
    blocked_edges: list[str] = field(default_factory=list)
    traffic_multipliers: dict[str, float] = field(default_factory=dict)
    mode: str = "single"
    phase: str = "idle"
    period: str = ""
    period_label: str = ""
    period_index: int = 0
    periods: list[dict[str, Any]] = field(default_factory=list)
    clock_minutes: int = 0
    clock: str = ""
    day_metrics: dict[str, Any] = field(default_factory=dict)
    depot_ready: int = 0
    depot_low: int = 0
