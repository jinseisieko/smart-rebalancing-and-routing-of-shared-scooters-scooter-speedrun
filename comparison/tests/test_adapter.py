"""Isolated adapter checks; these are not part of the independent core suite."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from comparison.benchmark_v2_adapter import BenchmarkV2Adapter, COMPARISON_MODE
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


if __name__ == "__main__":
    unittest.main()
