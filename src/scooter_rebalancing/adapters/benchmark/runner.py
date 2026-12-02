"""Run the v2 planner through explicit paths and the unmodified evaluator."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import time
from pathlib import Path
from types import ModuleType
from typing import Any

from ...core import SolverConfig
from ...planner import GraphV2Planner
from ...routing import WeightedGraphRouter
from .export import export_v2_solution
from .models import CaseRunResult, SuiteResult

CSV_FIELDS = [
    "case_id",
    "difficulty",
    "period",
    "method",
    "status",
    "complete",
    "unmet_target",
    "target_coverage",
    "distance_km",
    "vehicle_minutes",
    "makespan_minutes",
    "reroute_count",
    "runtime_ms",
    "error",
]


def _load_evaluator(path: Path) -> ModuleType:
    """Load the supplied evaluator in isolation and never edit its source."""

    if not path.is_file():
        raise FileNotFoundError(f"External evaluator not found: {path}")
    specification = importlib.util.spec_from_file_location("scooter_external_benchmark_v2", path)
    if specification is None or specification.loader is None:
        raise ImportError(f"Cannot import external evaluator: {path}")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def _default_evaluator_path() -> Path:
    return Path(os.environ.get("SCOOTER_BENCHMARK_PY", "benchmark.py"))


def _metric_row(metrics: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in metrics.items()
        if key not in {"routes", "final_stock"}
    }


class BenchmarkRunner:
    """Reusable benchmark v2 evaluator binding and solver configuration."""

    def __init__(
        self,
        planner: GraphV2Planner,
        evaluator_path: Path | None = None,
        config: SolverConfig | None = None,
    ) -> None:
        self.planner = planner
        self.evaluator_path = evaluator_path or _default_evaluator_path()
        self.config = config or SolverConfig()
        self.evaluator = _load_evaluator(self.evaluator_path)

    def run_case(self, case_path: Path) -> CaseRunResult:
        """Solve one weighted-graph case and evaluate its explicit actual paths."""

        started = time.perf_counter()
        case_id = case_path.stem
        difficulty = "unknown"
        period = "unknown"
        try:
            case = json.loads(case_path.read_text(encoding="utf-8-sig"))
            self.evaluator.validate_case(case)
            case_id = case["id"]
            difficulty = case["difficulty"]
            period = case["period"]
            router = WeightedGraphRouter(case)

            def evaluate(stop_solution: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
                solution = export_v2_solution(case, stop_solution, router)
                return solution, self.evaluator.evaluate(case, solution)

            solution, external_metrics = self.planner.optimize(case, self.config, evaluate)
            metrics = _metric_row(external_metrics)
            route_sheet = {
                "case_id": case_id,
                "difficulty": difficulty,
                "period": period,
                "status": "ok",
                "routing_mode": "explicit_edge_ids",
                "solution": solution,
                "metrics": metrics,
                "routes": external_metrics["routes"],
                "final_stock": external_metrics["final_stock"],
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
        if method == "no_op":
            return self.evaluator.evaluate(case, {"routes": []})
        stop_solution = self.evaluator.greedy(case)
        solution = export_v2_solution(case, stop_solution, WeightedGraphRouter(case))
        return self.evaluator.evaluate(case, solution)

    @staticmethod
    def _comparison(rows: list[dict[str, Any]]) -> dict[str, int]:
        indexed = {
            (row["case_id"], row["method"]): row
            for row in rows
            if row["status"] == "ok" and row["method"] in {"ours", "greedy"}
        }
        result = {
            "better": 0,
            "tie": 0,
            "worse": 0,
            "incomplete_ours": 0,
            "incomplete_greedy": 0,
        }
        for case_id in {key[0] for key in indexed}:
            ours = indexed.get((case_id, "ours"))
            greedy = indexed.get((case_id, "greedy"))
            if ours is None or greedy is None:
                continue
            if not ours["complete"]:
                result["incomplete_ours"] += 1
            if not greedy["complete"]:
                result["incomplete_greedy"] += 1
            if not ours["complete"] or not greedy["complete"]:
                continue
            difference = ours["distance_km"] - greedy["distance_km"]
            if difference < -1e-9:
                result["better"] += 1
            elif difference > 1e-9:
                result["worse"] += 1
            else:
                result["tie"] += 1
        return result

    def _manifest_summary(self, cases_dir: Path, paths: list[Path]) -> dict[str, Any]:
        manifest_path = cases_dir.parent / "manifest.json"
        if not manifest_path.is_file():
            return {}
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if manifest["version"] != 2 or manifest["total_cases"] != len(paths):
            raise ValueError("Benchmark v2 manifest does not match the selected cases")
        expected = {entry["file"]: entry["sha256"] for entry in manifest["cases"]}
        actual = {f"cases/{path.name}": path for path in paths}
        if set(actual) != set(expected):
            raise ValueError("Benchmark v2 manifest case list mismatch")
        for name, path in actual.items():
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected[name]:
                raise ValueError(f"Benchmark v2 checksum mismatch: {path.name}")
        return {
            "manifest_verified": True,
            "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        }

    def run_suite(self, cases_dir: Path, output_dir: Path) -> SuiteResult:
        """Compare complete explicit-path solutions and save reproducible artifacts."""

        started = time.perf_counter()
        paths = sorted(cases_dir.glob("*.json"))
        if not paths:
            raise ValueError(f"No case JSON files in {cases_dir}")
        manifest_summary = self._manifest_summary(cases_dir, paths)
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
                suite.rows.append(
                    {
                        "case_id": ours.case_id,
                        "difficulty": ours.difficulty,
                        "period": ours.period,
                        "method": "ours",
                        "status": "ok",
                        **ours.metrics,
                        "runtime_ms": ours.runtime_ms,
                        "error": "",
                    }
                )
                (solutions_dir / f"{ours.case_id}.ours.json").write_text(
                    json.dumps(ours.solution, indent=2) + "\n",
                    encoding="utf-8",
                )
                if ours.route_sheet is None:
                    raise ValueError(f"Missing route sheet for {ours.case_id}")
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
                            "difficulty": case["difficulty"],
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
                            "difficulty": case["difficulty"],
                            "period": case["period"],
                            "method": method,
                            "status": "error",
                            "runtime_ms": (time.perf_counter() - baseline_started) * 1000,
                            "error": str(error),
                        }
                    )
                    suite.failures.append({"case_id": case["id"], "method": method, "error": str(error)})
        self._write_csv(output_dir / "results.csv", suite.rows)
        suite.groups = self._groups(suite.rows)
        suite.runtime_ms = (time.perf_counter() - started) * 1000
        summary = suite.to_dict()
        summary.update(manifest_summary)
        summary["cases"] = len(paths)
        summary["solutions"] = len(list(solutions_dir.glob("*.ours.json")))
        summary["route_sheets"] = len(list(route_sheets_dir.glob("*.route-sheet.json")))
        summary["complete_solutions"] = sum(
            row["method"] == "ours" and row["status"] == "ok" and bool(row.get("complete"))
            for row in suite.rows
        )
        summary["ours_vs_greedy"] = self._comparison(suite.rows)
        summary["corpus_version"] = 2
        summary["routing_mode"] = "explicit_edge_ids"
        summary["evaluator"] = str(self.evaluator_path)
        summary["evaluator_sha256"] = hashlib.sha256(self.evaluator_path.read_bytes()).hexdigest()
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
        metric_fields = ("distance_km", "makespan_minutes", "vehicle_minutes", "reroute_count")
        for row in rows:
            if row["status"] != "ok":
                continue
            key = f"{row['difficulty']}|{row['period']}"
            method = groups.setdefault(key, {}).setdefault(
                row["method"],
                {
                    "runs": 0,
                    "complete_runs": 0,
                    "unmet_target": 0,
                    **{field: 0.0 for field in metric_fields},
                },
            )
            method["runs"] += 1
            method["unmet_target"] += row["unmet_target"]
            if not row["complete"]:
                continue
            method["complete_runs"] += 1
            for field in metric_fields:
                method[field] += row[field]
        for methods in groups.values():
            for method, values in methods.items():
                complete_runs = values["complete_runs"]
                values["average_unmet_target"] = values.pop("unmet_target") / values["runs"]
                for field in metric_fields:
                    values[f"average_{field}"] = (
                        values.pop(field) / complete_runs if complete_runs else None
                    )
        return groups


def run_case(
    case_path: Path,
    planner: GraphV2Planner,
    evaluator_path: Path | None = None,
    config: SolverConfig | None = None,
) -> CaseRunResult:
    return BenchmarkRunner(planner, evaluator_path, config).run_case(case_path)


def run_suite(
    cases_dir: Path,
    planner: GraphV2Planner,
    output_dir: Path = Path("results/benchmark"),
    evaluator_path: Path | None = None,
    config: SolverConfig | None = None,
) -> SuiteResult:
    return BenchmarkRunner(planner, evaluator_path, config).run_suite(cases_dir, output_dir)
