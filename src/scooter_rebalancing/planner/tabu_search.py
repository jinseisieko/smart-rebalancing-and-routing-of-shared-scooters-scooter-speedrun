"""Best-admissible-move Tabu Search over feasible chains of depot trips."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Iterator

from ..core import NetworkState, Plan, Router, Scenario, SolverConfig, Stop
from ..execution import execute_plan
from .missions import routes_to_plan
from .objective import Objective


@dataclass(frozen=True)
class _Candidate:
    value: float
    routes: dict[str, list[list[Stop]]]
    attribute: tuple


def _copy_routes(routes: dict[str, list[list[Stop]]]) -> dict[str, list[list[Stop]]]:
    return {truck_id: [list(trip) for trip in trips] for truck_id, trips in routes.items()}


def _trip_attribute(trip: list[Stop]) -> tuple:
    return tuple((stop.place_id, stop.pickup, stop.drop, stop.collect) for stop in trip)


class TabuSearch:
    """Explore non-improving moves while protecting the best feasible solution."""

    def __init__(self) -> None:
        self.last_iterations = 0

    def _split(self, scenario: Scenario, plan: Plan) -> dict[str, list[list[Stop]]]:
        by_truck = {route.truck_id: route.stops for route in plan.routes}
        routes: dict[str, list[list[Stop]]] = {}
        for truck_id in scenario.trucks:
            trips: list[list[Stop]] = []
            trip: list[Stop] = []
            for stop in by_truck.get(truck_id, []):
                trip.append(stop)
                if stop.place_id == scenario.depot_place_id:
                    if len(trip) > 1:
                        trips.append(trip)
                    trip = []
            if trip:
                trips.append([*trip, Stop(scenario.depot_place_id)])
            routes[truck_id] = trips
        return routes

    def _neighbors(
        self,
        scenario: Scenario,
        routes: dict[str, list[list[Stop]]],
    ) -> Iterator[tuple[dict[str, list[list[Stop]]], tuple]]:
        coordinates = [
            (truck_id, index)
            for truck_id, trips in routes.items()
            for index in range(len(trips))
        ]
        if len(coordinates) < 2:
            return

        # Ordered merges are listed first because they often remove an entire return leg.
        for first in coordinates:
            for second in coordinates:
                if first == second:
                    continue
                first_truck, first_index = first
                second_truck, second_index = second
                candidate = _copy_routes(routes)
                merged = (
                    candidate[first_truck][first_index][:-1]
                    + candidate[second_truck][second_index]
                )
                attribute = tuple(
                    sorted(
                        (
                            _trip_attribute(routes[first_truck][first_index]),
                            _trip_attribute(routes[second_truck][second_index]),
                        )
                    )
                )
                if first_truck == second_truck:
                    for index in sorted((first_index, second_index), reverse=True):
                        candidate[first_truck].pop(index)
                    candidate[first_truck].insert(min(first_index, second_index), merged)
                else:
                    candidate[first_truck].pop(first_index)
                    candidate[second_truck].pop(second_index)
                    candidate[first_truck].insert(first_index, merged)
                yield candidate, ("chain", attribute)

        for first in coordinates:
            for second in coordinates:
                if first >= second:
                    continue
                first_truck, first_index = first
                second_truck, second_index = second
                candidate = _copy_routes(routes)
                candidate[first_truck][first_index], candidate[second_truck][second_index] = (
                    candidate[second_truck][second_index],
                    candidate[first_truck][first_index],
                )
                attribute = tuple(
                    sorted(
                        (
                            _trip_attribute(routes[first_truck][first_index]),
                            _trip_attribute(routes[second_truck][second_index]),
                        )
                    )
                )
                yield candidate, ("exchange", attribute)

        for source_truck, source_index in coordinates:
            trip = routes[source_truck][source_index]
            attribute = _trip_attribute(trip)
            for target_truck in routes:
                for target_index in range(len(routes[target_truck]) + 1):
                    if target_truck == source_truck and target_index in {
                        source_index,
                        source_index + 1,
                    }:
                        continue
                    candidate = _copy_routes(routes)
                    moved = candidate[source_truck].pop(source_index)
                    adjusted = target_index
                    if target_truck == source_truck and target_index > source_index:
                        adjusted -= 1
                    candidate[target_truck].insert(adjusted, moved)
                    yield candidate, ("relocate", attribute)

        for truck_id, trips in routes.items():
            for first in range(len(trips)):
                for last in range(first + 1, len(trips)):
                    candidate = _copy_routes(routes)
                    segment = trips[first : last + 1]
                    candidate[truck_id][first : last + 1] = reversed(segment)
                    attribute = tuple(sorted(_trip_attribute(trip) for trip in segment))
                    yield candidate, ("reverse", attribute)

    def improve(
        self,
        scenario: Scenario,
        initial: Plan,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
        deadline: float,
    ) -> Plan:
        initial_result = execute_plan(scenario, initial, router, network_state)
        if not initial_result.feasible:
            return Plan(routes=[])
        objective = Objective(scenario)
        current = initial
        current_value = objective.value(objective.metrics(initial_result))
        best = initial
        best_value = current_value
        routes = self._split(scenario, current)
        rng = random.Random(config.random_seed)
        tabu_until: dict[tuple, int] = {}
        self.last_iterations = 0

        for iteration in range(config.max_iterations):
            if time.perf_counter() >= deadline:
                break
            admissible: _Candidate | None = None
            fallback: _Candidate | None = None
            for candidate_routes, attribute in self._neighbors(scenario, routes):
                if time.perf_counter() >= deadline:
                    break
                candidate = routes_to_plan(scenario, candidate_routes)
                result = execute_plan(scenario, candidate, router, network_state)
                if not result.feasible:
                    continue
                value = objective.value(objective.metrics(result))
                item = _Candidate(value, candidate_routes, attribute)
                if fallback is None or (value, str(attribute)) < (fallback.value, str(fallback.attribute)):
                    fallback = item
                is_tabu = tabu_until.get(attribute, -1) > iteration
                if is_tabu and value >= best_value - 1e-12:
                    continue
                if admissible is None or (value, str(attribute)) < (
                    admissible.value,
                    str(admissible.attribute),
                ):
                    admissible = item
            selected = admissible or fallback
            if selected is None:
                break
            routes = selected.routes
            current = routes_to_plan(scenario, routes)
            current_value = selected.value
            tenure = 3 + len(scenario.trucks) + rng.randrange(3)
            tabu_until[selected.attribute] = iteration + tenure + 1
            self.last_iterations = iteration + 1
            if current_value < best_value - 1e-12:
                best = current
                best_value = current_value
        return best
