"""Default planner: regret-based insertion followed by Tabu Search."""

from __future__ import annotations

import time

from ..core import NetworkState, Plan, Router, Scenario, SolverConfig
from .cached_router import CachedRouter
from .insertion import RegretInsertion
from .missions import MissionBuilder
from .tabu_search import TabuSearch


class TabuPlanner:
    """Return the best feasible empty, partial, or complete plan found."""

    def __init__(self) -> None:
        self.mission_builder = MissionBuilder()
        self.inserter = RegretInsertion()
        self.search = TabuSearch()

    def plan(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
    ) -> Plan:
        started = time.perf_counter()
        deadline = started + max(0, config.time_budget_ms) / 1000.0
        cached_router = CachedRouter(router)
        missions = self.mission_builder.build(scenario, cached_router, network_state)
        initial = self.inserter.build(
            scenario,
            missions,
            cached_router,
            network_state,
            deadline,
        )
        if not missions or not initial.routes or config.max_iterations <= 0:
            return initial
        if time.perf_counter() >= deadline:
            return initial
        return self.search.improve(
            scenario,
            initial,
            cached_router,
            network_state,
            config,
            deadline,
        )


DefaultPlanner = TabuPlanner
