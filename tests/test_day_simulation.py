"""Full-day continuity, demand, charging, traffic, and API tests."""

from __future__ import annotations

import unittest
from pathlib import Path

from scooter_rebalancing.app.api import ApplicationService
from scooter_rebalancing.app.orchestrator import load_scenario
from scooter_rebalancing.core import SolverConfig
from scooter_rebalancing.simulation import DaySimulation

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCENARIO = PROJECT_ROOT / "examples" / "graph_demo.json"
CONFIG = SolverConfig(time_budget_ms=80, max_iterations=20)


class DaySimulationTests(unittest.TestCase):
    def setUp(self):
        self.loaded, self.router = load_scenario(SCENARIO)
        self.day = DaySimulation(self.loaded, self.router, config=CONFIG)

    def run_until(self, view, predicate, limit=1000):
        for _ in range(limit):
            if predicate(view):
                return view
            view = self.day.step()
        self.fail(f"Condition was not reached; last state was {view.status}/{view.phase}")

    def test_complete_day_conserves_stock_and_prepares_morning(self):
        view = self.day.start()
        view = self.run_until(view, lambda item: item.status == "completed")
        self.assertEqual(view.phase, "day_completed")
        self.assertEqual(view.day_metrics["completed_periods"], 4)
        self.assertEqual(
            view.day_metrics["parallel_minutes"],
            sum(period["metrics"]["makespan_minutes"] for period in view.periods),
        )
        self.assertLessEqual(
            view.day_metrics["parallel_minutes"],
            view.day_metrics["total_vehicle_minutes"],
        )
        self.assertEqual(view.day_metrics["unmet_target"], 0)
        self.assertEqual(view.day_metrics["uncollected"], 0)
        self.assertGreater(view.day_metrics["charged_scooters"], 0)
        total = (
            view.day_metrics["station_ready"]
            + view.day_metrics["station_low"]
            + view.day_metrics["depot_ready"]
            + view.day_metrics["depot_low"]
        )
        self.assertEqual(total, 180)
        morning = self.loaded.raw_source["day_schedule"]["periods"][0]["stations"]
        final_stations = {station["id"]: station for station in view.stations}
        for station_id, profile in morning.items():
            self.assertGreaterEqual(final_stations[station_id]["available"], profile["target"])
            self.assertEqual(final_stations[station_id]["target"], profile["target"])
            self.assertEqual(final_stations[station_id]["deficit"], 0)
        self.assertTrue(all("distance_km" in route and "minutes" in route for route in view.routes))
        self.assertEqual([period["status"] for period in view.periods], ["completed"] * 4)
        self.assertEqual([period["demand"]["rentals"] for period in view.periods], [42, 39, 44, 8])

    def test_parallel_time_tracks_active_period_makespan(self):
        view = self.day.start()
        self.assertEqual(view.day_metrics["parallel_minutes"], 0)
        view = self.run_until(
            view,
            lambda item: item.day_metrics["parallel_minutes"] > 0,
        )
        self.assertEqual(
            view.day_metrics["parallel_minutes"],
            view.metrics["makespan_minutes"],
        )
        self.assertLessEqual(
            view.day_metrics["parallel_minutes"],
            view.day_metrics["total_vehicle_minutes"],
        )

    def test_period_traffic_changes_and_blocked_road_persists(self):
        view = self.day.start()
        self.assertEqual(view.clock, "07:00")
        first_edge = view.paths[-1]["edge_ids"][0]
        view = self.day.block_edge(first_edge)
        self.assertTrue(any(event["kind"] == "route_replanned" for event in view.events))
        morning_path = self.router.shortest_path(
            "depot", "university", self.day.active.network_state
        )
        view = self.run_until(view, lambda item: item.period == "daytime")
        self.assertIn(first_edge, view.blocked_edges)
        self.assertEqual(view.clock, "10:00")
        daytime_path = self.router.shortest_path(
            "depot", "university", self.day.active.network_state
        )
        self.assertNotEqual(morning_path.travel_minutes, daytime_path.travel_minutes)
        view = self.day.unblock_edge(first_edge)
        self.assertNotIn(first_edge, view.blocked_edges)

    def test_service_runs_full_day_through_existing_step_control(self):
        service = ApplicationService(SCENARIO, CONFIG)
        started = service.start_day()
        self.assertEqual(started["simulation"]["mode"], "day")
        self.assertEqual(started["simulation"]["period"], "morning")
        self.assertIsNone(started["solution"])
        current = started
        for _ in range(1000):
            if current["simulation"]["status"] == "completed":
                break
            current = service.step()
        self.assertEqual(current["simulation"]["day_metrics"]["completed_periods"], 4)
        reset = service.reset()
        self.assertEqual(reset["simulation"]["status"], "idle")
        self.assertIsNone(service.day_simulation)


if __name__ == "__main__":
    unittest.main()
