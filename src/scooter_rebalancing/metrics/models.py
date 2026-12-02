"""Quality measurements derived from an execution result."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Metrics:
    """Benchmark quality plus the makespan required by the hackathon brief."""

    unmet_target: int
    uncollected: int
    target_coverage: float
    collection_coverage: float
    total_distance_km: float
    total_vehicle_minutes: float
    makespan_minutes: float
    score: float
    runtime_ms: float = 0.0

    def to_dict(self) -> dict[str, float | int]:
        return asdict(self)
