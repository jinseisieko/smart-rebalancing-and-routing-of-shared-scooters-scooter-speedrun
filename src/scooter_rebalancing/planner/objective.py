"""Objective evaluation shared by construction and local search."""

from __future__ import annotations

from dataclasses import dataclass

from ..core import Scenario
from ..execution import ExecutionResult
from ..metrics import Metrics, calculate_metrics


@dataclass(frozen=True)
class Objective:
    """Use benchmark score first and makespan only as a deterministic tie-breaker."""

    scenario: Scenario

    def metrics(self, result: ExecutionResult) -> Metrics:
        if not result.feasible:
            raise ValueError("An infeasible execution has no objective value")
        return calculate_metrics(self.scenario, result)

    def value(self, metrics: Metrics) -> float:
        return metrics.score + metrics.makespan_minutes * 1e-7
