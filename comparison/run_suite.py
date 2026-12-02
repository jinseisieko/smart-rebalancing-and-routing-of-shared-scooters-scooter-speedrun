"""Run a reproducible automatic-router comparison over unchanged benchmark cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from scooter_rebalancing.core import SolverConfig

from .benchmark_v2_adapter import BenchmarkV2Adapter, COMPARISON_MODE

METHODS = ("ours_tabu", "third_party_greedy")


def _mean(rows: list[dict[str, Any]], method: str, field: str) -> float | None:
    values = [row["results"][method][field] for row in rows]
    return statistics.fmean(values) if values else None


def _method_summary(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    results = [row["results"][method] for row in rows]
    successful = [item for item in results if item["status"] == "ok"]
    complete = [item for item in successful if item["complete"]]
    runtimes = [item["planning_runtime_ms"] for item in successful]
    return {
        "status_ok": len(successful),
        "complete": len(complete),
        "incomplete": len(successful) - len(complete),
        "errors": len(results) - len(successful),
        "mean_planning_runtime_ms": statistics.fmean(runtimes) if runtimes else None,
        "median_planning_runtime_ms": statistics.median(runtimes) if runtimes else None,
        "total_unmet_target": sum(item["unmet_target"] for item in successful),
        "total_reroutes": sum(item["reroute_count"] for item in successful),
    }


def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate quality only where both evaluators returned complete solutions."""

    paired = [
        row
        for row in cases
        if all(
            row["results"][method]["status"] == "ok"
            and row["results"][method]["complete"]
            for method in METHODS
        )
    ]
    ours_distance = _mean(paired, "ours_tabu", "distance_km")
    baseline_distance = _mean(paired, "third_party_greedy", "distance_km")
    wins = ties = losses = 0
    for row in paired:
        ours = row["results"]["ours_tabu"]["distance_km"]
        baseline = row["results"]["third_party_greedy"]["distance_km"]
        if ours < baseline - 1e-9:
            wins += 1
        elif ours > baseline + 1e-9:
            losses += 1
        else:
            ties += 1

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in paired:
        grouped[row["difficulty"]].append(row)
    groups = {}
    for difficulty, rows in sorted(grouped.items()):
        ours = _mean(rows, "ours_tabu", "distance_km")
        baseline = _mean(rows, "third_party_greedy", "distance_km")
        groups[difficulty] = {
            "paired_complete_cases": len(rows),
            "ours_mean_distance_km": ours,
            "third_party_greedy_mean_distance_km": baseline,
            "ours_mean_makespan_minutes": _mean(rows, "ours_tabu", "makespan_minutes"),
            "third_party_greedy_mean_makespan_minutes": _mean(
                rows, "third_party_greedy", "makespan_minutes"
            ),
        }

    return {
        "total_cases": len(cases),
        "paired_complete_cases": len(paired),
        "methods": {method: _method_summary(cases, method) for method in METHODS},
        "paired_quality": {
            "ours_mean_distance_km": ours_distance,
            "third_party_greedy_mean_distance_km": baseline_distance,
            "mean_distance_delta_km": (
                ours_distance - baseline_distance
                if ours_distance is not None and baseline_distance is not None
                else None
            ),
            "mean_distance_delta_percent": (
                (ours_distance - baseline_distance) / baseline_distance * 100
                if ours_distance is not None and baseline_distance
                else None
            ),
            "ours_mean_makespan_minutes": _mean(paired, "ours_tabu", "makespan_minutes"),
            "third_party_greedy_mean_makespan_minutes": _mean(
                paired, "third_party_greedy", "makespan_minutes"
            ),
            "distance_wins": wins,
            "distance_ties": ties,
            "distance_losses": losses,
        },
        "groups_by_difficulty": groups,
    }


def run_suite(
    adapter: BenchmarkV2Adapter,
    case_paths: list[Path],
    config: SolverConfig,
) -> dict[str, Any]:
    cases = [adapter.compare_case(path, config) for path in case_paths]
    return {
        "schema_version": 1,
        "mode": COMPARISON_MODE,
        "evaluator_sha256": hashlib.sha256(adapter.benchmark_path.read_bytes()).hexdigest(),
        "config": {
            "random_seed": config.random_seed,
            "time_budget_ms": config.time_budget_ms,
            "max_iterations": config.max_iterations,
        },
        "summary": summarize(cases),
        "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--random-seed", type=int, default=42)
    parser.add_argument("--time-budget-ms", type=int, default=250)
    parser.add_argument("--max-iterations", type=int, default=100)
    args = parser.parse_args()
    paths = sorted(args.cases.glob("*.json"))
    if args.limit is not None:
        paths = paths[: args.limit]
    if not paths:
        parser.error("No case JSON files found")
    adapter = BenchmarkV2Adapter(args.cases.parent)
    config = SolverConfig(args.random_seed, args.time_budget_ms, args.max_iterations)
    report = run_suite(adapter, paths, config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    return int(report["summary"]["methods"]["ours_tabu"]["errors"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
