"""Directed fastest-path routing for benchmark v2 weighted graphs."""

from __future__ import annotations

import heapq
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WeightedPath:
    """A directed path and its travel measurements."""

    edge_ids: tuple[str, ...]
    minutes: float
    distance_km: float
    arrival_minute: float


class WeightedGraphRouter:
    """Find static and closure-aware time-dependent minimum-time paths."""

    def __init__(self, case: dict[str, Any]) -> None:
        self.period = case["period"]
        self.edges = {edge["id"]: edge for edge in case["edges"]}
        self.outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in case["edges"]:
            self.outgoing[edge["from"]].append(edge)
        self.events = sorted(
            (
                (float(event["at_minute"]), frozenset(event["edge_ids"]))
                for event in case["events"]
            ),
            key=lambda event: event[0],
        )
        self._static_cache: dict[tuple[str, str], WeightedPath] = {}

    def _reconstruct(
        self,
        source: str,
        target: str,
        parent: dict[str, dict[str, Any]],
        arrival: float,
        distance: float,
        departure: float = 0.0,
    ) -> WeightedPath:
        edge_ids: list[str] = []
        node = target
        while node != source:
            edge = parent[node]
            edge_ids.append(edge["id"])
            node = edge["from"]
        edge_ids.reverse()
        return WeightedPath(
            edge_ids=tuple(edge_ids),
            minutes=arrival - departure,
            distance_km=distance,
            arrival_minute=arrival,
        )

    def fastest_path(self, source: str, target: str) -> WeightedPath:
        """Return the fastest path without closures, with distance tie-breaking."""

        key = (source, target)
        cached = self._static_cache.get(key)
        if cached is not None:
            return cached
        queue: list[tuple[float, float, str]] = [(0.0, 0.0, source)]
        best = {source: (0.0, 0.0)}
        parent: dict[str, dict[str, Any]] = {}
        while queue:
            minutes, distance, node = heapq.heappop(queue)
            if (minutes, distance) != best[node]:
                continue
            if node == target:
                result = self._reconstruct(source, target, parent, minutes, distance)
                self._static_cache[key] = result
                return result
            for edge in self.outgoing.get(node, []):
                following = edge["to"]
                cost = (
                    minutes + edge["travel_minutes"][self.period],
                    distance + edge["distance_km"],
                )
                if cost < best.get(following, (math.inf, math.inf)):
                    best[following] = cost
                    parent[following] = edge
                    heapq.heappush(queue, (*cost, following))
        raise ValueError(f"No path from {source} to {target}")

    def _closed_edges(self, minute: float) -> frozenset[str]:
        closed: frozenset[str] = frozenset()
        for at_minute, edge_ids in self.events:
            if at_minute > minute + 1e-9:
                break
            closed = closed.union(edge_ids)
        return closed

    def path_at(self, source: str, target: str, departure: float) -> WeightedPath:
        """Return an earliest-arrival path whose edges are open at entry time."""

        queue: list[tuple[float, float, str]] = [(departure, 0.0, source)]
        best = {source: (departure, 0.0)}
        parent: dict[str, dict[str, Any]] = {}
        while queue:
            arrival, distance, node = heapq.heappop(queue)
            if (arrival, distance) != best[node]:
                continue
            if node == target:
                return self._reconstruct(
                    source,
                    target,
                    parent,
                    arrival,
                    distance,
                    departure,
                )
            closed = self._closed_edges(arrival)
            for edge in self.outgoing.get(node, []):
                if edge["id"] in closed:
                    continue
                following = edge["to"]
                cost = (
                    arrival + edge["travel_minutes"][self.period],
                    distance + edge["distance_km"],
                )
                if cost < best.get(following, (math.inf, math.inf)):
                    best[following] = cost
                    parent[following] = edge
                    heapq.heappush(queue, (*cost, following))
        raise ValueError(f"No open path from {source} to {target} at {departure:g}")
