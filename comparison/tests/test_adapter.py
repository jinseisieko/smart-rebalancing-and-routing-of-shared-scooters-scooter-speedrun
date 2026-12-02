"""Isolated adapter checks; these are not part of the independent core suite."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from comparison.benchmark_v2_adapter import BenchmarkV2Adapter, COMPARISON_MODE
from comparison.run_suite import summarize
from scooter_rebalancing.core import SolverConfig

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_ROOT = ROOT / "third_party" / "benchmarks_v2"


@unittest.skipUnless(
    (BENCHMARK_ROOT / "benchmark.py").is_file(),
    "the optional unchanged third-party resource is not installed",
)
class ComparisonAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.adapter = BenchmarkV2Adapter(BENCHMARK_ROOT)

    def test_translation_preserves_external_fleet_and_station_contract(self) -> None:
        case_path = BENCHMARK_ROOT / "cases" / "edge_single_transfer.json"
        case = json.loads(case_path.read_text(encoding="utf-8"))
        scenario, _, state = self.adapter.translate(case)
        self.assertEqual(set(scenario.stations), {item["id"] for item in case["stations"]})
        self.assertEqual(set(scenario.trucks), {item["id"] for item in case["trucks"]})
        self.assertEqual(scenario.service_minutes_per_scooter, 0.0)
        self.assertTrue(all(station.low_battery == 0 for station in scenario.stations.values()))
        self.assertEqual(state.period, case["period"])

    def test_comparison_uses_one_external_automatic_router(self) -> None:
        result = self.adapter.compare_case(
            BENCHMARK_ROOT / "cases" / "edge_single_transfer.json",
            SolverConfig(time_budget_ms=100, max_iterations=30),
        )
        self.assertEqual(result["mode"], COMPARISON_MODE)
        self.assertEqual(result["results"]["ours_tabu"]["status"], "ok", result)
        self.assertTrue(result["results"]["ours_tabu"]["complete"], result)
        self.assertTrue(result["results"]["third_party_greedy"]["complete"], result)

    def test_product_modules_do_not_import_comparison_or_third_party_code(self) -> None:
        source_root = ROOT / "src" / "scooter_rebalancing"
        forbidden = ("third_party", "benchmark_v2", "comparison.")
        offenders = [
            str(path.relative_to(ROOT))
            for path in source_root.rglob("*.py")
            if any(token in path.read_text(encoding="utf-8") for token in forbidden)
        ]
        self.assertEqual(offenders, [])


class SummaryTests(unittest.TestCase):
    @staticmethod
    def _row(ours_complete: bool) -> dict:
        def result(complete: bool, distance: float) -> dict:
            return {
                "status": "ok",
                "complete": complete,
                "unmet_target": 0 if complete else 4,
                "distance_km": distance,
                "makespan_minutes": 10.0,
                "reroute_count": 0,
                "planning_runtime_ms": 2.0,
            }

        return {
            "difficulty": "easy",
            "results": {
                "ours_tabu": result(ours_complete, 10.0),
                "third_party_greedy": result(True, 12.0),
            },
        }

    def test_quality_uses_only_paired_complete_cases(self) -> None:
        summary = summarize([self._row(True), self._row(False)])
        self.assertEqual(summary["total_cases"], 2)
        self.assertEqual(summary["paired_complete_cases"], 1)
        self.assertEqual(summary["methods"]["ours_tabu"]["incomplete"], 1)
        self.assertEqual(summary["paired_quality"]["distance_wins"], 1)
        self.assertEqual(summary["paired_quality"]["mean_distance_delta_km"], -2.0)


if __name__ == "__main__":
    unittest.main()
