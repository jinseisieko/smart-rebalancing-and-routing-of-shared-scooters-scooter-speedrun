"""Straight-line routing for the shared benchmark model."""

from __future__ import annotations

import math

from ..core import NetworkState, PathResult, Place


class EuclideanRouter:
    """Compute direct paths using kilometres and a constant fleet speed."""

    def __init__(self, places: dict[str, Place], speed_kmh: float = 30.0):
        if speed_kmh <= 0:
            raise ValueError("speed_kmh must be positive")
        self.places = places
        self.speed_kmh = speed_kmh

    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        origin = self.places[origin_place_id]
        destination = self.places[destination_place_id]
        distance = math.hypot(origin.x_km - destination.x_km, origin.y_km - destination.y_km)
        return PathResult(
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            place_ids=[origin_place_id, destination_place_id],
            edge_ids=[],
            distance_km=distance,
            travel_minutes=distance / self.speed_kmh * 60.0,
            network_revision=state.revision,
        )

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        return {
            (origin, destination): self.shortest_path(origin, destination, state)
            for origin in place_ids
            for destination in place_ids
        }
