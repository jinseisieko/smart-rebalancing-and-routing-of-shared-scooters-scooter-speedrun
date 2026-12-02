# Scooter Speedrun

A modular prototype for the **Smart rebalancing and routing of shared scooters** hackathon. It builds feasible van allocation plans, computes minimum-time routes, executes and validates every scooter movement, evaluates the shared benchmark corpus, and demonstrates live road closures with A* replanning.

## Implemented vertical slice

- **Two input paths:** shared benchmark JSON and weighted road-graph JSON.
- **Two routers:** Euclidean benchmark distances and A* over directed or bidirectional road edges.
- **Planning:** demand/surplus analysis, feasible multi-trip construction, and Simulated Annealing over trip order and truck assignment.
- **Shared execution:** sequential routes, shared station stock, common charged/low-battery capacity, `drop → pickup → collect`, intermediate depot unloading, implicit final return, distance limits, and shift limits.
- **Metrics:** unmet demand, mandatory collection, total distance, total vehicle time, makespan, and the exact benchmark score.
- **Benchmark integration:** strict solution JSON, unmodified external `evaluate()`, `ours / greedy / no_op` comparisons, CSV rows, grouped summaries, saved solutions, and per-case errors.
- **Dynamic simulation:** period and live traffic multipliers, road blocking/reopening, local path replanning, old/new path logs, and explicit stuck states.
- **Demo:** responsive browser dashboard, route sheets, live map, incident controls, event log, and a standard-library REST API.

The module boundaries and interaction contracts are defined in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Requirements

- Python 3.11 or newer.
- No runtime packages outside the Python standard library.
- Node.js is not required.

## Quick start

From the repository root:

```bash
python3 -m pip install -e .
python3 -m scooter_rebalancing serve
```

Open `http://127.0.0.1:8000`.

A useful incident demonstration:

1. Click **Solve plan**.
2. Click **Start simulation**.
3. Select an edge from the cyan active path on the map, before executing that leg.
4. Click **Block road**. The event log records the old path and the new A* detour.
5. Click **Run live** or **Step** to execute the operation.

The demo can also be started without installing the package:

```bash
PYTHONPATH=src python3 -m scooter_rebalancing serve \
  --scenario examples/graph_demo.json --port 8000
```

## Solve one scenario

```bash
python3 -m scooter_rebalancing solve examples/graph_demo.json \
  --output results/graph_solution.json
```

Benchmark cases use the same command; the orchestrator selects `BenchmarkLoader + EuclideanRouter` automatically.

Solver options precede the subcommand:

```bash
python3 -m scooter_rebalancing \
  --random-seed 42 --time-budget-ms 250 --max-iterations 100 \
  solve examples/graph_demo.json
```

## Run the shared benchmark suite

The external benchmark is intentionally not copied or modified. Supply its location:

```bash
python3 -m scooter_rebalancing \
  --time-budget-ms 50 --max-iterations 30 \
  benchmark \
  --cases /path/to/benchmarks/cases \
  --evaluator /path/to/benchmarks/benchmark.py \
  --output results/benchmark
```

Output:

```text
results/benchmark/
├── results.csv          # One row per case and method
├── summary.json         # Grouped metrics, runtime, errors, and solver config
└── solutions/           # Strict accepted solution JSON for our planner
```

For a single-case Python integration, set `SCOOTER_BENCHMARK_PY` to the external `benchmark.py` and use `BenchmarkRunner` or `run_case`.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -v
```

External integration tests are optional and activated with:

```bash
PYTHONPATH=src SCOOTER_BENCHMARK_ROOT=/path/to/benchmarks \
  python3 -m unittest discover -v
```

The tests cover execution semantics, capacity and stock violations, automatic return/unloading, A*, traffic, closures, unreachable destinations, planner reproducibility, dynamic replanning, orchestration, strict export, and representative external benchmark cases.

### Verified corpus result

With the default `250 ms / 100 iterations` configuration, all 1000 supplied cases passed the unmodified external evaluator: 3000 comparison runs and zero errors. Average scores were:

| Difficulty | Ours | Greedy | No-op |
|---|---:|---:|---:|
| Easy | 38.32 | 38.27 | 3048.34 |
| Medium | 1433.24 | 1558.80 | 9234.70 |
| Hard | 12090.08 | 12469.25 | 27160.15 |

All 331 easy cases reached zero unmet target. The hard-corpus result includes its intentional global scooter shortages, so zero unmet target is not feasible there.

## HTTP API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/simulation/state` | Return scenario, solution, and simulation snapshot |
| `POST` | `/api/scenarios/load` | Load a named JSON file from the examples directory |
| `POST` | `/api/solve` | Build and validate a plan |
| `POST` | `/api/simulation/start` | Start from the current plan |
| `POST` | `/api/simulation/step` | Execute one station stop or final return |
| `POST` | `/api/simulation/block-edge` | Block an edge and replan an affected next leg |
| `POST` | `/api/simulation/unblock-edge` | Reopen an edge and retry a stuck route |
| `POST` | `/api/simulation/change-traffic` | Set a positive live travel-time multiplier |
| `POST` | `/api/simulation/reset` | Clear the plan and simulation state |

Incident body example:

```json
{"edge_id": "e01"}
```

Traffic body example:

```json
{"edge_id": "e01", "multiplier": 2.0}
```

## Objective and time semantics

The benchmark objective is minimized:

```text
score = 100 × unmet_target + 50 × uncollected + total_distance_km
```

The scenario weights remain configurable. `total_vehicle_minutes` is the sum of route durations; `makespan_minutes` is the maximum route duration. They are deliberately separate metrics.

## MVP boundaries

- The external benchmark executes routes sequentially; this implementation preserves that order exactly.
- Incidents are applied between leg traversals. The UI may animate a leg, but domain state changes only at discrete stops.
- Replanning is local to the next leg. Global task reoptimization after an incident is future work.
- If an incident makes a route unreachable or exceeds its remaining resource budget, the simulation reports `stuck`; it never teleports a truck or hides a constraint violation.
- A global scooter shortage produces the best feasible partial plan, not an error.
