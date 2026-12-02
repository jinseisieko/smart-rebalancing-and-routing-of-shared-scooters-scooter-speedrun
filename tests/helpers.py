"""Small deterministic scenarios and a test-only direct router."""

from __future__ import annotations

import math

from scooter_rebalancing.core import (
    NetworkState,
    PathResult,
    Place,
    Scenario,
    ScoreWeights,
    StationSpec,
    TruckSpec,
)


class DirectRouter:
    """Simple Euclidean test double; production scenarios use A* GraphRouter."""

    def __init__(self, places: dict[str, Place], speed_kmh: float = 30):
        self.places = places
        self.speed_kmh = speed_kmh

    def shortest_path(self, origin: str, destination: str, state: NetworkState) -> PathResult:
        first = self.places[origin]
        second = self.places[destination]
        distance = math.hypot(first.x_km - second.x_km, first.y_km - second.y_km)
        return PathResult(
            origin_place_id=origin,
            destination_place_id=destination,
            place_ids=[origin, destination],
            edge_ids=[],
            distance_km=distance,
            travel_minutes=distance / self.speed_kmh * 60,
            network_revision=state.revision,
        )

    def build_matrix(self, place_ids: list[str], state: NetworkState):
        return {
            (origin, destination): self.shortest_path(origin, destination, state)
            for origin in place_ids
            for destination in place_ids
        }


def simple_scenario() -> Scenario:
    places = {
        "depot": Place("depot", 0, 0),
        "a": Place("a", 1, 0),
        "b": Place("b", 3, 0),
    }
    return Scenario(
        id="test_scenario",
        period="morning",
        depot_place_id="depot",
        places=places,
        stations={
            "a": StationSpec("a", "a", "surplus", 5, 2, 2, 2),
            "b": StationSpec("b", "b", "deficit", 0, 0, 3, 0),
        },
        trucks={
            "t1": TruckSpec("t1", 4, 20, 100),
            "t2": TruckSpec("t2", 4, 20, 100),
        },
        service_minutes_per_scooter=1,
        weights=ScoreWeights(),
    )


def simple_router(scenario: Scenario) -> DirectRouter:
    return DirectRouter(scenario.places, speed_kmh=30)
