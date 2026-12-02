"""Command-line entry points for independent solving and the live demo."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .app.api import run_server
from .app.orchestrator import solve_file
from .core import SolverConfig

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _config(args: argparse.Namespace) -> SolverConfig:
    return SolverConfig(
        random_seed=args.random_seed,
        time_budget_ms=args.time_budget_ms,
        max_iterations=args.max_iterations,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--random-seed", type=int, default=42)
    parser.add_argument("--time-budget-ms", type=int, default=250)
    parser.add_argument("--max-iterations", type=int, default=100)
    commands = parser.add_subparsers(dest="command", required=True)

    solve = commands.add_parser("solve", help="Solve one road-graph JSON scenario")
    solve.add_argument("input", type=Path)
    solve.add_argument("--output", type=Path)

    serve = commands.add_parser("serve", help="Serve the dynamic road-network dashboard")
    serve.add_argument(
        "--scenario",
        type=Path,
        default=PROJECT_ROOT / "examples" / "graph_demo.json",
    )
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.command == "solve":
        response = solve_file(args.input, _config(args))
        payload = json.dumps(response.to_dict(), indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
        print(payload, end="")
        return 0 if response.execution.feasible else 1
    run_server(args.scenario, args.host, args.port, _config(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
