"""Revision-aware memoization for repeated shortest-path queries."""

from __future__ import annotations

from ..core import NetworkState, PathResult, Router


class CachedRouter:
    """Cache paths without hiding network-state revisions."""

    def __init__(self, router: Router):
        self.router = router
        self.cache: dict[tuple[str, str, int], PathResult] = {}

    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        key = (origin_place_id, destination_place_id, state.revision)
        if key not in self.cache:
            self.cache[key] = self.router.shortest_path(origin_place_id, destination_place_id, state)
        return self.cache[key]

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        return self.router.build_matrix(place_ids, state)
