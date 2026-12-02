# Scooter Speedrun

An independent prototype for the **Smart rebalancing and routing of shared scooters** hackathon. It converts station shortages, surpluses, and low-battery collection needs into feasible van routes, computes minimum-time paths with A*, improves assignments with Tabu Search, and executes a complete operating day with persistent inventory and customer demand.

## Solution overview

- **Regret-2 mission allocation:** each deficit is matched with a surplus source using travel cost per moved scooter. Deficits with a large difference between their best and second-best sources are handled first.
- **Feasible regret insertion:** every transfer or collection mission is tried at every trip position on every compatible van. The execution engine rejects capacity, stock, distance, shift, connectivity, and service-time violations.
- **Tabu Search:** relocate, exchange, segment-reversal, and chain-merge neighborhoods improve route order and van assignment. A tabu list prevents immediate cycling; aspiration admits a tabu move when it improves the best solution found.
- **A* road routing:** effective edge time includes period and live traffic multipliers. Blocked roads are excluded, and an incident replans the affected next leg.
- **Full operating day:** Morning, Daytime, Evening, and Night use persistent station/depot stock and network incidents. Customer demand is conserved, night collection and charging are included, and the final map reports next-morning readiness.
- **Interactive dashboard:** route sheets, per-leg paths, active direction arrows, live road controls, event logs, per-period metrics, fleet time, and hypothetical parallel time.

The planner is a reproducible, time-bounded heuristic. It returns the best feasible empty, partial, or complete plan found and does not claim a globally optimal solution.

Module contracts and algorithm details are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Requirements

- Python 3.11 or newer.
- No runtime dependencies outside the Python standard library.
- Node.js is not required.

## Quick start

From the repository root:

```bash
python3 -m pip install -e .
python3 -m scooter_rebalancing serve
```

Open `http://127.0.0.1:8000`.

Without installing the package:

```bash
PYTHONPATH=src python3 -m scooter_rebalancing serve \
  --scenario examples/graph_demo.json --port 8000
```

### Demonstration

1. Click **Start full day** (or press `D`). Morning rebalancing is planned automatically.
2. Expand **Path legs** in a route sheet to inspect station order, quantities, road IDs, distance, and travel time.
3. Before an active leg is executed, select its cyan road and click **Block road**. The event log records the old path and the new A* detour.
4. Use **Step**, **Run live**, and **Pause** to control discrete domain execution.
5. Follow the four-period timeline. Station stock, depot stock, blocked roads, and live traffic persist between periods.
6. At **DAY COMPLETE**, inspect cumulative metrics, charging, conserved inventory, and next-morning station deficits.

The cyan dashed path is the active next leg. Arrowheads show travel direction. Domain routes execute sequentially; **Parallel time** is a separate hypothetical measurement.

**Solve current slot** and **Start current slot** expose the same independent planner for one period. **Reset operation** clears either mode.

## Solve one scenario

```bash
python3 -m scooter_rebalancing solve examples/graph_demo.json \
  --output results/graph_solution.json
```

Solver options precede the subcommand:

```bash
python3 -m scooter_rebalancing \
  --random-seed 42 --time-budget-ms 250 --max-iterations 100 \
  solve examples/graph_demo.json
```

The output contains the plan, feasibility, violations, metrics, and complete route sheets with every path leg.

## Full-day model

`examples/graph_demo.json` contains 180 scooters, seven stations, two initially empty capacity-10 vans, a weighted road graph, and four operating periods:

| Period | Time | Operating behavior |
|---|---|---|
| Morning | 07:00–10:00 | Residential-to-hub customer flow |
| Daytime | 10:00–17:00 | Business and leisure flow |
| Evening | 17:00–22:00 | Return and leisure flow |
| Night | 22:00–07:00 | Collection, charging, and morning preparation |

For charged stock $A_i$, low-battery stock $L_i$, rentals $r_i$, charged returns $c_i$, and low-battery returns $l_i$:

$$
A_i'=A_i-r_i+c_i,
\qquad
L_i'=L_i+l_i.
$$

Each period conserves customer movements:

$$
\sum_i r_i=\sum_i c_i+\sum_i l_i.
$$

Before Night, collected depot inventory is charged and distributed using `charging_return_weights` and largest-remainder rounding. Night collects remaining low-battery scooters. Collected stock is charged at day completion and retained as ready depot inventory.

## Objective and time semantics

The internal objective minimizes:

$$
V=100U+50C+D+10^{-7}T_{\max},
$$

where $U$ is unmet target demand, $C$ is unfulfilled mandatory collection, $D$ is total distance, and $T_{\max}$ is the largest individual route duration. Input weights may replace the first three coefficients. The final term is only a deterministic tie-break.

**Fleet time** sums route durations. **Parallel time** sums per-period makespans and answers the hypothetical question of vans running in parallel within each sequential period. Actual live replay remains sequential.

## HTTP API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/simulation/state` | Return scenario, solution, and simulation snapshot |
| `POST` | `/api/scenarios/load` | Load a named JSON file from the examples directory |
| `POST` | `/api/solve` | Build and validate a current-slot plan |
| `POST` | `/api/simulation/start` | Start current-slot simulation |
| `POST` | `/api/simulation/start-day` | Start the persistent four-period workflow |
| `POST` | `/api/simulation/step` | Execute one stop/final return or one period transition |
| `POST` | `/api/simulation/block-edge` | Block a road and replan an affected next leg |
| `POST` | `/api/simulation/unblock-edge` | Reopen a road and retry a stuck route |
| `POST` | `/api/simulation/change-traffic` | Apply a positive live travel-time multiplier |
| `POST` | `/api/simulation/reset` | Clear the plan and simulation state |

Incident body example:

```json
{"edge_id": "e01"}
```

Traffic body example:

```json
{"edge_id": "e01", "multiplier": 2.0}
```

## Optional third-party comparison

The normal product has no third-party dependency. For an explicit comparison only, extract the unchanged external `benchmarks_v2.zip` resource under `third_party/benchmarks_v2/`; all translation lives in `comparison/` and is never imported by the application. The large supplied corpus is not duplicated in the GitHub source tree; `third_party/README.md` records its provenance and integrity hashes.

Both our planner and the external `greedy` baseline are compared by the same unchanged evaluator in automatic-router mode. Exported stops omit `edge_ids`, so this table evaluates stop plans with the evaluator's router, not our A*. Explicit-path and automatic-router results are never mixed.

```bash
PYTHONPATH=src python3 -m comparison.benchmark_v2_adapter \
  third_party/benchmarks_v2/cases/edge_single_transfer.json \
  --time-budget-ms 250 --max-iterations 100
```

See [`comparison/README.md`](comparison/README.md) for semantic differences, runtime definitions, and the isolated adapter tests. External files retain their original contents and language; all our repository files and documentation remain in English.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py' -v
```

The suite covers mission planning, feasibility, reproducibility, route merging, stock and capacity constraints, automatic return/unloading, A*, traffic, closures, unreachable destinations, incident replanning, full-day conservation, demand flow, night charging, next-morning readiness, orchestration, and API state.

No external files, services, environment variables, or optional packages are required by the core tests or dashboard.

## Current limitations

- Search does not certify global allocation or route-order optimality.
- Scarce fleet resources can produce an explicit feasible partial plan.
- Live incidents replan only the active next leg; global reoptimization is future work.
- Customer behavior and battery state are aggregate and discrete rather than individual and continuous.
- Domain replay is sequential; parallel time is a hypothetical metric.
