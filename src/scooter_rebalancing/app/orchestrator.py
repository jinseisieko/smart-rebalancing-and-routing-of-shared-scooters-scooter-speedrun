"""Application wiring without routing or optimization algorithms."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..adapters.benchmark import export_solution
from ..adapters.input import BenchmarkLoader, GraphLoader
from ..adapters.input.common import read_json
from ..core import (
    LoadedScenario,
    NetworkState,
    Plan,
    Planner,
    Router,
    SolverConfig,
)
from ..execution import ExecutionResult, execute_plan
from ..metrics import Metrics, calculate_metrics
from ..planner import HeuristicPlanner
from ..routing import EuclideanRouter, GraphRouter


@dataclass
class SolveResponse:
    """All artifacts produced by one complete solve operation."""

    loaded: LoadedScenario
    router: Router
    plan: Plan
    execution: ExecutionResult
    metrics: Metrics

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.loaded.scenario.id,
            "feasible": self.execution.feasible,
            "violations": self.execution.violations,
            "solution": export_solution(self.plan),
            "metrics": self.metrics.to_dict(),
            "routes": [
                {
                    "truck_id": route.truck_id,
                    "distance_km": route.distance_km,
                    "minutes": route.minutes,
                    "paths": [asdict(path) for path in route.paths],
                }
                for route in self.execution.state.completed_routes
            ],
        }


def load_scenario(input_path: Path) -> tuple[LoadedScenario, Router]:
    """Select an input adapter and its matching router from the source format."""

    raw = read_json(input_path)
    if raw.get("distance_model") == "euclidean_km":
        loaded = BenchmarkLoader().load(input_path)
        router: Router = EuclideanRouter(loaded.scenario.places, raw["speed_kmh"])
    else:
        loaded = GraphLoader().load(input_path)
        if loaded.road_network is None:
            raise ValueError("Graph scenario did not produce a road network")
        router = GraphRouter(loaded.scenario.places, loaded.road_network)
    return loaded, router


def solve_file(
    input_path: Path,
    config: SolverConfig | None = None,
    planner: Planner | None = None,
) -> SolveResponse:
    """Load, plan, replay, and measure one benchmark or graph scenario."""

    config = config or SolverConfig()
    planner = planner or HeuristicPlanner()
    loaded, router = load_scenario(input_path)
    scenario = loaded.scenario
    state = NetworkState(period=scenario.period)
    started = time.perf_counter()
    plan = planner.plan(scenario, router, state, config)
    runtime_ms = (time.perf_counter() - started) * 1000
    execution = execute_plan(scenario, plan, router, state)
    metrics = calculate_metrics(scenario, execution, runtime_ms)
    return SolveResponse(loaded, router, plan, execution, metrics)
