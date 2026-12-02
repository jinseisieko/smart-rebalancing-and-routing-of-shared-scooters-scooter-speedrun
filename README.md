# Scooter Speedrun

A modular prototype for the **Smart rebalancing and routing of shared scooters** hackathon. It builds feasible van allocation plans, computes minimum-time routes, executes and validates every scooter movement, evaluates the shared benchmark corpus, and runs a complete 24-hour operating cycle with customer demand, live A* replanning, night collection, and charging.

## Implemented vertical slice

- **Current benchmark input:** version-2 weighted directed road graphs with per-period travel times, parallel vans, arbitrary start nodes, and scheduled road closures.
- **Benchmark v2 routing and planning:** fastest directed paths, closure-aware entry-time routing, explicit `edge_ids` on every leg, earliest-delivery construction, and reproducible local improvement by transfer swap, move, reversal, and whole-route swap.
- **Full-day planning:** independent score-oriented and distance-oriented multi-trip construction, best-feasible initial-plan selection, and Simulated Annealing with trip swap, move, reverse, and merge operators.
- **Full-day execution:** sequential routes, shared station stock, common charged/low-battery capacity, `drop → pickup → collect`, intermediate depot unloading, implicit final return, distance limits, and shift limits.
- **Metrics:** v2 completeness, unmet demand, total distance, total vehicle time, parallel makespan, and reroute count; the full-day demo additionally tracks mandatory collection and its internal score.
- **Benchmark integration:** strict v2 solution JSON, mandatory explicit paths, unmodified external `validate_case()` and `evaluate()`, `ours / greedy / no_op` comparisons in the same routing mode, manifest checksums, CSV rows, grouped summaries, saved solutions, complete per-case route sheets, and per-case errors.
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

For the full-day graph format:

```bash
python3 -m scooter_rebalancing solve examples/graph_demo.json \
  --output results/graph_solution.json
```

For a benchmark v2 case, supply the unmodified v2 evaluator. The output contains the explicit-path solution, external metrics, and actual route traversals:

```bash
python3 -m scooter_rebalancing solve /path/to/benchmarks_v2/cases/edge_closure_detour.json \
  --evaluator /path/to/benchmarks_v2/benchmark.py \
  --output results/v2_case.json
```

Solver options precede the subcommand:

```bash
python3 -m scooter_rebalancing \
  --random-seed 42 --time-budget-ms 250 --max-iterations 100 \
  solve examples/graph_demo.json
```

## Run the shared benchmark suite

The external benchmark v2 is intentionally not copied or modified. Supply its location. Every stop produced by our planner and by the greedy comparison receives `edge_ids`; an empty list denotes a stop at the current node. Paths account for scheduled closures at actual edge-entry times. Results are therefore not mixed with automatic-router measurements:

```bash
python3 -m scooter_rebalancing \
  --time-budget-ms 50 --max-iterations 30 \
  benchmark \
  --cases /path/to/benchmarks_v2/cases \
  --evaluator /path/to/benchmarks_v2/benchmark.py \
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
PYTHONPATH=src SCOOTER_BENCHMARK_ROOT=/path/to/benchmarks_v2 \
  python3 -m unittest discover -v
```

The test suite covers execution semantics, capacity and stock violations, automatic return/unloading, A*, traffic, closures, unreachable destinations, planner reproducibility, route merging against a known short path, dynamic replanning, full-day stock conservation, live and cumulative parallel time, demand flow, night charging, incident persistence, next-morning readiness, orchestration, strict export, complete route-sheet output, and representative external benchmark cases.

### Verified benchmark v2 corpus result

With default seed 42 and `250 ms / 100 iterations`, all 1000 supplied v2 cases produced complete solutions under the unmodified external evaluator: 3000 comparison runs, zero errors, 1000 explicit-path solutions, and 1000 route sheets with actual visits and edge traversals. The manifest and every case SHA-256 were verified. All methods used explicit `edge_ids`; only complete solutions contribute to distance/time averages.

| Difficulty | Complete, ours | Ours distance, km | Greedy distance, km | Distance reduction | Ours makespan, min | Greedy makespan, min |
|---|---:|---:|---:|---:|---:|---:|
| Easy | 331 / 331 | 15.549 | 18.272 | 14.90% | 23.007 | 24.863 |
| Medium | 330 / 330 | 64.987 | 71.721 | 9.39% | 64.539 | 61.730 |
| Hard | 330 / 330 | 209.984 | 216.409 | 2.97% | 118.593 | 112.068 |
| Edge | 9 / 9 | 2.956 | 2.956 | 0.00% | 5.333 | 5.333 |

Our distance was lower than explicit-path greedy in **950 cases**, equal in **50**, and higher in **none**. The optimizer prioritizes distance and uses makespan only as a tie-break, so makespan is not uniformly better: it was lower in 431 cases, equal in 72, and higher in 497. No combined distance-and-time score is invented.

The supplied greedy is a feasible baseline, not an optimum. On this published corpus all 1000 greedy solutions are complete, but neither greedy nor our local search guarantees globally minimum distance. Static explicit-path evaluation also does not prove online incident response; that ability is demonstrated separately in the live dashboard. Final suite wall time was **129.085 s** in the verification environment.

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

## Objectives and time semantics

Benchmark v2 requires feasible complete solutions first, then minimizes `distance_km`; `makespan_minutes` is reported separately. Our local search accepts a candidate only when it remains complete and either reduces distance or, at equal distance, reduces makespan. The v2 evaluator models vans in parallel and in actual time order: `vehicle_minutes` sums van durations, while `makespan_minutes` is the last van's completion time.

The full-day demo retains its separate sequential execution contract and internal weighted score for unmet target, mandatory collection, and distance. Its **Fleet time** is the sum of sequential route durations; **Parallel time** sums hypothetical per-period makespans. These full-day values are not mixed with benchmark v2 measurements.

## MVP boundaries

- Benchmark v2 replays vans in parallel and checks explicit edge entry times; the separate full-day demo executes its routes sequentially. Neither contract is silently applied to the other.
- Scheduled v2 closures are known from the input and respected by the explicit-path planner. This static capability is separate from the dashboard's online incident notification and local replanning demonstration.
- Incidents in the live demo are applied between leg traversals. The UI may animate a leg, but domain state changes only at discrete stops.
- Customer demand is applied as one conserved aggregate transition after a slot's rebalancing routes finish; the simulation does not model individual customer timestamps.
- Live replanning is local to the next leg. Global task reoptimization after an incident is future work.
- Both planners are reproducible, time-bounded heuristics. Neither is presented as a certificate of global route-order or distance optimality.
- The v2 corpus run achieved complete coverage on all 1000 published cases, but this empirical result is not a guarantee for arbitrary new inputs. The full-day planner can return an explicit partial result under scarcity or resource limits.
- If an incident makes a live route unreachable or exceeds its remaining resource budget, the simulation reports `stuck`; it never teleports a truck or hides a constraint violation.
