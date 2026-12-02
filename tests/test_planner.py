"""Planner feasibility, reproducibility, and immutability tests."""

from __future__ import annotations

import copy
import unittest

from scooter_rebalancing.core import (
    NetworkState,
    Place,
    Plan,
    Scenario,
    ScoreWeights,
    SolverConfig,
    StationSpec,
    TruckSpec,
)
from scooter_rebalancing.execution import execute_plan
from scooter_rebalancing.metrics import calculate_metrics
from scooter_rebalancing.planner import HeuristicPlanner

from tests.helpers import simple_router, simple_scenario


class PlannerTests(unittest.TestCase):
    def test_plan_is_feasible_and_reproducible(self):
        scenario = simple_scenario()
        before = copy.deepcopy(scenario)
        router = simple_router(scenario)
        state = NetworkState(period=scenario.period)
        config = SolverConfig(random_seed=7, time_budget_ms=100, max_iterations=25)
        first = HeuristicPlanner().plan(scenario, router, state, config)
        second = HeuristicPlanner().plan(scenario, router, state, config)
        self.assertEqual(first, second)
        self.assertEqual(scenario, before)
        result = execute_plan(scenario, first, router, state)
        self.assertTrue(result.feasible, result.violations)
        self.assertGreater(len(first.routes), 0)

    def test_route_merging_reaches_the_short_expected_path(self):
        scenario = Scenario(
            id="merge_regression",
            period="morning",
            depot_place_id="depot",
            places={
                place_id: Place(place_id, x_km, 0)
                for place_id, x_km in (
                    ("depot", 0),
                    ("s1", 1),
                    ("d1", 2),
                    ("s2", 3),
                    ("d2", 4),
                )
            },
            stations={
                "s1": StationSpec("s1", "s1", "surplus", 2, 0, 0, 0),
                "d1": StationSpec("d1", "d1", "deficit", 0, 0, 2, 0),
                "s2": StationSpec("s2", "s2", "surplus", 2, 0, 0, 0),
                "d2": StationSpec("d2", "d2", "deficit", 0, 0, 2, 0),
            },
            trucks={"v0": TruckSpec("v0", 2, 100, 1000)},
            service_minutes_per_scooter=0,
            weights=ScoreWeights(),
        )
        router = simple_router(scenario)
        state = NetworkState(period=scenario.period)
        initial = HeuristicPlanner().plan(
            scenario,
            router,
            state,
            SolverConfig(time_budget_ms=50, max_iterations=0),
        )
        improved = HeuristicPlanner().plan(
            scenario,
            router,
            state,
            SolverConfig(time_budget_ms=100, max_iterations=100),
        )
        initial_result = execute_plan(scenario, initial, router, state)
        improved_result = execute_plan(scenario, improved, router, state)
        self.assertTrue(improved_result.feasible, improved_result.violations)
        initial_metrics = calculate_metrics(scenario, initial_result)
        improved_metrics = calculate_metrics(scenario, improved_result)
        self.assertEqual(improved_metrics.unmet_target, 0)
        self.assertLess(improved_metrics.total_distance_km, initial_metrics.total_distance_km)
        self.assertAlmostEqual(improved_metrics.total_distance_km, 8.0)

    def test_no_fleet_returns_empty_plan(self):
        scenario = simple_scenario()
        empty = type(scenario)(
            id="empty",
            period=scenario.period,
            depot_place_id=scenario.depot_place_id,
            places=scenario.places,
            stations=scenario.stations,
            trucks={},
            service_minutes_per_scooter=scenario.service_minutes_per_scooter,
            weights=scenario.weights,
        )
        plan = HeuristicPlanner().plan(
            empty,
            simple_router(empty),
            NetworkState(),
            SolverConfig(),
        )
        self.assertEqual(plan, Plan(routes=[]))


if __name__ == "__main__":
    unittest.main()
