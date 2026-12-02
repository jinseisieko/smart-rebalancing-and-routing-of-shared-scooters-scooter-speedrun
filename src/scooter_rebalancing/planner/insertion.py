"""Feasible regret-based insertion of transport missions into truck routes."""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..core import NetworkState, Plan, Router, Scenario, Stop
from ..execution import execute_plan
from .missions import Mission, routes_to_plan
from .objective import Objective


@dataclass(frozen=True)
class _Insertion:
    value: float
    truck_id: str
    position: int
    routes: dict[str, list[list[Stop]]]


class RegretInsertion:
    """Prioritize missions with the largest loss between their best two insertions."""

    def _plan_value(self, scenario: Scenario, plan: Plan, router: Router, state: NetworkState):
        result = execute_plan(scenario, plan, router, state)
        if not result.feasible:
            return None
        objective = Objective(scenario)
        return objective.value(objective.metrics(result))

    def build(
        self,
        scenario: Scenario,
        missions: list[Mission],
        router: Router,
        network_state: NetworkState,
        deadline: float,
    ) -> Plan:
        routes: dict[str, list[list[Stop]]] = {truck_id: [] for truck_id in scenario.trucks}
        pending = list(missions)
        while pending:
            selected: Mission | None = None
            selected_insertion: _Insertion | None = None
            selected_key = None
            for mission in pending:
                if time.perf_counter() >= deadline:
                    return routes_to_plan(scenario, routes)
                options: list[_Insertion] = []
                for truck_id, truck in scenario.trucks.items():
                    if mission.quantity > truck.capacity:
                        continue
                    for position in range(len(routes[truck_id]) + 1):
                        candidate = {key: list(value) for key, value in routes.items()}
                        candidate[truck_id].insert(position, mission.trip(scenario.depot_place_id))
                        value = self._plan_value(
                            scenario,
                            routes_to_plan(scenario, candidate),
                            router,
                            network_state,
                        )
                        if value is not None:
                            options.append(_Insertion(value, truck_id, position, candidate))
                if not options:
                    continue
                options.sort(key=lambda item: (item.value, item.truck_id, item.position))
                best = options[0]
                regret = (
                    options[1].value - best.value
                    if len(options) > 1
                    else 1_000_000.0 + abs(best.value) * 1e-6
                )
                key = (regret, -best.value, -mission.id)
                if selected_key is None or key > selected_key:
                    selected, selected_insertion, selected_key = mission, best, key
            if selected is None or selected_insertion is None:
                break
            routes = selected_insertion.routes
            pending.remove(selected)
        return routes_to_plan(scenario, routes)
