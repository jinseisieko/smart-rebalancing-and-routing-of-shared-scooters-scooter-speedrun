"""Strict export and optional benchmark v2 external-corpus integration tests."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from scooter_rebalancing.adapters.benchmark import (
    BenchmarkRunner,
    export_solution,
    export_v2_solution,
)
from scooter_rebalancing.core import Plan, SolverConfig, Stop, TruckRoute
from scooter_rebalancing.planner import GraphV2Planner
from scooter_rebalancing.routing import WeightedGraphRouter

BENCHMARK_ROOT = Path(os.environ.get("SCOOTER_BENCHMARK_ROOT", "/missing/benchmarks"))


class ExportTests(unittest.TestCase):
    def test_legacy_export_contains_only_its_permitted_fields(self):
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
class ExternalBenchmarkV2Tests(unittest.TestCase):
    def runner(self, config: SolverConfig | None = None) -> BenchmarkRunner:
        return BenchmarkRunner(
            GraphV2Planner(),
            BENCHMARK_ROOT / "benchmark.py",
            config or SolverConfig(time_budget_ms=30, max_iterations=15),
        )

    def assert_explicit_paths(self, result):
        self.assertEqual(result.status, "ok", result.error)
        assert result.metrics is not None
        self.assertTrue(result.metrics["complete"])
        for route in result.solution["routes"]:
            for stop in route["stops"]:
                self.assertIn("edge_ids", stop)
                self.assertIsInstance(stop["edge_ids"], list)

    def test_all_reference_cases_pass_with_explicit_paths(self):
        runner = self.runner()
        for case_path in sorted((BENCHMARK_ROOT / "cases").glob("edge_*.json")):
            with self.subTest(name=case_path.name):
                self.assert_explicit_paths(runner.run_case(case_path))

    def test_same_node_stop_exports_an_empty_explicit_path(self):
        result = self.runner().run_case(BENCHMARK_ROOT / "cases" / "edge_single_transfer.json")
        self.assert_explicit_paths(result)
        self.assertEqual(result.solution["routes"][0]["stops"][0]["edge_ids"], [])
        self.assertAlmostEqual(result.metrics["distance_km"], 2.0)
        self.assertAlmostEqual(result.metrics["makespan_minutes"], 4.0)

    def test_closure_detour_uses_actual_entry_times(self):
        case_path = BENCHMARK_ROOT / "cases" / "edge_closure_detour.json"
        result = self.runner().run_case(case_path)
        self.assert_explicit_paths(result)
        self.assertAlmostEqual(result.metrics["distance_km"], 4.9)
        self.assertAlmostEqual(result.metrics["makespan_minutes"], 8.0)
        self.assertEqual(
            result.solution["routes"][0]["stops"][1]["edge_ids"],
            ["A_X", "X_C", "C_D"],
        )
        for route in result.solution["routes"]:
            for stop in route["stops"]:
                self.assertNotIn("X_D", stop["edge_ids"])

    def test_initial_construction_matches_reference_greedy(self):
        runner = self.runner()
        for name in ("easy_daytime_s11.json", "hard_morning_s63.json"):
            with self.subTest(name=name):
                case_path = BENCHMARK_ROOT / "cases" / name
                case = json.loads(case_path.read_text(encoding="utf-8-sig"))
                self.assertEqual(GraphV2Planner().construct(case), runner.evaluator.greedy(case))

    def test_easy_daytime_regression_is_not_worse_than_explicit_greedy(self):
        runner = self.runner(SolverConfig())
        case_path = BENCHMARK_ROOT / "cases" / "easy_daytime_s11.json"
        result = runner.run_case(case_path)
        self.assert_explicit_paths(result)
        case = json.loads(case_path.read_text(encoding="utf-8-sig"))
        greedy_stops = runner.evaluator.greedy(case)
        greedy_solution = export_v2_solution(case, greedy_stops, WeightedGraphRouter(case))
        greedy = runner.evaluator.evaluate(case, greedy_solution)
        self.assertTrue(greedy["complete"])
        self.assertLessEqual(result.metrics["distance_km"], greedy["distance_km"] + 1e-8)
        self.assertEqual(result.metrics["unmet_target"], 0)

    def test_suite_exports_complete_v2_route_sheet(self):
        runner = self.runner()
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
            self.assertEqual(summary["corpus_version"], 2)
            self.assertEqual(summary["routing_mode"], "explicit_edge_ids")
            self.assertEqual(summary["complete_solutions"], 1)
            self.assertEqual(summary["route_sheets"], 1)
            route_sheet_path = output / "route_sheets" / "edge_single_transfer.route-sheet.json"
            route_sheet = json.loads(route_sheet_path.read_text())
            self.assertEqual(route_sheet["case_id"], "edge_single_transfer")
            self.assertTrue(route_sheet["metrics"]["complete"])
            self.assertTrue(route_sheet["routes"])
            for route in route_sheet["routes"]:
                self.assertIn("traversals", route)
                self.assertIn("visits", route)
                self.assertIn("minutes", route)
                self.assertIn("distance_km", route)
                for traversal in route["traversals"]:
                    self.assertIn("depart_minute", traversal)
                    self.assertIn("arrive_minute", traversal)

    def test_version_one_case_is_rejected(self):
        runner = self.runner()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(json.dumps({"version": 1, "distance_model": "euclidean_km"}))
            result = runner.run_case(path)
            self.assertEqual(result.status, "error")
            self.assertIn("version 2", result.error)


if __name__ == "__main__":
    unittest.main()
