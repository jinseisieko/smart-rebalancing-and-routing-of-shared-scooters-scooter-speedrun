# Scooter Speedrun — Presentation Data and Speaker Notes

This document is slide-ready source material for the **Smart rebalancing and routing of shared scooters** hackathon. All numerical results below come from the final verified run recorded in [`presentation-data.json`](presentation-data.json). Replace every bracketed placeholder before submission.

## Slide 1 — Title and team

**Team name:** [TEAM NAME]

**Project:** Scooter Speedrun — feasible, incident-aware scooter rebalancing across a complete operating day.

| Member | Innopolis University email | Responsibility to present |
|---|---|---|
| [MEMBER 1] | [IU EMAIL 1] | Core contracts, input loaders, orchestration, integration |
| [MEMBER 2] | [IU EMAIL 2] | Directed time-dependent routing, A*, closures, replanning |
| [MEMBER 3] | [IU EMAIL 3] | Full-day Simulated Annealing and v2 local improvement |
| [MEMBER 4] | [IU EMAIL 4] | Execution semantics, constraints, live and full-day simulation |
| [MEMBER 5] | [IU EMAIL 5] | Metrics, benchmark artifacts, dashboard, demonstration |

Do not submit the placeholders: five real names, five real IU emails, and the actual responsibility split are required.

## Slide 2 — Problem and result

**Benchmark v2 input:** 150–200 scooters, station availability and targets, 2–5 initially empty capacity-10 vans with arbitrary start nodes, a directed weighted road graph with period-dependent travel times, scheduled closures, and deadlines.

**Full-day demonstration input:** the original charged/low-battery station model, depot inventory, van resource limits, live incidents, customer-demand profiles, collection, and charging.

**Required output:** allocation quantities, van stop order, valid directed paths and travel times, total distance, completion time, and a separate demonstration of immediate response to blocked roads.

**Delivered:** a strict v2 planner/router/evaluator pipeline, an interactive four-period operating day with its original execution contract, complete route sheets, and reproducible measured results. The two execution models are deliberately not conflated.

## Slide 3 — Architecture

```text
Benchmark v2 JSON ─► external validate_case() ─► GraphV2Planner
                                                     │
                          WeightedGraphRouter ◄──────┘
                          static allocation + actual-entry-time paths
                                                     │
                                                     ▼
                           strict explicit edge_ids solution
                                                     │
                                                     ▼
                         unmodified external evaluate()
                                                     │
                          metrics + actual traversals + route sheet

Full-day graph JSON ─► GraphLoader ─► HeuristicPlanner ─► Plan
                                           │                 │
                                     A* GraphRouter          ▼
                                           │            Execution Engine
                                     NetworkState ────────────┤
                                                             ▼
                                                  live/full-day dashboard
```

Key design choice: a modular monolith with typed contracts and two explicit execution boundaries. V2 feasibility and metrics come from the external evaluator. The full-day planner and simulator share their original internal execution rules. The UI does not reimplement optimization or stock movement.

## Slide 4 — Benchmark v2 allocation and optimization

For station $i$, available stock is $A_i$ and target stock is $T_i$:

$$
S_i = \max(0, A_i - T_i), \qquad D_i = \max(0, T_i - A_i).
$$

1. Process deficits deterministically and construct pickup/drop pairs from available surpluses.
2. For each source/truck candidate, estimate approach and delivery with static fastest directed paths.
3. Select the pair by earliest delivery, then distance per moved scooter; limit quantity by surplus, deficit, and van capacity.
4. Try systematic whole-route swaps, then reproducible local search using job **swap**, **move**, **reverse**, and **whole-route swap**.
5. Export every candidate with actual-entry-time `edge_ids` and replay it through the unmodified external evaluator.
6. Accept only a complete candidate that reduces distance, or preserves distance and reduces makespan.

There is no combined distance/time score in v2. Completeness is checked before quality, distance is the primary objective, and makespan is both a tie-break during search and a separately reported result.

The full-day dashboard retains its different algorithm: dual score/distance construction and Simulated Annealing with trip swap, move, reverse, and merge under depot-return and low-battery collection rules.

**Honest limitation:** both planners are time-bounded heuristics. Matching or beating the supplied greedy on this corpus does not certify globally minimum distance or a globally optimal zone sequence.

## Slide 5 — Routing and live replanning

**Benchmark v2 — scheduled closures in explicit static solutions:**

- Directed Dijkstra minimizes earliest arrival and uses distance as a tie-break.
- Allocation uses static fastest paths; export recomputes every leg at its actual departure minute.
- At each reached node, an edge is excluded when its closure time is at or before the proposed entry minute. A van already traversing it may finish.
- Every stop carries `edge_ids`; an empty list means that the station is at the current node.
- The external evaluator checks connectivity, stock, capacity, deadlines, closures, and actual parallel replay. It does not repair an invalid submitted path.

**Full-day dashboard — online incident response:**

- A* minimizes effective travel time. For edge $e$:

$$
t_e = t_{e,\mathrm{base}} \cdot m_{e,\mathrm{period}} \cdot m_{e,\mathrm{live}}.
$$

- Blocked edges are excluded from A*. An incident updates `NetworkState`, increments its revision, and replans the affected next leg.
- The old path, new path, and updated travel time appear in the event log and route sheet.
- If no path exists, the van becomes explicitly `stuck`; it never teleports through a closure.

Static handling of known v2 schedules is not presented as proof of online response; the live dashboard demonstrates that separately. Replanning is deliberately local to the active next leg. Global reoptimization of all remaining tasks after an incident is future work.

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

## Slide 7 — Verified benchmark v2 results

Configuration: corpus version 2, random seed 42, 250 ms time budget, at most 100 local-search iterations per case. Ours and greedy both use explicit `edge_ids`; automatic-router results are not mixed into this table.

- **1000 cases** and **3000 method runs**: ours, explicit-path supplied greedy, and no-op.
- **0 planner or baseline failures** under the unmodified external evaluator.
- **1000 complete strict solutions** and **1000 complete route sheets** with actual visits and traversals.
- Manifest, all 1000 case checksums, and evaluator SHA-256 verified or recorded.
- Final suite wall time: **129.085 s** in the verification environment.
- Ours versus greedy by distance: **950 better, 50 tied, 0 worse**.
- Ours versus greedy by makespan: **431 better, 72 tied, 497 worse**; mean delta **+2.466 min**.

| Difficulty | Cases | Complete | Ours distance, km | Greedy distance, km | Distance reduction | Ours makespan, min | Greedy makespan, min |
|---|---:|---:|---:|---:|---:|---:|---:|
| Easy | 331 | 331 / 331 | 15.549 | 18.272 | 14.90% | 23.007 | 24.863 |
| Medium | 330 | 330 / 330 | 64.987 | 71.721 | 9.39% | 64.539 | 61.730 |
| Hard | 330 | 330 / 330 | 209.984 | 216.409 | 2.97% | 118.593 | 112.068 |
| Edge | 9 | 9 / 9 | 2.956 | 2.956 | 0.00% | 5.333 | 5.333 |

Only complete solutions contribute to distance/time averages. An incomplete zero-distance no-op is not an improvement over a complete solution.

**Tradeoff to state explicitly:** the search prioritizes distance and uses makespan only as a tie-break. It reduces average distance in every non-tie difficulty group, but average makespan increases on Medium and Hard. No combined score is invented to hide that tradeoff. The supplied greedy is a feasible baseline, not a global optimum; all 1000 published greedy solutions are complete in this run.

## Slide 8 — Representative v2 cases

Every row below is complete with zero unmet target. Both methods use explicit paths evaluated by the same external v2 implementation.

| Case | Method | Distance, km | Makespan, min | Vehicle time, min |
|---|---|---:|---:|---:|
| `easy_daytime_s11` | Ours | 12.27 | 22.37 | 26.47 |
|  | Greedy | 18.30 | 22.96 | 38.20 |
| `edge_closure_detour` | Ours | 4.90 | 8.00 | 11.00 |
|  | Greedy | 4.90 | 8.00 | 11.00 |
| `hard_morning_s63` | Ours | 210.80 | 127.09 | 545.32 |
|  | Greedy | 215.36 | 118.68 | 558.24 |

Talking points:

- On `easy_daytime_s11`, our method improves distance, makespan, and total vehicle time simultaneously.
- On `edge_closure_detour`, the submitted path uses `A_X → X_C → C_D`, avoids the closed `X_D`, and finishes completely in 4.90 km and 8.00 minutes.
- On `hard_morning_s63`, distance falls by 4.56 km but makespan rises by 8.41 minutes. This concrete example demonstrates why distance and makespan must remain separate metrics.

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

- The unmodified external v2 evaluator authoritatively validates benchmark stock, capacity, connectivity, closures, deadlines, completeness, and actual parallel timing.
- The separate full-day engine consistently validates depot return/unload, shared capacity, resource limits, collection, and conservation.
- Explicit-path local search reduces measured distance without any regression against explicit-path greedy on the published corpus.
- A* reacts promptly to live closures and traffic with visible old/new path evidence.
- Full-day inventory continuity, demand conservation, charging, and morning readiness.
- Machine-readable strict solutions and actual-traversal route sheets support inspection and grading.
- Reproducible seed, no runtime dependencies beyond the Python standard library, responsive UI.

### Cons

- No certificate of global allocation or route-order optimality.
- Complete v2 coverage is verified for all 1000 published cases, not guaranteed for arbitrary new inputs; the full-day planner can still return a partial result under scarcity or resource limits.
- Distance-first v2 search can increase makespan; the final run does so in 497 cases.
- Static scheduled-closure handling in v2 does not itself demonstrate online incident response.
- Live incident replanning changes only the active next leg, not all remaining assignments.
- Customer behavior and battery state are aggregate/discrete rather than individual/continuous.
- Full-day domain replay is sequential and its parallel time is hypothetical; v2 parallel makespan is a separate actual evaluator metric.

## Slide 12 — Future work

1. Add exact MILP or CP-SAT solving for small instances and use it to measure heuristic optimality gaps.
2. Reoptimize all remaining assignments after major incidents, with an explicit computation budget.
3. Add individual customer trips, timestamps, and continuous battery consumption.
4. Calibrate demand, traffic, and charging from real operational data.
5. Add persistent multi-user scenario storage and richer benchmark visualizations.
6. Explore explicit multi-objective or makespan-constrained v2 search without sacrificing the verified distance improvements.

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
PYTHONPATH=src SCOOTER_BENCHMARK_ROOT=/path/to/benchmarks_v2 \
  python3 -m unittest discover -s tests -v
```

Run the final benchmark configuration:

```bash
PYTHONPATH=src python3 -m scooter_rebalancing benchmark \
  --cases /path/to/benchmarks_v2/cases \
  --evaluator /path/to/benchmarks_v2/benchmark.py \
  --output results/benchmark
```

Verification completed for this presentation data:

- 32 project Python tests passed, including v2 integration, explicit-path, closure-detour, construction-equivalence, and route-sheet regressions;
- all 12 tests in the unmodified external benchmark v2 package passed;
- all nine published v2 edge-reference cases passed with complete explicit solutions;
- Python compilation and whitespace/error checks passed;
- the v2 manifest and every case SHA-256 matched, and every stop in all 1000 exported solutions carried `edge_ids`;
- desktop and 390 px mobile browser checks passed with no horizontal overflow;
- route-sheet expansion and a visible road-closure replanning event were observed;
- browser console contained zero errors and zero warnings;
- full-day execution completed with the exact values above.
