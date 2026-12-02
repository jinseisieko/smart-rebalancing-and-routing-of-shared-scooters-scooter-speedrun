"""Fast multi-trip construction using shared stock and exact route budgets."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from ..core import (
    NetworkState,
    NoPathError,
    PathResult,
    Plan,
    Router,
    Scenario,
    SolverConfig,
    Stop,
    TruckRoute,
)
from ..execution import StationRuntime


@dataclass(frozen=True)
class _Candidate:
    """One independent depot-to-depot relocation or collection trip."""

    source: str
    destination: str | None
    count: int
    distance_km: float
    minutes: float
    gain: float


class ConstructionHeuristic:
    """Build feasible independent trips and allocate them sequentially to trucks."""

    def _path(
        self,
        matrix: dict[tuple[str, str], PathResult],
        origin: str,
        destination: str,
    ) -> PathResult:
        try:
            return matrix[(origin, destination)]
        except KeyError as error:
            raise NoPathError(f"No path from {origin} to {destination}") from error

    def _candidate(
        self,
        scenario: Scenario,
        matrix: dict[tuple[str, str], PathResult],
        truck_id: str,
        source: str,
        destination: str | None,
        count: int,
        distance_used: float,
        minutes_used: float,
    ) -> _Candidate | None:
        if count <= 0:
            return None
        truck = scenario.trucks[truck_id]
        depot = scenario.depot_place_id
        try:
            if destination is None:
                paths = [
                    self._path(matrix, depot, source),
                    self._path(matrix, source, depot),
                ]
                benefit = scenario.weights.uncollected
            else:
                paths = [
                    self._path(matrix, depot, source),
                    self._path(matrix, source, destination),
                    self._path(matrix, destination, depot),
                ]
                benefit = scenario.weights.unmet_target
        except NoPathError:
            return None
        distance = sum(path.distance_km for path in paths)
        travel_minutes = sum(path.travel_minutes for path in paths)
        if distance_used + distance > truck.max_distance_km + 1e-9:
            return None
        service = scenario.service_minutes_per_scooter
        remaining_minutes = truck.shift_minutes - minutes_used - travel_minutes
        if service > 0:
            count = min(count, max(0, math.floor((remaining_minutes + 1e-9) / (2 * service))))
        if count <= 0 or remaining_minutes < -1e-9:
            return None
        minutes = travel_minutes + 2 * count * service
        if minutes_used + minutes > truck.shift_minutes + 1e-9:
            return None
        gain = count * benefit - distance * scenario.weights.distance_km
        return _Candidate(source, destination, count, distance, minutes, gain)

    def construct(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
        deadline: float,
        priority: str = "score",
    ) -> Plan:
        """Return empty, partial, or multi-trip routes without changing the scenario."""

        if priority not in {"score", "distance"}:
            raise ValueError("Construction priority must be 'score' or 'distance'")
        if not scenario.trucks or not scenario.stations:
            return Plan(routes=[])
        place_ids = list(scenario.places)
        matrix = router.build_matrix(place_ids, network_state)
        stock = {
            station_id: StationRuntime(station.available, station.low_battery)
            for station_id, station in scenario.stations.items()
        }
        routes: list[TruckRoute] = []
        for truck_id, truck in scenario.trucks.items():
            if time.perf_counter() >= deadline:
                break
            stops: list[Stop] = []
            distance_used = 0.0
            minutes_used = 0.0
            while time.perf_counter() < deadline:
                best: _Candidate | None = None
                best_key = None
                for source_id, source in stock.items():
                    surplus = max(
                        0,
                        source.available - scenario.stations[source_id].target,
                    )
                    collection_left = max(
                        0,
                        scenario.stations[source_id].collection_required - source.collected,
                    )
                    if collection_left:
                        candidate = self._candidate(
                            scenario,
                            matrix,
                            truck_id,
                            source_id,
                            None,
                            min(collection_left, source.low_battery, truck.capacity),
                            distance_used,
                            minutes_used,
                        )
                        if candidate is not None and candidate.gain > 0:
                            if priority == "distance":
                                key = (
                                    candidate.distance_km / candidate.count,
                                    candidate.source,
                                    "",
                                    candidate.count,
                                    candidate.distance_km,
                                    "collect",
                                )
                                better = best_key is None or key < best_key
                            else:
                                key = (
                                    candidate.gain / max(candidate.distance_km, 0.001),
                                    candidate.gain,
                                    -candidate.distance_km,
                                    candidate.source,
                                    "",
                                )
                                better = best_key is None or key > best_key
                            if better:
                                best, best_key = candidate, key
                    if not surplus:
                        continue
                    for destination_id, destination in stock.items():
                        deficit = max(
                            0,
                            scenario.stations[destination_id].target - destination.available,
                        )
                        if not deficit:
                            continue
                        candidate = self._candidate(
                            scenario,
                            matrix,
                            truck_id,
                            source_id,
                            destination_id,
                            min(surplus, deficit, truck.capacity),
                            distance_used,
                            minutes_used,
                        )
                        if candidate is None or candidate.gain <= 0:
                            continue
                        if priority == "distance":
                            key = (
                                candidate.distance_km / candidate.count,
                                candidate.source,
                                candidate.destination or "",
                                candidate.count,
                                candidate.distance_km,
                                "move",
                            )
                            better = best_key is None or key < best_key
                        else:
                            key = (
                                candidate.gain / max(candidate.distance_km, 0.001),
                                candidate.gain,
                                -candidate.distance_km,
                                candidate.source,
                                candidate.destination or "",
                            )
                            better = best_key is None or key > best_key
                        if better:
                            best, best_key = candidate, key
                if best is None:
                    break
                source = stock[best.source]
                if best.destination is None:
                    stops.append(Stop(best.source, collect=best.count))
                    source.low_battery -= best.count
                    source.collected += best.count
                else:
                    stops.extend(
                        [
                            Stop(best.source, pickup=best.count),
                            Stop(best.destination, drop=best.count),
                        ]
                    )
                    source.available -= best.count
                    stock[best.destination].available += best.count
                stops.append(Stop(scenario.depot_place_id))
                distance_used += best.distance_km
                minutes_used += best.minutes
            if stops:
                routes.append(TruckRoute(truck_id=truck_id, stops=stops))
        return Plan(routes=routes)
