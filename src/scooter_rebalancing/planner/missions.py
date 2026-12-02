"""Independent transport-mission construction with regret-2 source selection."""

from __future__ import annotations

from dataclasses import dataclass

from ..core import NetworkState, PathResult, Plan, Router, Scenario, Stop, TruckRoute


@dataclass(frozen=True)
class Mission:
    """A conserved charged-scooter transfer or low-battery collection."""

    id: int
    source: str
    destination: str | None
    quantity: int

    @property
    def is_collection(self) -> bool:
        return self.destination is None

    def trip(self, depot: str) -> list[Stop]:
        if self.destination is None:
            return [Stop(self.source, collect=self.quantity), Stop(depot)]
        return [
            Stop(self.source, pickup=self.quantity),
            Stop(self.destination, drop=self.quantity),
            Stop(depot),
        ]


class MissionBuilder:
    """Allocate surpluses to deficits before assigning any work to trucks."""

    def _distance(
        self,
        matrix: dict[tuple[str, str], PathResult],
        origin: str,
        destination: str,
    ) -> float | None:
        path = matrix.get((origin, destination))
        return path.distance_km if path is not None else None

    def _trip_distance(
        self,
        matrix: dict[tuple[str, str], PathResult],
        depot: str,
        source: str,
        destination: str,
    ) -> float | None:
        legs = (
            self._distance(matrix, depot, source),
            self._distance(matrix, source, destination),
            self._distance(matrix, destination, depot),
        )
        if any(value is None for value in legs):
            return None
        return sum(value for value in legs if value is not None)

    def build(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
    ) -> list[Mission]:
        if not scenario.trucks or not scenario.stations:
            return []
        matrix = router.build_matrix(list(scenario.places), network_state)
        surplus = {
            station_id: max(0, station.available - station.target)
            for station_id, station in scenario.stations.items()
        }
        deficit = {
            station_id: max(0, station.target - station.available)
            for station_id, station in scenario.stations.items()
        }
        largest_capacity = max(truck.capacity for truck in scenario.trucks.values())
        depot = scenario.depot_place_id
        missions: list[Mission] = []

        while True:
            choices = []
            for destination_id, needed in deficit.items():
                if needed <= 0:
                    continue
                source_costs = []
                for source_id, available in surplus.items():
                    if available <= 0:
                        continue
                    quantity = min(available, needed, largest_capacity)
                    distance = self._trip_distance(matrix, depot, source_id, destination_id)
                    if distance is None or quantity <= 0:
                        continue
                    source_costs.append((distance / quantity, source_id, quantity))
                if not source_costs:
                    continue
                source_costs.sort()
                best_cost, source_id, quantity = source_costs[0]
                if len(source_costs) > 1:
                    regret = source_costs[1][0] - best_cost
                else:
                    regret = 1_000_000.0 + best_cost
                choices.append((regret, -best_cost, needed, destination_id, source_id, quantity))
            if not choices:
                break
            _, _, _, destination_id, source_id, quantity = max(choices)
            missions.append(Mission(len(missions), source_id, destination_id, quantity))
            surplus[source_id] -= quantity
            deficit[destination_id] -= quantity

        for station_id, station in scenario.stations.items():
            remaining = min(station.low_battery, station.collection_required)
            while remaining > 0:
                quantity = min(remaining, largest_capacity)
                missions.append(Mission(len(missions), station_id, None, quantity))
                remaining -= quantity
        return missions


def routes_to_plan(scenario: Scenario, routes: dict[str, list[list[Stop]]]) -> Plan:
    """Convert mutable trip lists into the immutable-route domain contract."""

    return Plan(
        routes=[
            TruckRoute(
                truck_id=truck_id,
                stops=[stop for trip in routes[truck_id] for stop in trip],
            )
            for truck_id in scenario.trucks
            if routes[truck_id]
        ]
    )
