# Scooter Speedrun

A modular prototype for the **Smart rebalancing and routing of shared scooters** hackathon. It builds feasible van allocation plans, computes minimum-time routes, executes and validates every scooter movement, evaluates the shared benchmark corpus, and runs a complete 24-hour operating cycle with customer demand, live A* replanning, night collection, and charging.

## Implemented vertical slice

- **Two input paths:** shared benchmark JSON and weighted road-graph JSON.
- **Two routers:** Euclidean benchmark distances and A* over directed or bidirectional road edges.
- **Planning:** demand/surplus analysis, independent score-oriented and distance-oriented multi-trip construction, best-feasible initial-plan selection, and Simulated Annealing with trip swap, move, reverse, and merge operators.
- **Shared execution:** sequential routes, shared station stock, common charged/low-battery capacity, `drop → pickup → collect`, intermediate depot unloading, implicit final return, distance limits, and shift limits.
- **Metrics:** unmet demand, mandatory collection, total distance, total vehicle time, makespan, and the exact benchmark score.
- **Benchmark integration:** strict solution JSON, unmodified external `evaluate()`, `ours / greedy / no_op` comparisons, CSV rows, grouped summaries, saved solutions, complete per-case route sheets, and per-case errors.
- **Dynamic simulation:** period and live traffic multipliers, road blocking/reopening, local path replanning, old/new path logs, and explicit stuck states.
- **Full operating day:** Morning, Daytime, Evening, and Night profiles; conserved customer trips; stock carried between slots; replanning before every slot; night collection, charging, and next-morning preparation.
- **Demo:** responsive browser dashboard, four-period timeline, cumulative and per-slot metrics, route sheets with live distance/time and expandable per-leg paths, a live map with directional arrows on the active leg, incident controls, event log, and a standard-library REST API.

The module boundaries and interaction contracts are defined in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Slide-ready results, algorithms, limitations, and the demonstration script are in [`docs/PRESENTATION.md`](docs/PRESENTATION.md).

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

A complete incident-enabled day demonstration:

1. Click **Start full day** (or press `D`). Morning rebalancing is planned automatically.
2. Select an edge from the cyan active path on the map, before executing that leg.
3. Click **Block road**. The event log records the old path and the new A* detour.
4. Click **Step** for one station/transition at a time, or **Run live** to execute continuously. **Pause** stops live execution without losing state.
5. Follow the timeline through Daytime, Evening, and Night. Blocked roads and live traffic settings persist across slot boundaries.
6. At **DAY COMPLETE**, inspect cumulative distance/time, charged scooters, per-slot metrics, and station stock against the next-morning targets.

The cyan dashed line is the active next leg. Its arrowheads are placed at segment midpoints and point from the van's current position toward its next stop. After a closure or traffic change, they follow the replanned A* path. Completed/inactive route segments and ordinary roads deliberately have no arrowheads, keeping the map readable.

Use **Solve current slot** and **Start current slot** only for the original independent single-period workflow. **Reset operation** clears either mode.

The demo can also be started without installing the package:

```bash
PYTHONPATH=src python3 -m scooter_rebalancing serve \
  --scenario examples/graph_demo.json --port 8000
```

## Full operating day

`examples/graph_demo.json` contains 180 scooters, seven stations, two initially empty vans with capacity 10, period-dependent weights for every road, and a `day_schedule` with four slots:

| Slot | Time | Operating behavior |
|---|---|---|
| Morning | 07:00–10:00 | Residential-to-hub customer flow |
| Daytime | 10:00–17:00 | Business and leisure flow |
| Evening | 17:00–22:00 | Return and leisure flow |
| Night | 22:00–07:00 | Low-battery collection, charging, and morning preparation |

Each station profile defines `target`, `collection_required`, `rentals`, `returns_charged`, and `returns_low`. For each slot, total rentals across all stations must equal charged plus low-battery returns, so customer movement cannot create or destroy scooters. At each station, charged stock changes by `−rentals + returns_charged`; low-battery stock increases by `returns_low`.

Before each slot, `DaySimulation` derives a new immutable `Scenario` from carried station stock and the current road state, runs the existing planner, and executes the resulting routes through the same `Simulation` used by the single-slot demo. After the routes finish, the next step applies that slot's customer demand. Depot inventory is carried separately as charged and low-battery stock.

Before night rebalancing, previously collected scooters are charged and distributed to stations using `charging_return_weights` and largest-remainder rounding. Night collection covers every remaining low-battery scooter. Scooters collected during night routes are charged at day completion and retained at the depot as ready stock. The final map compares station stock with Morning targets, making next-morning readiness explicit.

The top timeline reports cumulative day distance, fleet time, parallel time, charging, and completed slots. **Fleet time** sums all van-route durations. **Parallel time** sums the makespan of each sequential slot, so it shows the elapsed working time if the vans within each slot ran in parallel; both values update live after every step. The five metric cards below the map remain slot-specific, including **Slot makespan** for the current slot. Completed slots retain their own distance and unmet-target summaries in the timeline.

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
├── solutions/           # Strict accepted solution JSON for our planner
└── route_sheets/        # Per-case stops, metrics, distances, times, and path legs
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

The test suite covers execution semantics, capacity and stock violations, automatic return/unloading, A*, traffic, closures, unreachable destinations, planner reproducibility, route merging against a known short path, dynamic replanning, full-day stock conservation, live and cumulative parallel time, demand flow, night charging, incident persistence, next-morning readiness, orchestration, strict export, complete route-sheet output, and representative external benchmark cases.

### Verified corpus result

With the default seed 42 and `250 ms / 100 iterations` configuration, all 1000 supplied cases passed the unmodified external evaluator: 3000 comparison runs, 1000 strict solutions, 1000 complete route sheets, and zero planner errors. Average results were:

| Difficulty | Ours score | Greedy score | No-op score | Ours distance, km | Distance vs. greedy |
|---|---:|---:|---:|---:|---:|
| Easy | 32.48 | 38.27 | 3048.34 | 32.48 | 15.1% lower |
| Medium | 1406.25 | 1558.80 | 9234.70 | 133.07 | 16.4% lower |
| Hard | 12052.23 | 12469.25 | 27160.15 | 314.96 | 10.2% lower |

Our score was better than greedy in 992 cases and tied in 8; it was worse in none. All 331 easy cases reached zero unmet target and zero uncollected count. Across the complete corpus, 347 cases reached zero unmet target and 836 reached zero uncollected count. Medium and hard cases include global scooter shortages and resource limits, so the planner reports the best feasible partial result instead of hiding unresolved demand. These empirical comparisons do not constitute a proof of global optimality.

## HTTP API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/simulation/state` | Return scenario, solution, and simulation snapshot |
| `POST` | `/api/scenarios/load` | Load a named JSON file from the examples directory |
| `POST` | `/api/solve` | Build and validate a plan |
| `POST` | `/api/simulation/start` | Start the independent current-slot simulation from the current plan |
| `POST` | `/api/simulation/start-day` | Start at 07:00 and automatically plan all four slots with persistent stock |
| `POST` | `/api/simulation/step` | Execute one station stop/final return, or one full-day period transition |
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

The scenario weights remain configurable. `total_vehicle_minutes` is the sum of route durations; `makespan_minutes` is the maximum route duration. They are deliberately separate metrics. Because both the benchmark and live replay execute routes sequentially, actual sequential completion time is `total_vehicle_minutes`. `makespan_minutes` instead describes when the same routes would finish if their durations ran in parallel; it is not the wall-clock duration of the sequential replay.

## MVP boundaries

- The external benchmark executes routes sequentially; the live simulation preserves that order exactly rather than merely animating parallel routes sequentially.
- Incidents are applied between leg traversals. The UI may animate a leg, but domain state changes only at discrete stops.
- Customer demand is applied as one conserved aggregate transition after a slot's rebalancing routes finish; the simulation does not model individual customer timestamps.
- Replanning is local to the next leg. Global task reoptimization after an incident is future work.
- The planner is a reproducible, time-bounded heuristic. A* minimizes each queried leg, while dual construction and Simulated Annealing improve the overall allocation and trip order; neither is presented as a certificate of global route-order or distance optimality.
- The planner seeks complete target and collection coverage whenever supply and resource limits permit it, but the time-bounded heuristic does not guarantee that a feasible complete plan will always be found. Otherwise it returns the best feasible partial plan found together with explicit unmet/uncollected metrics.
- If an incident makes a route unreachable or exceeds its remaining resource budget, the simulation reports `stuck`; it never teleports a truck or hides a constraint violation.
- A global scooter shortage produces the best feasible partial plan, not an error.
