"""Execution-order, capacity, stock, and metric regression tests."""

from __future__ import annotations

import unittest

from scooter_rebalancing.core import NetworkState, Plan, Scenario, Stop, TruckRoute
from scooter_rebalancing.execution import execute_plan
from scooter_rebalancing.metrics import calculate_metrics

from tests.helpers import simple_router, simple_scenario


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.scenario = simple_scenario()
        self.router = simple_router(self.scenario)
        self.state = NetworkState(period="morning")

    def execute(self, routes):
        return execute_plan(self.scenario, Plan(routes), self.router, self.state)

    def test_transfer_includes_return_and_final_metrics(self):
        result = self.execute([
            TruckRoute("t1", [Stop("a", pickup=3), Stop("b", drop=3)])
        ])
        self.assertTrue(result.feasible, result.violations)
        self.assertEqual(result.state.stations["a"].available, 2)
        self.assertEqual(result.state.stations["b"].available, 3)
        self.assertEqual(result.state.trucks["t1"].place_id, "depot")
        self.assertEqual(result.state.trucks["t1"].load, 0)
        metrics = calculate_metrics(self.scenario, result)
        self.assertEqual(metrics.unmet_target, 0)
        self.assertAlmostEqual(metrics.total_distance_km, 6)
        self.assertAlmostEqual(metrics.total_vehicle_minutes, 18)
        self.assertAlmostEqual(metrics.makespan_minutes, 18)
        self.assertAlmostEqual(metrics.score, 106)

    def test_collection_is_unloaded_at_intermediate_depot(self):
        result = self.execute([
            TruckRoute(
                "t1",
                [
                    Stop("a", collect=2),
                    Stop("depot"),
                    Stop("a", pickup=3),
                    Stop("b", drop=3),
                ],
            )
        ])
        self.assertTrue(result.feasible, result.violations)
        self.assertEqual(result.state.depot_low, 2)
        self.assertEqual(result.state.stations["a"].collected, 2)
        self.assertEqual(calculate_metrics(self.scenario, result).uncollected, 0)

    def test_capacity_combines_charged_and_low_battery(self):
        result = self.execute([TruckRoute("t1", [Stop("a", pickup=3, collect=2)])])
        self.assertFalse(result.feasible)
        self.assertIn("capacity exceeded", result.violations[0])

    def test_routes_share_station_stock_sequentially(self):
        result = self.execute([
            TruckRoute("t1", [Stop("a", pickup=4)]),
            TruckRoute("t2", [Stop("a", pickup=4)]),
        ])
        self.assertFalse(result.feasible)
        self.assertIn("exceeds stock", result.violations[0])

    def test_repeated_truck_is_rejected(self):
        route = TruckRoute("t1", [Stop("a", pickup=1)])
        result = self.execute([route, route])
        self.assertFalse(result.feasible)
        self.assertIn("repeated truck", result.violations[0])

    def test_shift_limit_is_checked_after_return_and_service(self):
        scenario = self.scenario
        shifted = Scenario(
            id=scenario.id,
            period=scenario.period,
            depot_place_id=scenario.depot_place_id,
            places=scenario.places,
            stations=scenario.stations,
            trucks={"t1": type(scenario.trucks["t1"])("t1", 4, 20, 5)},
            service_minutes_per_scooter=scenario.service_minutes_per_scooter,
            weights=scenario.weights,
        )
        result = execute_plan(
            shifted,
            Plan([TruckRoute("t1", [Stop("a", pickup=1)])]),
            simple_router(shifted),
            self.state,
        )
        self.assertFalse(result.feasible)
        self.assertIn("shift exceeded", result.violations[0])

    def test_empty_plan_is_feasible_partial_solution(self):
        result = self.execute([])
        self.assertTrue(result.feasible)
        metrics = calculate_metrics(self.scenario, result)
        self.assertEqual(metrics.unmet_target, 3)
        self.assertEqual(metrics.uncollected, 2)
        self.assertEqual(metrics.total_distance_km, 0)


if __name__ == "__main__":
    unittest.main()
