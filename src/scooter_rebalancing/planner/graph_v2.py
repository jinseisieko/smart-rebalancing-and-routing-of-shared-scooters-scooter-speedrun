"""Allocation and local-search planning for benchmark v2 graph cases."""

from __future__ import annotations

import random
import time
from typing import Any, Callable

from ..core import SolverConfig
from ..routing import WeightedGraphRouter

StopSolution = dict[str, Any]
Evaluation = Callable[[StopSolution], tuple[dict[str, Any], dict[str, Any]]]
Job = list[dict[str, Any]]
AssignedJobs = list[tuple[str, list[Job]]]


class GraphV2Planner:
    """Construct complete transfers, then improve distance without losing feasibility."""

    def construct(self, case: dict[str, Any]) -> StopSolution:
        """Assign pickup/delivery pairs by earliest delivery, then unit distance."""

        router = WeightedGraphRouter(case)
        stations = {station["id"]: station for station in case["stations"]}
        balance = {
            station["id"]: station["available"] - station["target"]
            for station in case["stations"]
        }
        trucks = sorted(case["trucks"], key=lambda truck: truck["id"])
        positions = {truck["id"]: truck["start_node_id"] for truck in trucks}
        times = dict.fromkeys(positions, 0.0)
        stops: dict[str, list[dict[str, Any]]] = {truck["id"]: [] for truck in trucks}
        for destination_id, delta in sorted(balance.items(), key=lambda entry: (entry[1], entry[0])):
            if delta >= 0:
                break
            destination = stations[destination_id]["node_id"]
            while balance[destination_id] < 0:
                candidates = []
                for source_id, supply in balance.items():
                    if supply <= 0:
                        continue
                    origin = stations[source_id]["node_id"]
                    try:
                        delivery = router.fastest_path(origin, destination)
                    except ValueError:
                        continue
                    for truck in trucks:
                        truck_id = truck["id"]
                        try:
                            approach = router.fastest_path(positions[truck_id], origin)
                        except ValueError:
                            continue
                        finish = times[truck_id] + approach.minutes + delivery.minutes
                        count = min(supply, -balance[destination_id], truck["capacity"])
                        candidates.append(
                            (
                                finish,
                                (approach.distance_km + delivery.distance_km) / count,
                                truck_id,
                                source_id,
                                count,
                            )
                        )
                if not candidates:
                    break
                finish, _, truck_id, source_id, count = min(candidates)
                stops[truck_id].extend(
                    [
                        {"station_id": source_id, "pickup": count},
                        {"station_id": destination_id, "drop": count},
                    ]
                )
                balance[source_id] -= count
                balance[destination_id] += count
                times[truck_id] = finish
                positions[truck_id] = destination
        return {
            "routes": [
                {"truck_id": truck_id, "stops": route}
                for truck_id, route in stops.items()
                if route
            ]
        }

    @staticmethod
    def _jobs(solution: StopSolution) -> AssignedJobs:
        assigned: AssignedJobs = []
        for route in solution["routes"]:
            stops = route["stops"]
            if len(stops) % 2:
                raise ValueError("A v2 transfer route must contain pickup/drop pairs")
            assigned.append(
                (
                    route["truck_id"],
                    [[dict(stop) for stop in stops[index:index + 2]] for index in range(0, len(stops), 2)],
                )
            )
        return assigned

    @staticmethod
    def _solution(assigned: AssignedJobs) -> StopSolution:
        return {
            "routes": [
                {
                    "truck_id": truck_id,
                    "stops": [dict(stop) for job in jobs for stop in job],
                }
                for truck_id, jobs in assigned
                if jobs
            ]
        }

    @staticmethod
    def _better(candidate: dict[str, Any], incumbent: dict[str, Any]) -> bool:
        candidate_complete = bool(candidate["complete"])
        incumbent_complete = bool(incumbent["complete"])
        if candidate_complete != incumbent_complete:
            return candidate_complete
        if not candidate_complete:
            return False
        distance_delta = candidate["distance_km"] - incumbent["distance_km"]
        if distance_delta < -1e-9:
            return True
        if distance_delta > 1e-9:
            return False
        return candidate["makespan_minutes"] < incumbent["makespan_minutes"] - 1e-9

    def optimize(
        self,
        case: dict[str, Any],
        config: SolverConfig,
        evaluate: Evaluation,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Evaluate explicit paths and retain only complete improving candidates."""

        started = time.perf_counter()
        deadline = started + max(0, config.time_budget_ms) / 1000.0
        current = self.construct(case)
        best_solution, best_metrics = evaluate(current)
        if config.max_iterations <= 0 or not best_solution["routes"]:
            return best_solution, best_metrics
        assigned = self._jobs(current)
        randomizer = random.Random(config.random_seed)
        iterations = 0

        # Exhaustive whole-route swaps are cheap and cover complementary start nodes.
        for first in range(len(assigned)):
            for second in range(first + 1, len(assigned)):
                if iterations >= config.max_iterations or time.perf_counter() >= deadline:
                    return best_solution, best_metrics
                candidate = [(truck_id, list(jobs)) for truck_id, jobs in assigned]
                candidate[first] = (candidate[first][0], assigned[second][1])
                candidate[second] = (candidate[second][0], assigned[first][1])
                iterations += 1
                try:
                    solution, metrics = evaluate(self._solution(candidate))
                except (ValueError, KeyError, TypeError):
                    continue
                if self._better(metrics, best_metrics):
                    assigned = candidate
                    best_solution, best_metrics = solution, metrics

        while iterations < config.max_iterations and time.perf_counter() < deadline:
            iterations += 1
            operation = randomizer.choice(("swap", "move", "reverse", "routes", "routes"))
            candidate = [(truck_id, list(jobs)) for truck_id, jobs in assigned]
            if operation == "reverse":
                choices = [index for index, (_, jobs) in enumerate(candidate) if len(jobs) > 1]
                if not choices:
                    continue
                index = randomizer.choice(choices)
                candidate[index][1].reverse()
            elif len(candidate) < 2:
                continue
            elif operation == "routes":
                first, second = randomizer.sample(range(len(candidate)), 2)
                first_jobs, second_jobs = candidate[first][1], candidate[second][1]
                candidate[first] = (candidate[first][0], second_jobs)
                candidate[second] = (candidate[second][0], first_jobs)
            elif operation == "move":
                sources = [index for index, (_, jobs) in enumerate(candidate) if jobs]
                if not sources:
                    continue
                source = randomizer.choice(sources)
                destination = randomizer.choice([index for index in range(len(candidate)) if index != source])
                job = candidate[source][1].pop(randomizer.randrange(len(candidate[source][1])))
                candidate[destination][1].insert(randomizer.randrange(len(candidate[destination][1]) + 1), job)
            else:
                populated = [index for index, (_, jobs) in enumerate(candidate) if jobs]
                if len(populated) < 2:
                    continue
                first, second = randomizer.sample(populated, 2)
                first_job = randomizer.randrange(len(candidate[first][1]))
                second_job = randomizer.randrange(len(candidate[second][1]))
                candidate[first][1][first_job], candidate[second][1][second_job] = (
                    candidate[second][1][second_job],
                    candidate[first][1][first_job],
                )
            try:
                solution, metrics = evaluate(self._solution(candidate))
            except (ValueError, KeyError, TypeError):
                continue
            if self._better(metrics, best_metrics):
                assigned = candidate
                best_solution, best_metrics = solution, metrics
        return best_solution, best_metrics
