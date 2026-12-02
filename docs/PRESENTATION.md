# Scooter Speedrun — Presentation Data and Speaker Notes

This document is slide-ready source material for the **Smart rebalancing and routing of shared scooters** hackathon. All numerical results below come from the final verified run recorded in [`presentation-data.json`](presentation-data.json). Replace every bracketed placeholder before submission.

## Slide 1 — Title and team

**Team name:** [TEAM NAME]

**Project:** Scooter Speedrun — feasible, incident-aware scooter rebalancing across a complete operating day.

| Member | Innopolis University email | Responsibility to present |
|---|---|---|
| [MEMBER 1] | [IU EMAIL 1] | Core contracts, input loaders, orchestration, integration |
| [MEMBER 2] | [IU EMAIL 2] | Euclidean routing, A*, traffic, road closures, replanning |
| [MEMBER 3] | [IU EMAIL 3] | Dual construction, Simulated Annealing, route merging |
| [MEMBER 4] | [IU EMAIL 4] | Execution semantics, constraints, live and full-day simulation |
| [MEMBER 5] | [IU EMAIL 5] | Metrics, benchmark artifacts, dashboard, demonstration |

Do not submit the placeholders: five real names, five real IU emails, and the actual responsibility split are required.

## Slide 2 — Problem and result

**Input:** 150–200 scooters, stations with charged and low-battery stock, target levels, 2–5 initially empty vans with capacity and resource limits, and a weighted road network with period-dependent traffic.

**Required output:** allocation quantities, van stop order, graph paths and travel times, total distance, maximum route duration, and immediate response to blocked roads.

**Delivered:** one shared planning and execution pipeline, an interactive four-period operating day, strict shared-benchmark integration, complete route sheets, and reproducible measured results.

## Slide 3 — Architecture

```text
Benchmark JSON ─► BenchmarkLoader ─┐
                                  ├─► Scenario ─► Planner ─► Plan
Graph JSON ─────► GraphLoader ────┘                   │
                                                      ▼
NetworkState ─► EuclideanRouter / A* GraphRouter ─► Execution Engine
                                                      │
                              ┌───────────────────────┼────────────────────┐
                              ▼                       ▼                    ▼
                       Strict solution          Metrics + route sheet   Live/full-day UI
```

Key design choice: a modular monolith with typed contracts. The planner, validator, benchmark runner, and simulator share the same execution rules; the UI does not reimplement optimization or stock movement.

## Slide 4 — Allocation and optimization algorithm

For station $i$, available stock is $A_i$ and target stock is $T_i$:

$$
S_i = \max(0, A_i - T_i), \qquad D_i = \max(0, T_i - A_i).
$$

1. Build surplus, deficit, and mandatory low-battery collection tasks.
2. Construct one plan using weighted score gain per distance.
3. Independently construct another plan using distance per moved or collected scooter.
4. Replay both plans and keep the feasible candidate with the lower objective.
5. Improve it with reproducible Simulated Annealing using trip **swap**, **move**, **reverse**, and **merge**.
6. Merge removes an unnecessary intermediate depot return by concatenating two trips.
7. Replay every neighbor through the execution engine; reject any capacity, stock, distance, shift, or conservation violation.

The benchmark objective is minimized:

$$
J = 100U + 50C + D,
$$

where $U$ is unmet target demand, $C$ is uncollected mandatory scooters, and $D$ is total distance. A makespan contribution of $10^{-7}T_{\max}$ breaks otherwise equal objective values without changing benchmark scoring.

**Honest limitation:** this is a time-bounded heuristic. It improves empirical allocation and trip order but does not certify a globally minimum distance or globally optimal zone sequence.

## Slide 5 — Routing and live replanning

- Benchmark cases use Euclidean paths, as required by the shared evaluator.
- Graph scenarios use A* to minimize travel time rather than geometric distance alone.
- For edge $e$, effective travel time is:

$$
t_e = t_{e,\mathrm{base}} \cdot m_{e,\mathrm{period}} \cdot m_{e,\mathrm{live}}.
$$

- Blocked edges are excluded from A*.
- An incident updates `NetworkState`, increments its revision, and replans the affected next leg.
- The old path, new path, and updated travel time appear in the event log and route sheet.
- If no path exists, the van becomes explicitly `stuck`; it never teleports through a closure.

Replanning is deliberately local to the active next leg. Global reoptimization of all remaining tasks after an incident is future work.

## Slide 6 — Complete operating day

| Period | Time | Operations |
|---|---|---|
| Morning | 07:00–10:00 | Rebalance to residential-to-hub targets, then apply conserved demand |
| Daytime | 10:00–17:00 | Replan using carried stock and daytime traffic, then apply demand |
| Evening | 17:00–22:00 | Rebalance return/leisure flow with persistent incidents and inventory |
| Night | 22:00–07:00 | Charge depot stock, distribute ready scooters, collect remaining low-battery stock, then charge collected stock |

Station and depot inventory, blocked roads, and live traffic survive period boundaries. Vans start empty at the depot for each newly planned period.

Customer movement is an aggregate conserved transition. For charged stock $A_i$, low-battery stock $L_i$, rentals $r_i$, charged returns $c_i$, and low-battery returns $l_i$:

$$
A_i' = A_i - r_i + c_i, \qquad L_i' = L_i + l_i,
$$

with

$$
\sum_i r_i = \sum_i c_i + \sum_i l_i.
$$

The model does not claim individual customer trajectories, timestamps, or continuous battery discharge.

## Slide 7 — Verified benchmark results

Configuration: corpus version 1, random seed 42, 250 ms time budget, at most 100 SA iterations per case.

- **1000 cases** and **3000 method runs**: ours, supplied greedy, and no-op.
- **0 planner failures** under the unmodified external evaluator.
- **1000 strict solutions** and **1000 complete route sheets** exported.
- Final suite wall time: **57.918 s** in the verification environment.
- Ours versus greedy by score: **992 better, 8 tied, 0 worse**.

| Difficulty | Cases | Ours score ↓ | Greedy score ↓ | No-op score ↓ | Ours distance, km | Distance reduction vs. greedy |
|---|---:|---:|---:|---:|---:|---:|
| Easy | 331 | 32.48 | 38.27 | 3048.34 | 32.48 | 15.1% |
| Medium | 330 | 1406.25 | 1558.80 | 9234.70 | 133.07 | 16.4% |
| Hard | 330 | 12052.23 | 12469.25 | 27160.15 | 314.96 | 10.2% |

The score includes penalties, so score and distance are different except where all penalties are zero. Medium and hard averages include unmet demand and mandatory-collection penalties caused or retained under scarce supply and resource limits; partial outcomes are shown explicitly rather than hidden.

### Coverage counts for our planner

| Difficulty | Zero unmet target | Zero uncollected |
|---|---:|---:|
| Easy | 331 / 331 | 331 / 331 |
| Medium | 11 / 330 | 248 / 330 |
| Hard | 0 / 330 | 248 / 330 |
| Edge cases | 5 / 9 | 9 / 9 |
| **Total** | **347 / 1000** | **836 / 1000** |

These counts are outcomes, not a proof that every unresolved case is mathematically infeasible. The planner returns the best feasible partial plan found when complete coverage is unavailable within the constraints or search budget.

## Slide 8 — Representative cases

| Case | Method | Score ↓ | Distance, km | Unmet | Uncollected | Makespan, min |
|---|---|---:|---:|---:|---:|---:|
| `easy_night_s102` | Ours | 36.21 | 36.21 | 0 | 0 | 70.88 |
|  | Greedy | 49.54 | 49.54 | 0 | 0 | 113.07 |
| `medium_daytime_s100` | Ours | 740.38 | 140.38 | 6 | 0 | 131.87 |
|  | Greedy | 771.68 | 171.68 | 6 | 0 | 148.78 |
| `hard_morning_s100` | Ours | 4685.31 | 285.31 | 44 | 0 | 179.78 |
|  | Greedy | 4751.76 | 351.76 | 44 | 0 | 179.09 |

Talking point: matching unmet counts in these examples isolates the routing improvement. The easy night case reduces distance from 49.54 km to 36.21 km while preserving complete target and collection coverage.

## Slide 9 — Verified full-day demonstration

Final run: `examples/graph_demo.json`, default solver configuration, four completed periods, 85 discrete execution/transition steps.

| Period | Distance, km | Fleet time, min | Slot makespan, min | Rentals |
|---|---:|---:|---:|---:|
| Morning | 96.20 | 251.050 | 145.050 | 42 |
| Daytime | 60.00 | 151.500 | 128.700 | 39 |
| Evening | 60.30 | 169.325 | 123.925 | 44 |
| Night | 112.40 | 225.500 | 143.300 | 8 |
| **Total / combined** | **328.90** | **797.375** | **540.975 parallel time** | **133** |

Final state:

- unmet target: **0**; uncollected: **0**;
- charged during the day: **33** scooters;
- station charged stock: **166**; station low-battery stock: **1**;
- depot ready: **13**; depot low-battery: **0**;
- conserved total: $166 + 1 + 13 + 0 = 180$ scooters;
- every station meets or exceeds its next-Morning target; every displayed Morning deficit is **0**.

The final low-battery scooter comes from Night customer demand after collection metrics were finalized. It does not contradict zero pre-demand uncollected count.

**Time semantics:** fleet time sums route durations. Parallel time sums per-period makespans and answers the hypothetical question of vans running in parallel within each sequential period. Actual replay remains sequential.

## Slide 10 — Live demonstration script

Preparation:

```bash
python3 -m pip install -e .
python3 -m scooter_rebalancing serve
```

Open `http://127.0.0.1:8000`.

1. **Start full day.** Point out 180 scooters, seven stations, two capacity-10 vans, the 07:00 clock, and the automatically prepared Morning plan.
2. **Expand Path legs** in a route sheet. Show station order, pickup/drop/collect quantities, per-leg road IDs, distances, travel times, van totals, and makespan.
3. Before the first active leg is executed, select its cyan road and click **Block road**. Show the `route replanned` event and the new A* detour. The active arrows now follow the new path.
4. Use **Step** to show discrete stop execution, then **Run live** and **Pause**. Explain that routes execute sequentially in domain state; Parallel time is a separate hypothetical metric.
5. Follow Morning, Daytime, Evening, and Night. Point out persistent blocked roads/traffic, per-period planning, aggregate demand, charging, and low-battery collection.
6. At **DAY COMPLETE**, show 328.90 km, 797.375 fleet minutes, 540.975 parallel minutes, 33 charged scooters, zero unmet/uncollected, all 180 scooters conserved, and zero next-Morning deficits.
7. If time permits, reopen the road and reset to demonstrate a clean repeatable run.

Fallback if live control is interrupted: use the verified numbers and artifact descriptions above, restart the server, and repeat from **Start full day**. Do not claim an incident was handled unless the replanning event is visible.

## Slide 11 — Pros and cons

### Pros

- One execution model validates planner output, live simulation, and benchmark solutions.
- Strict stock, shared capacity, distance, shift, return/unload, and conservation checks.
- Dual construction plus route merging materially improves measured benchmark quality.
- A* reacts promptly to closures and traffic with explicit path evidence.
- Full-day inventory continuity, demand conservation, charging, and morning readiness.
- Complete machine-readable solutions and route sheets support inspection and grading.
- Reproducible seed, no runtime dependencies beyond the Python standard library, responsive UI.

### Cons

- No certificate of global allocation or route-order optimality.
- Full coverage is not universal under scarcity, resource limits, or a finite search budget.
- Incident replanning changes only the active next leg, not all remaining assignments.
- Customer behavior and battery state are aggregate/discrete rather than individual/continuous.
- Domain replay is sequential; hypothetical parallel time is not actual parallel wall-clock execution.
- Benchmark routing is Euclidean, while weighted-graph behavior is demonstrated separately.

## Slide 12 — Future work

1. Add exact MILP or CP-SAT solving for small instances and use it to measure heuristic optimality gaps.
2. Reoptimize all remaining assignments after major incidents, with an explicit computation budget.
3. Add individual customer trips, timestamps, and continuous battery consumption.
4. Calibrate demand, traffic, and charging from real operational data.
5. Add persistent multi-user scenario storage and richer benchmark visualizations.
6. Evaluate genuinely parallel dispatch semantics separately from the current sequential benchmark contract.

## Source, third-party functionality, and submission checklist

- GitHub implementation: <https://github.com/jinseisieko/smart-rebalancing-and-routing-of-shared-scooters-scooter-speedrun>
- Required GitLab source link: **[GITLAB URL — MUST BE ADDED AFTER THE TEAM PUBLISHES IT]**
- Other teams' extra functionality integrated into the product: **none**.
- Shared student benchmark corpus and evaluator: **used unchanged as an external evaluation dependency**.

Before the defense:

- [ ] Replace team name, five member names, five IU emails, and responsibility placeholders with real information.
- [ ] Publish the same source to GitLab and replace the GitLab placeholder.
- [ ] Confirm the required presentation file format and copy these slides into it if needed.
- [ ] Rehearse the live demonstration and assign each section to the responsible member.
- [ ] Attend the physical defense and satisfy the separate organizational deadlines.

These organizational actions cannot be completed by the repository code and are not marked as done here.

## Reproduction and evidence

Run all tests, including external integration:

```bash
PYTHONPATH=src SCOOTER_BENCHMARK_ROOT=/path/to/benchmarks \
  python3 -m unittest discover -s tests -v
```

Run the final benchmark configuration:

```bash
PYTHONPATH=src python3 -m scooter_rebalancing benchmark \
  --cases /path/to/benchmarks/cases \
  --evaluator /path/to/benchmarks/benchmark.py \
  --output results/benchmark
```

Verification completed for this presentation data:

- 28 Python tests passed, including the external evaluator and route-sheet regression tests;
- Python compilation and whitespace/error checks passed;
- desktop and 390 px mobile browser checks passed with no horizontal overflow;
- route-sheet expansion and a visible road-closure replanning event were observed;
- browser console contained zero errors and zero warnings;
- full-day execution completed with the exact values above.
