# Scooter Rebalancing System Architecture

> Status: independent hackathon implementation.
>
> This document is the development reference. A change to a module boundary, execution rule, objective, or public contract must update this document in the same change.

## 1. Architectural decision

The product is a **modular monolith** written in Python. It solves the hackathon problem directly: charged-scooter shortages and surpluses become transport missions, vans receive feasible ordered routes, A* computes road paths, and a discrete simulator executes the result through a complete operating day.

The application has no optional solver mode and no external execution authority. The same internal contracts are used by planning, validation, simulation, metrics, the command-line interface, and the browser dashboard.

```text
Road-scenario JSON
       │
       ▼
GraphLoader ──► immutable Scenario + RoadNetwork
       │                    │
       │                    ▼
       │              MissionBuilder
       │                    │ transfer and collection missions
       │                    ▼
       │              RegretInsertion ──► feasible initial Plan
       │                    │
       │                    ▼
       │              TabuSearch ───────► improved feasible Plan
       │                    ▲                    │
       │                    │ replay             │
       │                    ▼                    ▼
       │              ExecutionEngine ◄──── A* GraphRouter
       │                    │                    ▲
       │                    ▼                    │
       │              Metrics + routes      NetworkState
       │                    │                    │
       └──────────────► DaySimulation ◄──────────┘
                             │
                             ▼
                    REST API + browser dashboard
```

## 2. Design principles

1. **One domain model.** Planning and live execution use the same stock, capacity, distance, shift, and service-time rules.
2. **Immutable inputs.** `Scenario`, `StationSpec`, `TruckSpec`, and `RoadNetwork` are never edited by a solver.
3. **Feasibility by replay.** Every proposed plan is executed by `execute_plan()` before it can become an incumbent.
4. **Persistent day state.** Station stock, depot stock, traffic, and blocked roads survive period boundaries.
5. **Deterministic search.** A fixed random seed and fixed iteration limit reproduce a plan; the wall-clock budget only limits additional work.
6. **Presentation is separate.** The UI renders `SimulationView` and never chooses missions, quantities, or paths.
7. **Honest quality claims.** Tabu Search is a time-bounded heuristic; it does not certify a globally optimal allocation or route order.

## 3. Core contracts

Distance is measured in kilometres, time in minutes, and scooter quantities in non-negative integers. Place, station, truck, node, and edge identifiers are strings. `depot` is the reserved depot place identifier.

```python
@dataclass(frozen=True)
class Scenario:
    id: str
    period: str
    depot_place_id: str
    places: dict[str, Place]
    stations: dict[str, StationSpec]
    trucks: dict[str, TruckSpec]
    service_minutes_per_scooter: float
    weights: ScoreWeights
```

A station supplies `available` charged scooters, `low_battery` scooters, a charged-stock `target`, and `collection_required`. A truck supplies `capacity`, `max_distance_km`, and `shift_minutes`.

A plan contains only domain decisions:

```python
@dataclass(frozen=True)
class Stop:
    place_id: str
    pickup: int = 0
    drop: int = 0
    collect: int = 0

@dataclass(frozen=True)
class TruckRoute:
    truck_id: str
    stops: list[Stop]

@dataclass(frozen=True)
class Plan:
    routes: list[TruckRoute]
```

A route starts empty at the depot. Explicit intermediate depot stops unload all remaining cargo. If the final stop is not the depot, execution adds the final return and unloading automatically. Charged and low-battery cargo share truck capacity.

`NetworkState` contains the period identifier, blocked edge IDs, live traffic multipliers, and a revision. A revision change invalidates cached paths.

`SolverConfig` contains `random_seed`, `time_budget_ms`, and `max_iterations`.

## 4. Input adapter

`GraphLoader` reads one self-contained JSON document containing:

- graph nodes and directed or bidirectional weighted edges;
- base travel time and optional period multipliers for each edge;
- the depot and its node;
- station inventory, targets, collection requirements, and node assignments;
- truck capacities and resource limits;
- optional objective weights;
- an optional four-period `day_schedule`.

The loader validates types, identifiers, connectivity references, non-negative inventory, positive truck capacity, and collection requirements. It returns `LoadedScenario`, which combines the immutable scenario, road network, and unmodified source dictionary.

Only this road-graph format belongs to the product input contract.

## 5. Independent planning algorithm

### 5.1. Mission construction

For station $i$, let $A_i$ be available charged stock, $T_i$ its target, and $L_i$ its low-battery stock. The builder derives:

$$
S_i=\max(0,A_i-T_i),
\qquad
D_i=\max(0,T_i-A_i),
\qquad
C_i=\min(L_i,\text{collection required at }i).
$$

A **transfer mission** moves an integer quantity from one surplus station to one deficit station. A **collection mission** brings low-battery scooters from one station to the depot. Quantities never exceed the remaining surplus, deficit, collection requirement, or the largest truck capacity.

Mission allocation uses **regret-2 source selection**. For every remaining deficit, the builder computes the best and second-best surplus source by depot-to-source-to-deficit-to-depot travel cost per scooter. It prioritizes the deficit with the largest difference:

$$
\operatorname{regret}_d=c_{d,2}-c_{d,1}.
$$

A large regret means that postponing the deficit may lose its only inexpensive source. Missing second choices receive a large finite priority rather than infinity. Collection missions are then added in station order. This stage chooses transport work, not road paths or final route order.

### 5.2. Regret-based feasible insertion

`RegretInsertion` schedules missions without breaking any constraint. Each unscheduled mission is represented as an independent depot-to-depot trip:

- transfer: `pickup at source → drop at destination → depot`;
- collection: `collect at station → depot`.

For every mission, the constructor tries insertion at every trip position of every truck route. Each candidate is replayed by the execution engine. Feasible insertions are ranked by their increase in the objective value.

The scheduler selects the mission with the largest difference between its best and second-best feasible insertion. If only one insertion exists, that mission receives high priority because it has the least scheduling flexibility. The selected mission is inserted at its best position. Missions with no feasible insertion remain unscheduled, so the result can be an explicit feasible partial plan under scarce vehicles or resources.

If there are no trucks or no missions, the planner returns an empty plan.

### 5.3. Tabu Search improvement

`TabuSearch` starts from the best feasible inserted plan and improves trip order and truck assignment. Its neighborhood contains:

- **relocate** — move one trip to another position or truck;
- **exchange** — exchange two trips;
- **segment reversal** — reverse a consecutive sequence on one truck;
- **chain merge** — join two trips while removing their shared intermediate depot stop.

Every candidate is replayed. Infeasible candidates are discarded. Each accepted move records a compact move attribute in a fixed-length tabu list. A tabu move is skipped unless its objective is better than the best objective found so far; this is the **aspiration criterion**.

Unlike probabilistic annealing, each iteration selects the best admissible candidate in the generated neighborhood, even when it is temporarily worse than the current plan. A separate best-so-far plan prevents degradation of the returned solution. Tenure depends on the seeded random generator and the number of trucks. Search stops at the iteration or wall-clock limit.

### 5.4. Objective

`Objective` converts a feasible execution into metrics and minimizes:

$$
V=100U+50C+D+10^{-7}T_{\max},
$$

where $U$ is unmet target demand, $C$ is unfulfilled mandatory collection, $D$ is total route distance, and $T_{\max}$ is the largest individual route duration. Input weights may replace $100$, $50$, and $1$.

The tiny time term is only a deterministic tie-break. Service coverage dominates distance, while distance dominates makespan. The formula is internal to this product and is not an assertion of global optimality.

`TabuPlanner` is the default `Planner` implementation. `DefaultPlanner` is a short alias for callers that accept the planner protocol.

## 6. A* road routing

`GraphRouter` answers path queries but never selects stations or scooter quantities. For an edge $e$, effective travel time is:

$$
t_e=t_{e,\mathrm{base}}\cdot m_{e,\mathrm{period}}\cdot m_{e,\mathrm{live}}.
$$

Blocked edges are excluded. A* minimizes total effective travel time using:

$$
f(n)=g(n)+h(n),
$$

where $g(n)$ is elapsed travel time and $h(n)$ is straight-line coordinate distance to the target divided by the maximum available coordinate speed. The speed bound makes the heuristic admissible. Returned `PathResult` contains ordered node IDs, edge IDs, declared distance, travel time, and the network revision.

`CachedRouter` memoizes repeated queries by origin, destination, and network revision. During an incident, only the affected next leg is recomputed. If no path exists, execution reports a visible `stuck` state instead of moving through a blocked edge.

## 7. Execution and validation

`execute_plan(scenario, plan, router, network_state)` is the single authority for route feasibility. It applies station actions in this order:

```text
drop → pickup → collect
```

It checks known trucks and places, non-negative action quantities, station stock, common truck capacity, maximum distance, shift duration, and service time. Intermediate and final depot visits unload charged and low-battery cargo into depot inventory.

`ExecutionResult` contains feasibility, violations, final station and truck state, completed route sheets, path legs, and an event log. A planner candidate that produces any violation is rejected. The planner returns the best feasible empty, partial, or complete plan found before its budget expires.

## 8. Full-day simulation

`DaySimulation` composes four independently planned periods while preserving inventory and incidents:

| Period | Time | Operation |
|---|---|---|
| Morning | 07:00–10:00 | Rebalance initial stock, then apply demand |
| Daytime | 10:00–17:00 | Replan from carried stock and traffic, then apply demand |
| Evening | 17:00–22:00 | Rebalance return flow, then apply demand |
| Night | 22:00–07:00 | Charge and distribute depot stock, collect low-battery scooters, then charge collected stock |

Before each period, the coordinator derives a fresh immutable `Scenario`. It never edits a previous period's input. Vans start empty at the depot for each new plan; station and depot inventories remain continuous.

Customer movement is an aggregate conserved transition. For charged stock $A_i$, low-battery stock $L_i$, rentals $r_i$, charged returns $c_i$, and low-battery returns $l_i$:

$$
A_i'=A_i-r_i+c_i,
\qquad
L_i'=L_i+l_i,
$$

with

$$
\sum_i r_i=\sum_i c_i+\sum_i l_i.
$$

Demand is applied atomically after route metrics are finalized. If any station lacks stock, the period enters `demand_blocked` and no partial demand transition occurs.

Depot charging conserves scooter counts. Distribution uses configured station weights and largest-remainder rounding. The final view compares stock with the next Morning targets.

## 9. Metrics and time semantics

For route durations $T_v$:

$$
T_{\mathrm{sum}}=\sum_v T_v,
\qquad
T_{\max}=\max_v T_v.
$$

The live domain executes routes sequentially. **Fleet time** is $T_{\mathrm{sum}}$. **Parallel time** is the sum of per-period $T_{\max}$ values and describes hypothetical parallel vans within each sequential period. It is not the actual sequential replay duration.

`Metrics` reports unmet target, uncollected scooters, coverage, total distance, fleet time, makespan, internal objective score, and planning runtime. Metrics never mutate execution state.

## 10. Application and visualization

`solve_file()` wires `GraphLoader`, `GraphRouter`, `TabuPlanner`, execution, and metrics. `ApplicationService` owns thread-safe interactive state and exposes two uses of the same planner:

- **current slot** — solve and execute one immutable scenario;
- **full day** — let `DaySimulation` invoke the planner before every period.

The standard-library HTTP server exposes scenario loading, solve, start, step, reset, road blocking/reopening, and traffic changes. The browser receives a ready-to-render `SimulationView` containing stations, trucks, paths, events, route sheets, period data, inventory, and metrics.

Active-path arrowheads are a read-only SVG projection of ordered path nodes. They do not influence routing and do not imply parallel execution. Root static assets mirror `src/scooter_rebalancing/static/`; changes must keep both copies synchronized and advance the service-worker cache version.

## 11. Error handling

- `InvalidInputError` — malformed scenario or schedule;
- `NoPathError` — no available route between two places;
- `InvalidPlanError` — invalid domain solution;
- `SolverTimeout` — reserved for failure to return even an initial feasible result.

An unreachable planning candidate is excluded rather than crashing the whole solve. A live unreachable active leg becomes `stuck`. Errors returned by the HTTP API are explicit JSON responses.

## 12. Verification requirements

A change is complete only when:

- all unit and integration tests pass without external resources;
- planning is feasible, reproducible, and leaves inputs unchanged;
- empty, partial, multi-trip, and merged-route cases are covered;
- known road paths, blocked edges, traffic multipliers, and incident replanning are covered;
- a complete day conserves all scooters and reaches next-Morning readiness when resources permit;
- solve and both simulation modes use `TabuPlanner`;
- the dashboard works with no solver-specific branches;
- documentation, route sheets, and metric meanings match the implementation;
- no result is described as a guaranteed global optimum.

## 13. Optional third-party comparison boundary

The independent product does not import or execute `third_party/benchmarks_v2/`. That directory is an unchanged external resource, not a product module. All compatibility logic lives in `comparison/benchmark_v2_adapter.py`; neither the external source nor the independent core is modified to fit the other.

The supported comparison uses **automatic-router mode** for both sides. The adapter exports station stops and pickup/drop quantities without `edge_ids`. The unchanged external evaluator chooses every path, applies timed closures, checks each truck's actual start and deadline, and produces every reported comparison metric. Explicit-path measurements belong to a separate evaluation and are never mixed into this table.

The adapter owns the semantic translation: zero collection and service time, no-return planning cost, individual external starts approximated by the best start during planning, and removal of synthetic depot stops during export. The external evaluator remains the final authority. A deadline or feasibility failure is reported rather than silently repaired.

Only `complete` solutions with zero unmet target are eligible for distance or makespan quality comparisons. The external `makespan_minutes` is parallel completion time and is not interchangeable with the product's sequential fleet time. Runtime reports separate plan generation from evaluator replay.

This boundary is optional. Core tests, application startup, current-slot solving, full-day simulation, and visualization remain fully functional when the third-party directory and `comparison/` are absent.

The supplied corpus is restored locally from its original archive and is not duplicated in the GitHub source tree. `third_party/README.md` records the archive and evaluator hashes. `comparison/run_suite.py` writes the complete per-case measurement report; `docs/presentation-summary.json` contains the compact aggregate evidence used for presentation charts. Quality aggregates include only paired-complete cases, while completion and runtime aggregates cover the full corpus.
