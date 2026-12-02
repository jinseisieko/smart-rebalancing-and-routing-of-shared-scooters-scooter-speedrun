"""Isolated comparison boundary for the unchanged third-party benchmark v2.

The product never imports this module. This adapter translates the external case,
runs our independent planner, exports stop-only plans, and delegates all reported
comparison metrics to the unchanged third-party evaluator in automatic-router mode.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import time
from pathlib import Path
from types import ModuleType
from typing import Any

from scooter_rebalancing.core import (
    NetworkState,
    NoPathError,
    PathResult,
    Place,
    Plan,
    RoadEdge,
    RoadNetwork,
    RoadNode,
    Scenario,
    ScoreWeights,
    SolverConfig,
    StationSpec,
    TruckSpec,
)
from scooter_rebalancing.planner import TabuPlanner
from scooter_rebalancing.routing import GraphRouter

COMPARISON_MODE = "evaluator_automatic_router"
DEPOT_ID = "depot"


class BenchmarkRouter:
    """Translate external no-return and distributed-start semantics for planning.

    The external evaluator does not require a final depot return. Travel to the
    synthetic depot therefore has zero cost. Travel from the depot uses the best
    available external truck start; the external evaluator remains the authority
    for each truck's actual start, deadline, closures, and final metrics.
    """

    def __init__(
        self,
        graph_router: GraphRouter,
        start_node_ids: list[str],
    ) -> None:
        self.graph_router = graph_router
        self.start_places = {
            f"__start_{index}": Place(
                id=f"__start_{index}",
                x_km=graph_router.network.nodes[node_id].x_km,
                y_km=graph_router.network.nodes[node_id].y_km,
                node_id=node_id,
            )
            for index, node_id in enumerate(start_node_ids)
        }
        self.graph_router.places = {**graph_router.places, **self.start_places}

    @staticmethod
    def _empty_path(origin: str, destination: str, revision: int) -> PathResult:
        return PathResult(
            origin_place_id=origin,
            destination_place_id=destination,
            place_ids=[],
            edge_ids=[],
            distance_km=0.0,
            travel_minutes=0.0,
            network_revision=revision,
        )

    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        if destination_place_id == DEPOT_ID:
            return self._empty_path(origin_place_id, destination_place_id, state.revision)
        if origin_place_id != DEPOT_ID:
            return self.graph_router.shortest_path(origin_place_id, destination_place_id, state)

        candidates = [
            self.graph_router.shortest_path(start_id, destination_place_id, state)
            for start_id in self.start_places
        ]
        best = min(candidates, key=lambda path: (path.travel_minutes, path.distance_km))
        return PathResult(
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            place_ids=best.place_ids,
            edge_ids=best.edge_ids,
            distance_km=best.distance_km,
            travel_minutes=best.travel_minutes,
            network_revision=best.network_revision,
        )

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        matrix: dict[tuple[str, str], PathResult] = {}
        for origin in place_ids:
            for destination in place_ids:
                try:
                    matrix[(origin, destination)] = self.shortest_path(origin, destination, state)
                except NoPathError:
                    continue
        return matrix


class BenchmarkV2Adapter:
    """Own every translation between our domain and the external resource."""

    def __init__(self, benchmark_root: Path) -> None:
        self.benchmark_root = benchmark_root.resolve()
        self.benchmark_path = self.benchmark_root / "benchmark.py"
        if not self.benchmark_path.is_file():
            raise FileNotFoundError(
                f"Unchanged benchmark v2 resource not found: {self.benchmark_path}"
            )
        self._benchmark: ModuleType | None = None

    @property
    def benchmark(self) -> ModuleType:
        """Load the third-party module only when an explicit comparison is run."""

        if self._benchmark is None:
            spec = importlib.util.spec_from_file_location(
                "_scooter_speedrun_third_party_benchmark_v2",
                self.benchmark_path,
            )
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot load {self.benchmark_path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self._benchmark = module
        return self._benchmark

    def translate(self, case: dict[str, Any]) -> tuple[Scenario, BenchmarkRouter, NetworkState]:
        """Translate data without changing either implementation's source code."""

        nodes = {
            raw["id"]: RoadNode(
                id=raw["id"],
                x_km=float(raw.get("x_km", 0.0)),
                y_km=float(raw.get("y_km", 0.0)),
            )
            for raw in case["nodes"]
        }
        period = case["period"]
        edges = {
            raw["id"]: RoadEdge(
                id=raw["id"],
                from_node=raw["from"],
                to_node=raw["to"],
                distance_km=float(raw["distance_km"]),
                base_travel_minutes=float(raw["travel_minutes"][period]),
                bidirectional=False,
            )
            for raw in case["edges"]
        }
        network = RoadNetwork(nodes=nodes, edges=edges)
        places = {
            raw["id"]: Place(
                id=raw["id"],
                x_km=nodes[raw["node_id"]].x_km,
                y_km=nodes[raw["node_id"]].y_km,
                node_id=raw["node_id"],
            )
            for raw in case["stations"]
        }
        if DEPOT_ID in places:
            raise ValueError("External station id conflicts with the synthetic depot")
        start_node_ids = list(dict.fromkeys(raw["start_node_id"] for raw in case["trucks"]))
        first_start = nodes[start_node_ids[0]]
        places[DEPOT_ID] = Place(
            id=DEPOT_ID,
            x_km=first_start.x_km,
            y_km=first_start.y_km,
            node_id=start_node_ids[0],
        )
        stations = {
            raw["id"]: StationSpec(
                id=raw["id"],
                place_id=raw["id"],
                kind=raw.get("kind", "unknown"),
                available=raw["available"],
                low_battery=0,
                target=raw["target"],
                collection_required=0,
            )
            for raw in case["stations"]
        }
        trucks = {
            raw["id"]: TruckSpec(
                id=raw["id"],
                capacity=raw["capacity"],
                max_distance_km=math.inf,
                shift_minutes=float(case["deadline_minutes"]),
            )
            for raw in case["trucks"]
        }
        scenario = Scenario(
            id=case["id"],
            period=period,
            depot_place_id=DEPOT_ID,
            places=places,
            stations=stations,
            trucks=trucks,
            service_minutes_per_scooter=0.0,
            weights=ScoreWeights(),
        )
        network_state = NetworkState(period=period)
        graph_router = GraphRouter(places, network)
        router = BenchmarkRouter(graph_router, start_node_ids)
        return scenario, router, network_state

    @staticmethod
    def export_stop_plan(plan: Plan) -> dict[str, Any]:
        """Export only station decisions; automatic routing belongs to the evaluator."""

        routes = []
        for route in plan.routes:
            stops = []
            for stop in route.stops:
                if stop.place_id == DEPOT_ID:
                    continue
                if stop.collect:
                    raise ValueError("Benchmark v2 has no low-battery collection action")
                translated: dict[str, Any] = {"station_id": stop.place_id}
                if stop.pickup:
                    translated["pickup"] = stop.pickup
                if stop.drop:
                    translated["drop"] = stop.drop
                stops.append(translated)
            if stops:
                routes.append({"truck_id": route.truck_id, "stops": stops})
        return {"routes": routes}

    @staticmethod
    def _metrics(result: dict[str, Any]) -> dict[str, Any]:
        return {
            key: result[key]
            for key in (
                "complete",
                "unmet_target",
                "target_coverage",
                "distance_km",
                "makespan_minutes",
                "vehicle_minutes",
                "reroute_count",
            )
        }

    def compare_case(
        self,
        case_path: Path,
        config: SolverConfig | None = None,
    ) -> dict[str, Any]:
        """Run both algorithms and evaluate both with the same external authority."""

        config = config or SolverConfig()
        case = json.loads(case_path.read_text(encoding="utf-8-sig"))
        scenario, router, network_state = self.translate(case)
        output: dict[str, Any] = {
            "case_id": case["id"],
            "difficulty": case["difficulty"],
            "period": case["period"],
            "mode": COMPARISON_MODE,
            "routing": "The unchanged external evaluator chooses and replays all paths.",
            "results": {},
        }

        started = time.perf_counter()
        try:
            plan = TabuPlanner().plan(scenario, router, network_state, config)
            solution = self.export_stop_plan(plan)
            planning_runtime_ms = (time.perf_counter() - started) * 1000
            evaluation_started = time.perf_counter()
            evaluated = self.benchmark.evaluate(case, solution)
            evaluation_runtime_ms = (time.perf_counter() - evaluation_started) * 1000
            output["results"]["ours_tabu"] = {
                "status": "ok",
                "planning_runtime_ms": planning_runtime_ms,
                "evaluation_runtime_ms": evaluation_runtime_ms,
                "runtime_ms": (time.perf_counter() - started) * 1000,
                **self._metrics(evaluated),
            }
        except (ValueError, KeyError, TypeError, OSError) as error:
            output["results"]["ours_tabu"] = {
                "status": "error",
                "runtime_ms": (time.perf_counter() - started) * 1000,
                "error": str(error),
            }

        started = time.perf_counter()
        try:
            solution = self.benchmark.greedy(case)
            planning_runtime_ms = (time.perf_counter() - started) * 1000
            evaluation_started = time.perf_counter()
            evaluated = self.benchmark.evaluate(case, solution)
            evaluation_runtime_ms = (time.perf_counter() - evaluation_started) * 1000
            output["results"]["third_party_greedy"] = {
                "status": "ok",
                "planning_runtime_ms": planning_runtime_ms,
                "evaluation_runtime_ms": evaluation_runtime_ms,
                "runtime_ms": (time.perf_counter() - started) * 1000,
                **self._metrics(evaluated),
            }
        except (ValueError, KeyError, TypeError, OSError) as error:
            output["results"]["third_party_greedy"] = {
                "status": "error",
                "runtime_ms": (time.perf_counter() - started) * 1000,
                "error": str(error),
            }
        return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument(
        "--benchmark-root",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "third_party" / "benchmarks_v2",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--random-seed", type=int, default=42)
    parser.add_argument("--time-budget-ms", type=int, default=250)
    parser.add_argument("--max-iterations", type=int, default=100)
    args = parser.parse_args()
    config = SolverConfig(
        random_seed=args.random_seed,
        time_budget_ms=args.time_budget_ms,
        max_iterations=args.max_iterations,
    )
    result = BenchmarkV2Adapter(args.benchmark_root).compare_case(args.case, config)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return int(any(item["status"] != "ok" for item in result["results"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
