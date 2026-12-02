"""Small deterministic scenarios shared by unit tests."""

from __future__ import annotations

from scooter_rebalancing.core import (
    Place,
    Scenario,
    ScoreWeights,
    StationSpec,
    TruckSpec,
)
from scooter_rebalancing.routing import EuclideanRouter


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


def simple_router(scenario: Scenario) -> EuclideanRouter:
    return EuclideanRouter(scenario.places, speed_kmh=30)
