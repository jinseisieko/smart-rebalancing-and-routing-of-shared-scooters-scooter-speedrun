"""A* routing over a weighted graph with traffic and road closures."""

from __future__ import annotations

import heapq
import math
from collections import defaultdict

from ..core import (
    NetworkState,
    NoPathError,
    PathResult,
    Place,
    RoadEdge,
    RoadNetwork,
)


class GraphRouter:
    """Find minimum-time paths without crossing blocked edges."""

    def __init__(self, places: dict[str, Place], network: RoadNetwork):
        self.places = places
        self.network = network
        self.adjacency: dict[str, list[tuple[str, RoadEdge]]] = defaultdict(list)
        for edge in network.edges.values():
            self.adjacency[edge.from_node].append((edge.to_node, edge))
            if edge.bidirectional:
                self.adjacency[edge.to_node].append((edge.from_node, edge))

    def _multiplier(self, edge: RoadEdge, state: NetworkState) -> float:
        period = edge.period_multipliers.get(state.period, 1.0)
        live = state.traffic_multipliers.get(edge.id, 1.0)
        multiplier = period * live
        if multiplier <= 0:
            raise ValueError(f"Edge {edge.id} has a non-positive travel-time multiplier")
        return multiplier

    def _travel_minutes(self, edge: RoadEdge, state: NetworkState) -> float:
        return edge.base_travel_minutes * self._multiplier(edge, state)

    def _node_for_place(self, place_id: str) -> str:
        place = self.places[place_id]
        if place.node_id is None or place.node_id not in self.network.nodes:
            raise NoPathError(f"Place {place_id} is not attached to the road graph")
        return place.node_id

    def _max_speed_kmh(self, state: NetworkState) -> float:
        speeds = []
        for edge in self.network.edges.values():
            if edge.id in state.blocked_edges:
                continue
            first = self.network.nodes[edge.from_node]
            second = self.network.nodes[edge.to_node]
            coordinate_km = math.hypot(first.x_km - second.x_km, first.y_km - second.y_km)
            if coordinate_km <= 0:
                continue
            # Coordinate speed keeps the heuristic admissible even when declared
            # edge lengths are shorter than straight-line node distances.
            speeds.append(coordinate_km / self._travel_minutes(edge, state) * 60.0)
        return max(speeds, default=0.0)

    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        origin = self._node_for_place(origin_place_id)
        destination = self._node_for_place(destination_place_id)
        if origin == destination:
            return PathResult(
                origin_place_id=origin_place_id,
                destination_place_id=destination_place_id,
                place_ids=[origin],
                edge_ids=[],
                distance_km=0.0,
                travel_minutes=0.0,
                network_revision=state.revision,
            )

        max_speed = self._max_speed_kmh(state)

        def heuristic(node_id: str) -> float:
            if max_speed <= 0:
                return 0.0
            node = self.network.nodes[node_id]
            target = self.network.nodes[destination]
            kilometres = math.hypot(node.x_km - target.x_km, node.y_km - target.y_km)
            return kilometres / max_speed * 60.0

        queue: list[tuple[float, float, str]] = [(heuristic(origin), 0.0, origin)]
        best_minutes = {origin: 0.0}
        previous: dict[str, tuple[str, str]] = {}
        visited: set[str] = set()

        while queue:
            _, current_minutes, current = heapq.heappop(queue)
            if current in visited:
                continue
            if current_minutes > best_minutes.get(current, math.inf) + 1e-12:
                continue
            if current == destination:
                break
            visited.add(current)
            for neighbor, edge in self.adjacency.get(current, []):
                if edge.id in state.blocked_edges:
                    continue
                candidate = current_minutes + self._travel_minutes(edge, state)
                if candidate + 1e-12 < best_minutes.get(neighbor, math.inf):
                    best_minutes[neighbor] = candidate
                    previous[neighbor] = (current, edge.id)
                    heapq.heappush(
                        queue,
                        (candidate + heuristic(neighbor), candidate, neighbor),
                    )

        if destination not in best_minutes:
            raise NoPathError(f"No path from {origin_place_id} to {destination_place_id}")

        node_ids = [destination]
        edge_ids: list[str] = []
        cursor = destination
        while cursor != origin:
            parent, edge_id = previous[cursor]
            edge_ids.append(edge_id)
            node_ids.append(parent)
            cursor = parent
        node_ids.reverse()
        edge_ids.reverse()

        # Declared edge lengths can differ from straight-line coordinate distances.
        distance = sum(self.network.edges[edge_id].distance_km for edge_id in edge_ids)
        return PathResult(
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            place_ids=node_ids,
            edge_ids=edge_ids,
            distance_km=distance,
            travel_minutes=best_minutes[destination],
            network_revision=state.revision,
        )

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        matrix: dict[tuple[str, str], PathResult] = {}
        for origin in place_ids:
            for destination in place_ids:
                try:
                    matrix[(origin, destination)] = self.shortest_path(origin, destination, state)
                except NoPathError:
                    continue
        return matrix
