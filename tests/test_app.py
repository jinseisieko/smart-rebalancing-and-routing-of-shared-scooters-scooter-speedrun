"""Application orchestration and API-state tests."""

from __future__ import annotations

import unittest
from pathlib import Path

from scooter_rebalancing.app import solve_file
from scooter_rebalancing.app.api import ApplicationService
from scooter_rebalancing.core import SolverConfig

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCENARIO = PROJECT_ROOT / "examples" / "graph_demo.json"


class ApplicationTests(unittest.TestCase):
    def test_solve_file_returns_metrics_and_route_sheets(self):
        response = solve_file(SCENARIO, SolverConfig(time_budget_ms=50, max_iterations=15))
        payload = response.to_dict()
        self.assertTrue(payload["feasible"], payload["violations"])
        self.assertIn("makespan_minutes", payload["metrics"])
        self.assertEqual(set(payload["solution"]), {"routes"})
        self.assertGreater(len(payload["routes"]), 0)

    def test_service_controls_follow_real_state(self):
        service = ApplicationService(SCENARIO, SolverConfig(time_budget_ms=50, max_iterations=15))
        self.assertEqual(service.snapshot()["simulation"]["status"], "idle")
        solved = service.solve()
        self.assertIsNotNone(solved["solution"])
        started = service.start()
        self.assertEqual(started["simulation"]["status"], "running")
        stepped = service.step()
        self.assertGreater(len(stepped["simulation"]["events"]), 1)
        blocked = service.block_edge("e01")
        self.assertIn("e01", blocked["simulation"]["blocked_edges"])
        reset = service.reset()
        self.assertEqual(reset["simulation"]["status"], "idle")
        self.assertIsNone(reset["solution"])


if __name__ == "__main__":
    unittest.main()
