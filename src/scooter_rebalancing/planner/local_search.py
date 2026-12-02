"""Feasibility-filtered Simulated Annealing over independent route trips."""

from __future__ import annotations

import math
import random
import time

from ..core import NetworkState, Plan, Router, Scenario, SolverConfig, Stop, TruckRoute
from ..execution import execute_plan
from .objective import Objective


class LocalSearch:
    """Improve trip order and truck assignment while preserving all constraints."""

    def __init__(self) -> None:
        self.last_iterations = 0

    def _split_routes(self, scenario: Scenario, plan: Plan) -> dict[str, list[list[Stop]]]:
        by_truck = {route.truck_id: route.stops for route in plan.routes}
        result: dict[str, list[list[Stop]]] = {}
        for truck_id in scenario.trucks:
            trips: list[list[Stop]] = []
            current: list[Stop] = []
            for stop in by_truck.get(truck_id, []):
                current.append(stop)
                if stop.place_id == scenario.depot_place_id:
                    if len(current) > 1:
                        trips.append(current)
                    current = []
            if current:
                trips.append([*current, Stop(scenario.depot_place_id)])
            result[truck_id] = trips
        return result

    def _copy(self, routes: dict[str, list[list[Stop]]]) -> dict[str, list[list[Stop]]]:
        return {truck_id: [list(trip) for trip in trips] for truck_id, trips in routes.items()}

    def _plan(self, scenario: Scenario, routes: dict[str, list[list[Stop]]]) -> Plan:
        return Plan(
            routes=[
                TruckRoute(
                    truck_id=truck_id,
                    stops=[stop for trip in trips for stop in trip],
                )
                for truck_id, trips in routes.items()
                if trips
            ]
        )

    def _neighbor(
        self,
        routes: dict[str, list[list[Stop]]],
        rng: random.Random,
    ) -> dict[str, list[list[Stop]]] | None:
        coordinates = [
            (truck_id, index)
            for truck_id, trips in routes.items()
            for index in range(len(trips))
        ]
        if len(coordinates) < 2:
            return None
        candidate = self._copy(routes)
        operations = (
            ("swap", "move", "reverse", "merge", "merge")
            if len(routes) > 1
            else ("swap", "reverse", "merge", "merge")
        )
        operation = rng.choice(operations)
        if operation == "merge":
            first, second = rng.sample(coordinates, 2)
            first_truck, first_index = first
            second_truck, second_index = second
            merged = (
                candidate[first_truck][first_index][:-1]
                + candidate[second_truck][second_index]
            )
            if first_truck == second_truck:
                for index in sorted((first_index, second_index), reverse=True):
                    candidate[first_truck].pop(index)
                candidate[first_truck].insert(min(first_index, second_index), merged)
            else:
                candidate[first_truck].pop(first_index)
                candidate[second_truck].pop(second_index)
                candidate[first_truck].insert(first_index, merged)
            return candidate
        if operation == "reverse":
            reversible = [truck_id for truck_id, trips in routes.items() if len(trips) >= 2]
            if not reversible:
                return None
            truck_id = rng.choice(reversible)
            first, second = sorted(rng.sample(range(len(routes[truck_id])), 2))
            candidate[truck_id][first : second + 1] = reversed(
                candidate[truck_id][first : second + 1]
            )
            return candidate
        first, second = rng.sample(coordinates, 2)
        if operation == "swap":
            first_truck, first_index = first
            second_truck, second_index = second
            candidate[first_truck][first_index], candidate[second_truck][second_index] = (
                candidate[second_truck][second_index],
                candidate[first_truck][first_index],
            )
            return candidate
        source_truck, source_index = first
        target_truck = rng.choice([truck_id for truck_id in routes if truck_id != source_truck])
        trip = candidate[source_truck].pop(source_index)
        target_index = rng.randrange(len(candidate[target_truck]) + 1)
        candidate[target_truck].insert(target_index, trip)
        return candidate

    def improve(
        self,
        scenario: Scenario,
        initial: Plan,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
        deadline: float,
    ) -> Plan:
        """Return the best feasible plan found before the iteration or time limit."""

        initial_result = execute_plan(scenario, initial, router, network_state)
        if not initial_result.feasible:
            return Plan(routes=[])
        objective = Objective(scenario)
        current = initial
        current_result = initial_result
        current_value = objective.value(objective.metrics(current_result))
        best = current
        best_value = current_value
        rng = random.Random(config.random_seed)
        routes = self._split_routes(scenario, current)
        self.last_iterations = 0
        for iteration in range(config.max_iterations):
            if time.perf_counter() >= deadline:
                break
            candidate_routes = self._neighbor(routes, rng)
            if candidate_routes is None:
                break
            candidate = self._plan(scenario, candidate_routes)
            result = execute_plan(scenario, candidate, router, network_state)
            self.last_iterations = iteration + 1
            if not result.feasible:
                continue
            candidate_value = objective.value(objective.metrics(result))
            progress = iteration / max(1, config.max_iterations - 1)
            temperature = max(0.001, max(1.0, abs(current_value) * 0.01) * (1.0 - progress))
            delta = candidate_value - current_value
            if delta <= 0 or rng.random() < math.exp(-delta / temperature):
                current = candidate
                current_result = result
                current_value = candidate_value
                routes = candidate_routes
                if candidate_value < best_value - 1e-12:
                    best = candidate
                    best_value = candidate_value
        return best
