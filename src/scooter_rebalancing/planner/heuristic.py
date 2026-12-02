"""Reproducible construction-plus-improvement scooter planner."""

from __future__ import annotations

import time

from ..core import NetworkState, Plan, Planner, Router, Scenario, SolverConfig
from ..execution import execute_plan
from .cached_router import CachedRouter
from .construction import ConstructionHeuristic
from .local_search import LocalSearch
from .objective import Objective


class HeuristicPlanner:
    """Always return the best feasible empty, partial, or complete plan found."""

    def __init__(self) -> None:
        self.constructor = ConstructionHeuristic()
        self.local_search = LocalSearch()

    def plan(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
    ) -> Plan:
        started = time.perf_counter()
        budget_seconds = max(0, config.time_budget_ms) / 1000.0
        deadline = started + budget_seconds
        cached_router = CachedRouter(router)
        initial = self.constructor.construct(
            scenario,
            cached_router,
            network_state,
            config,
            deadline,
        )
        initial_result = execute_plan(scenario, initial, cached_router, network_state)
        if not initial_result.feasible:
            return Plan(routes=[])
        if time.perf_counter() < deadline:
            distance_plan = self.constructor.construct(
                scenario,
                cached_router,
                network_state,
                config,
                deadline,
                priority="distance",
            )
            distance_result = execute_plan(scenario, distance_plan, cached_router, network_state)
            if distance_result.feasible:
                objective = Objective(scenario)
                initial_value = objective.value(objective.metrics(initial_result))
                distance_value = objective.value(objective.metrics(distance_result))
                if distance_value < initial_value - 1e-12:
                    initial, initial_result = distance_plan, distance_result
        if time.perf_counter() >= deadline or config.max_iterations <= 0:
            return initial
        improved = self.local_search.improve(
            scenario,
            initial,
            cached_router,
            network_state,
            config,
            deadline,
        )
        result = execute_plan(scenario, improved, cached_router, network_state)
        return improved if result.feasible else initial


# A short alias for external runners that accept a Planner implementation.
DefaultPlanner = HeuristicPlanner
