"""Interfaces that keep implementations replaceable."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from .models import (
    LoadedScenario,
    NetworkState,
    PathResult,
    Plan,
    Scenario,
    SolverConfig,
)


class ScenarioLoader(Protocol):
    def load(self, path: Path) -> LoadedScenario:
        """Load one external scenario without changing its source."""


class Router(Protocol):
    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        """Return the minimum-time feasible path."""

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        """Build the reachable subset of a place-to-place path matrix."""


class Planner(Protocol):
    def plan(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
    ) -> Plan:
        """Return the best feasible plan found within the budget."""
