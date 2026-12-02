"""Run our planner and the unmodified external evaluator over benchmark cases."""

from __future__ import annotations

import csv
import importlib.util
import json
import os
import time
from dataclasses import asdict
from pathlib import Path
from types import ModuleType
from typing import Any

from ...core import NetworkState, Planner, SolverConfig
from ...execution import execute_plan
from ...metrics import calculate_metrics
from ...routing import EuclideanRouter
from ..input import BenchmarkLoader
from .export import export_solution
from .models import CaseRunResult, SuiteResult

CSV_FIELDS = [
    "case_id",
    "difficulty",
    "period",
    "method",
    "status",
    "unmet_target",
    "uncollected",
    "target_coverage",
    "collection_coverage",
    "distance_km",
    "vehicle_minutes",
    "makespan_minutes",
    "score",
    "runtime_ms",
    "error",
]


def _load_evaluator(path: Path) -> ModuleType:
    """Load the supplied evaluator in isolation and never edit its source."""

    if not path.is_file():
        raise FileNotFoundError(f"External evaluator not found: {path}")
    specification = importlib.util.spec_from_file_location("scooter_external_benchmark", path)
    if specification is None or specification.loader is None:
        raise ImportError(f"Cannot import external evaluator: {path}")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def _default_evaluator_path() -> Path:
    return Path(os.environ.get("SCOOTER_BENCHMARK_PY", "benchmark.py"))


def _metric_row(metrics: dict[str, Any]) -> dict[str, Any]:
    row = {key: value for key, value in metrics.items() if key != "routes"}
    row["makespan_minutes"] = max(
        (route["minutes"] for route in metrics.get("routes", [])),
        default=0.0,
    )
    return row


class BenchmarkRunner:
    """Reusable evaluator binding and solver configuration."""

    def __init__(
        self,
        planner: Planner,
        evaluator_path: Path | None = None,
        config: SolverConfig | None = None,
    ) -> None:
        self.planner = planner
        self.evaluator_path = evaluator_path or _default_evaluator_path()
        self.config = config or SolverConfig()
        self.evaluator = _load_evaluator(self.evaluator_path)

    def run_case(self, case_path: Path) -> CaseRunResult:
        """Solve and independently evaluate one case."""

        started = time.perf_counter()
        case_id = case_path.stem
        difficulty = "unknown"
        period = "unknown"
        try:
            loaded = BenchmarkLoader().load(case_path)
            case = loaded.raw_source
            assert case is not None
            case_id = case["id"]
            difficulty = case.get("difficulty", "unknown")
            period = case["period"]
            scenario = loaded.scenario
            router = EuclideanRouter(scenario.places, case["speed_kmh"])
            network_state = NetworkState(period=scenario.period)
            plan = self.planner.plan(scenario, router, network_state, self.config)
            solution = export_solution(plan)
            internal = execute_plan(scenario, plan, router, network_state)
            if not internal.feasible:
                raise ValueError("; ".join(internal.violations))
            external_metrics = self.evaluator.evaluate(case, solution)
            internal_metrics = calculate_metrics(
                scenario,
                internal,
                (time.perf_counter() - started) * 1000,
            )
            if abs(internal_metrics.score - external_metrics["score"]) > 1e-7:
                raise ValueError("Internal and external scores disagree")
            metrics = _metric_row(external_metrics)
            metrics["makespan_minutes"] = internal_metrics.makespan_minutes
            exported_stops = {
                route["truck_id"]: route["stops"] for route in solution["routes"]
            }
            route_sheet = {
                "case_id": case_id,
                "difficulty": difficulty,
                "period": period,
                "status": "ok",
                "solution": solution,
                "metrics": metrics,
                "routes": [
                    {
                        "truck_id": route.truck_id,
                        "stops": exported_stops[route.truck_id],
                        "distance_km": route.distance_km,
                        "minutes": route.minutes,
                        "paths": [asdict(path) for path in route.paths],
                    }
                    for route in internal.state.completed_routes
                ],
            }
            return CaseRunResult(
                case_id=case_id,
                difficulty=difficulty,
                period=period,
                status="ok",
                solution=solution,
                metrics=metrics,
                runtime_ms=(time.perf_counter() - started) * 1000,
                route_sheet=route_sheet,
            )
        except (ValueError, KeyError, TypeError, OSError, ImportError) as error:
            return CaseRunResult(
                case_id=case_id,
                difficulty=difficulty,
                period=period,
                status="error",
                solution={"routes": []},
                runtime_ms=(time.perf_counter() - started) * 1000,
                error=str(error),
            )

    def _baseline(self, case: dict[str, Any], method: str) -> dict[str, Any]:
        solution = {"routes": []} if method == "no_op" else self.evaluator.greedy(case)
        return self.evaluator.evaluate(case, solution)

    def run_suite(self, cases_dir: Path, output_dir: Path) -> SuiteResult:
        """Compare ours, greedy, and no-op; write CSV, solutions, and summary JSON."""

        started = time.perf_counter()
        paths = sorted(cases_dir.glob("*.json"))
        if not paths:
            raise ValueError(f"No case JSON files in {cases_dir}")
        output_dir.mkdir(parents=True, exist_ok=True)
        solutions_dir = output_dir / "solutions"
        solutions_dir.mkdir(exist_ok=True)
        route_sheets_dir = output_dir / "route_sheets"
        route_sheets_dir.mkdir(exist_ok=True)
        suite = SuiteResult()
        for path in paths:
            ours = self.run_case(path)
            case = json.loads(path.read_text(encoding="utf-8-sig"))
            if ours.status == "ok" and ours.metrics is not None:
                row = {
                    "case_id": ours.case_id,
                    "difficulty": ours.difficulty,
                    "period": ours.period,
                    "method": "ours",
                    "status": "ok",
                    **ours.metrics,
                    "runtime_ms": ours.runtime_ms,
                    "error": "",
                }
                suite.rows.append(row)
                (solutions_dir / f"{ours.case_id}.ours.json").write_text(
                    json.dumps(ours.solution, indent=2) + "\n",
                    encoding="utf-8",
                )
                assert ours.route_sheet is not None
                (route_sheets_dir / f"{ours.case_id}.route-sheet.json").write_text(
                    json.dumps(ours.route_sheet, indent=2) + "\n",
                    encoding="utf-8",
                )
            else:
                suite.rows.append(
                    {
                        "case_id": ours.case_id,
                        "difficulty": ours.difficulty,
                        "period": ours.period,
                        "method": "ours",
                        "status": "error",
                        "runtime_ms": ours.runtime_ms,
                        "error": ours.error or "Unknown error",
                    }
                )
                suite.failures.append({"case_id": ours.case_id, "error": ours.error or "Unknown error"})
            for method in ("greedy", "no_op"):
                baseline_started = time.perf_counter()
                try:
                    metrics = _metric_row(self._baseline(case, method))
                    suite.rows.append(
                        {
                            "case_id": case["id"],
                            "difficulty": case.get("difficulty", "unknown"),
                            "period": case["period"],
                            "method": method,
                            "status": "ok",
                            **metrics,
                            "runtime_ms": (time.perf_counter() - baseline_started) * 1000,
                            "error": "",
                        }
                    )
                except (ValueError, KeyError, TypeError) as error:
                    suite.rows.append(
                        {
                            "case_id": case["id"],
                            "difficulty": case.get("difficulty", "unknown"),
                            "period": case["period"],
                            "method": method,
                            "status": "error",
                            "runtime_ms": (time.perf_counter() - baseline_started) * 1000,
                            "error": str(error),
                        }
                    )
        self._write_csv(output_dir / "results.csv", suite.rows)
        suite.groups = self._groups(suite.rows)
        suite.runtime_ms = (time.perf_counter() - started) * 1000
        summary = suite.to_dict()
        summary["cases"] = len(paths)
        summary["route_sheets"] = len(list(route_sheets_dir.glob("*.route-sheet.json")))
        summary["corpus_version"] = 1
        summary["evaluator"] = str(self.evaluator_path)
        summary["solver_config"] = {
            "random_seed": self.config.random_seed,
            "time_budget_ms": self.config.time_budget_ms,
            "max_iterations": self.config.max_iterations,
        }
        (output_dir / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n",
            encoding="utf-8",
        )
        return suite

    @staticmethod
    def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    @staticmethod
    def _groups(rows: list[dict[str, Any]]) -> dict[str, Any]:
        groups: dict[str, Any] = {}
        for row in rows:
            if row["status"] != "ok":
                continue
            key = f"{row['difficulty']}|{row['period']}"
            method = groups.setdefault(key, {}).setdefault(
                row["method"],
                {"runs": 0, "score": 0.0, "distance_km": 0.0, "unmet_target": 0, "uncollected": 0},
            )
            method["runs"] += 1
            for field in ("score", "distance_km", "unmet_target", "uncollected"):
                method[field] += row[field]
        for methods in groups.values():
            for method, values in methods.items():
                runs = values["runs"]
                for field in ("score", "distance_km", "unmet_target", "uncollected"):
                    values[f"average_{field}"] = values.pop(field) / runs
        return groups


def run_case(
    case_path: Path,
    planner: Planner,
    evaluator_path: Path | None = None,
    config: SolverConfig | None = None,
) -> CaseRunResult:
    return BenchmarkRunner(planner, evaluator_path, config).run_case(case_path)


def run_suite(
    cases_dir: Path,
    planner: Planner,
    output_dir: Path = Path("results/benchmark"),
    evaluator_path: Path | None = None,
    config: SolverConfig | None = None,
) -> SuiteResult:
    return BenchmarkRunner(planner, evaluator_path, config).run_suite(cases_dir, output_dir)
