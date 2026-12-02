"""Strict export and optional external-corpus integration tests."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from scooter_rebalancing.adapters.benchmark import BenchmarkRunner, export_solution
from scooter_rebalancing.core import Plan, SolverConfig, Stop, TruckRoute
from scooter_rebalancing.planner import HeuristicPlanner

BENCHMARK_ROOT = Path(os.environ.get("SCOOTER_BENCHMARK_ROOT", "/missing/benchmarks"))


class ExportTests(unittest.TestCase):
    def test_export_contains_only_permitted_fields(self):
        plan = Plan([
            TruckRoute(
                "v0",
                [Stop("s0", pickup=2), Stop("s1", drop=2), Stop("depot")],
            )
        ])
        self.assertEqual(
            export_solution(plan),
            {
                "routes": [
                    {
                        "truck_id": "v0",
                        "stops": [
                            {"station_id": "s0", "pickup": 2},
                            {"station_id": "s1", "drop": 2},
                            {"station_id": "depot"},
                        ],
                    }
                ]
            },
        )


@unittest.skipUnless(
    (BENCHMARK_ROOT / "benchmark.py").is_file(),
    "Set SCOOTER_BENCHMARK_ROOT to run external evaluator integration",
)
class ExternalBenchmarkTests(unittest.TestCase):
    def test_representative_cases_pass_external_evaluator(self):
        runner = BenchmarkRunner(
            HeuristicPlanner(),
            BENCHMARK_ROOT / "benchmark.py",
            SolverConfig(time_budget_ms=30, max_iterations=15),
        )
        for name in (
            "edge_single_transfer.json",
            "edge_battery_collection.json",
            "edge_capacity_multiple_trips.json",
            "edge_insufficient_supply.json",
            "edge_no_fleet.json",
            "edge_shift_too_short.json",
        ):
            with self.subTest(name=name):
                result = runner.run_case(BENCHMARK_ROOT / "cases" / name)
                self.assertEqual(result.status, "ok", result.error)


if __name__ == "__main__":
    unittest.main()
