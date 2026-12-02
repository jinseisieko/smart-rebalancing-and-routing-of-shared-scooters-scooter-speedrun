"""Demand, surplus, and mandatory-collection task calculation."""

from __future__ import annotations

from dataclasses import dataclass

from ..core import Scenario


@dataclass(frozen=True)
class StationTasks:
    """Current positive task quantities for one station."""

    surplus: int
    deficit: int
    collection: int


class TaskBuilder:
    """Translate station specifications into planner task quantities."""

    def build(self, scenario: Scenario) -> dict[str, StationTasks]:
        return {
            station_id: StationTasks(
                surplus=max(0, station.available - station.target),
                deficit=max(0, station.target - station.available),
                collection=station.collection_required,
            )
            for station_id, station in scenario.stations.items()
        }
