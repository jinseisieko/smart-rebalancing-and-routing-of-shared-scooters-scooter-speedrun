"""Strict export and optional external-corpus integration tests."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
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

    def test_easy_night_regression_is_not_worse_than_greedy(self):
        runner = BenchmarkRunner(
            HeuristicPlanner(),
            BENCHMARK_ROOT / "benchmark.py",
            SolverConfig(),
        )
        case_path = BENCHMARK_ROOT / "cases" / "easy_night_s102.json"
        result = runner.run_case(case_path)
        self.assertEqual(result.status, "ok", result.error)
        assert result.metrics is not None
        case = json.loads(case_path.read_text(encoding="utf-8-sig"))
        greedy = runner.evaluator.evaluate(case, runner.evaluator.greedy(case))
        self.assertLessEqual(result.metrics["score"], greedy["score"] + 1e-8)
        self.assertEqual(result.metrics["unmet_target"], 0)

    def test_suite_exports_complete_route_sheet(self):
        runner = BenchmarkRunner(
            HeuristicPlanner(),
            BENCHMARK_ROOT / "benchmark.py",
            SolverConfig(time_budget_ms=30, max_iterations=15),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cases = root / "cases"
            cases.mkdir()
            shutil.copy(
                BENCHMARK_ROOT / "cases" / "edge_single_transfer.json",
                cases / "edge_single_transfer.json",
            )
            output = root / "output"
            result = runner.run_suite(cases, output)
            self.assertFalse(result.failures)
            summary = json.loads((output / "summary.json").read_text())
            self.assertEqual(summary["route_sheets"], 1)
            route_sheet_path = output / "route_sheets" / "edge_single_transfer.route-sheet.json"
            route_sheet = json.loads(route_sheet_path.read_text())
            self.assertEqual(route_sheet["case_id"], "edge_single_transfer")
            self.assertIn("makespan_minutes", route_sheet["metrics"])
            self.assertTrue(route_sheet["routes"])
            for route in route_sheet["routes"]:
                self.assertIn("stops", route)
                self.assertIn("minutes", route)
                self.assertTrue(route["paths"])
                for path in route["paths"]:
                    self.assertIn("origin_place_id", path)
                    self.assertIn("destination_place_id", path)
                    self.assertIn("travel_minutes", path)


if __name__ == "__main__":
    unittest.main()
