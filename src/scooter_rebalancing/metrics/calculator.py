"""Metric calculation without mutation of execution state."""

from __future__ import annotations

from ..core import Scenario
from ..execution import ExecutionResult
from .models import Metrics


def calculate_metrics(
    scenario: Scenario,
    result: ExecutionResult,
    runtime_ms: float = 0.0,
) -> Metrics:
    """Calculate final service quality, distance, total time, and makespan."""

    state = result.state
    unmet = sum(
        max(0, scenario.stations[station_id].target - station.available)
        for station_id, station in state.stations.items()
    )
    uncollected = sum(
        max(0, scenario.stations[station_id].collection_required - station.collected)
        for station_id, station in state.stations.items()
    )
    target = sum(station.target for station in scenario.stations.values())
    required = sum(station.collection_required for station in scenario.stations.values())
    total_distance = sum(route.distance_km for route in state.completed_routes)
    total_minutes = sum(route.minutes for route in state.completed_routes)
    makespan = max((route.minutes for route in state.completed_routes), default=0.0)
    score = (
        unmet * scenario.weights.unmet_target
        + uncollected * scenario.weights.uncollected
        + total_distance * scenario.weights.distance_km
    )
    return Metrics(
        unmet_target=unmet,
        uncollected=uncollected,
        target_coverage=1.0 - unmet / target if target else 1.0,
        collection_coverage=1.0 - uncollected / required if required else 1.0,
        total_distance_km=total_distance,
        total_vehicle_minutes=total_minutes,
        makespan_minutes=makespan,
        score=score,
        runtime_ms=runtime_ms,
    )
