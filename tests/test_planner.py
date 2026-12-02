"""Planner feasibility, reproducibility, and immutability tests."""

from __future__ import annotations

import copy
import unittest

from scooter_rebalancing.core import NetworkState, Plan, SolverConfig
from scooter_rebalancing.execution import execute_plan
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
