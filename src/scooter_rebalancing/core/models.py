"""Immutable input, plan, network, and routing contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ScoreWeights:
    unmet_target: float = 100.0
    uncollected: float = 50.0
    distance_km: float = 1.0


@dataclass(frozen=True)
class Place:
    id: str
    x_km: float
    y_km: float
    node_id: str | None = None


@dataclass(frozen=True)
class StationSpec:
    id: str
    place_id: str
    kind: str
    available: int
    low_battery: int
    target: int
    collection_required: int


@dataclass(frozen=True)
class TruckSpec:
    id: str
    capacity: int
    max_distance_km: float
    shift_minutes: float


@dataclass(frozen=True)
class Scenario:
    id: str
    period: str
    depot_place_id: str
    places: dict[str, Place]
    stations: dict[str, StationSpec]
    trucks: dict[str, TruckSpec]
    service_minutes_per_scooter: float
    weights: ScoreWeights


@dataclass(frozen=True)
class Stop:
    place_id: str
    pickup: int = 0
    drop: int = 0
    collect: int = 0

    def validate(self) -> None:
        for name in ("pickup", "drop", "collect"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True)
class TruckRoute:
    truck_id: str
    stops: list[Stop]


@dataclass(frozen=True)
class Plan:
    routes: list[TruckRoute]


@dataclass(frozen=True)
class RoadNode:
    id: str
    x_km: float
    y_km: float


@dataclass(frozen=True)
class RoadEdge:
    id: str
    from_node: str
    to_node: str
    distance_km: float
    base_travel_minutes: float
    bidirectional: bool = True
    period_multipliers: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RoadNetwork:
    nodes: dict[str, RoadNode]
    edges: dict[str, RoadEdge]


@dataclass(frozen=True)
class NetworkState:
    period: str = ""
    blocked_edges: frozenset[str] = frozenset()
    traffic_multipliers: dict[str, float] = field(default_factory=dict)
    revision: int = 0


@dataclass(frozen=True)
class PathResult:
    origin_place_id: str
    destination_place_id: str
    place_ids: list[str]
    edge_ids: list[str]
    distance_km: float
    travel_minutes: float
    network_revision: int


@dataclass(frozen=True)
class SolverConfig:
    random_seed: int = 42
    time_budget_ms: int = 250
    max_iterations: int = 100


@dataclass
class LoadedScenario:
    scenario: Scenario
    road_network: RoadNetwork | None
    raw_source: dict[str, Any] | None
