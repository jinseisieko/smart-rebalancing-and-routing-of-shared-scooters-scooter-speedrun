# Scooter Rebalancing System Architecture

> Status: implemented architecture for the hackathon prototype.
>
> This document defines the independent modules, their contracts, and the implemented full-day extension. It is the development reference: changes that affect these boundaries or invariants must update this document in the same commit.

## Contents

1. [Core architectural decision](#1-core-architectural-decision)
2. [High-level overview](#2-high-level-overview)
3. [Interaction rules](#3-interaction-rules)
4. [Modules and contracts](#4-modules-and-contracts)
5. [Main workflows](#5-main-workflows)
6. [User interface API](#6-user-interface-api)
7. [Work distribution](#7-work-distribution)
8. [Implementation sequence](#8-implementation-sequence)
9. [Definition of done](#9-definition-of-done)

## 1. Core architectural decision

Use a **modular monolith**, not microservices. All algorithmic modules run inside one Python application and communicate through typed functions and immutable data structures. JSON is used at external boundaries: benchmark files, road-network files, API payloads, and stored results.

Module independence means that:

- each module can be tested without the other implementations;
- it depends only on agreed contracts;
- it can be replaced without rewriting the entire project;
- it does not use global mutable state.

The current version-2 benchmark and the original full-day demonstration have deliberately separate execution semantics:

- **Benchmark v2:** `GraphV2Planner + WeightedGraphRouter + export_v2_solution()`, validated by the unmodified external `validate_case()` and `evaluate()`. It uses directed weighted graphs, arbitrary van starts, scheduled closures, parallel time-ordered replay, explicit `edge_ids`, no mandatory depot return, and no low-battery collection field.
- **Full-day dashboard:** `GraphLoader + HeuristicPlanner + GraphRouter + Simulation`. It retains the original depot, collection, sequential execution, customer-demand, charging, and next-morning contracts.
- `BenchmarkLoader + EuclideanRouter` remains only as legacy version-1 compatibility code; it is not used by the current benchmark runner.

This separation prevents v2 from inheriting obsolete v1 depot-return, service-time, score, or sequential-route assumptions. The full-day dashboard remains an orchestration layer around its original shared components.

## 2. High-level overview

```text
Benchmark v2 JSON ─► validate_case() ─► GraphV2Planner ─► stop allocation
       │                                      │
       │                                      ▼
       │                         WeightedGraphRouter: static + entry-time paths
       │                                      │
       │                                      ▼
       │                         strict JSON with explicit edge_ids per stop
       │                                      │
       └──────────────────────────────► external evaluate()
                                              │
                         solutions + actual traversals + route sheets

Full-day graph JSON ─► GraphLoader ─► Scenario ─► HeuristicPlanner ─► Plan
                                                 ▲                    │
                                      GraphRouter┘                    ▼
                                                 ▲               Execution Engine
                                      NetworkState                  │
                                                 ▲                  ▼
                                      incidents / traffic      Simulation + Metrics
                                                                      │
                                                                 Demo / UI
```

The full-day extension composes that vertical slice four times while preserving inventory and road incidents:

```text
Graph JSON + day_schedule
  → DaySimulation.start()
  → prepare Morning Scenario from current stock → Planner → Simulation
  → finalize pre-demand metrics → apply conserved customer demand
  → prepare Daytime from carried stock and NetworkState → Planner → Simulation
  → finalize pre-demand metrics → apply conserved customer demand
  → prepare Evening from carried stock and NetworkState → Planner → Simulation
  → finalize pre-demand metrics → apply conserved customer demand
  → charge depot stock → weighted station distribution
  → prepare Night with collect-all-low targets → Planner → Simulation
  → finalize pre-demand metrics → apply conserved customer demand
  → charge night-collected stock → DAY COMPLETE / next-morning view
```

Core entities:

- `Scenario` — immutable input data for one solve or one full-day period;
- `Plan` — the planner output: routes and stop actions;
- `NetworkState` — traffic conditions and blocked roads;
- `ExecutionState` — changing stock, truck loads, and truck positions;
- `ExecutionResult` — the result of executing a plan;
- `Metrics` — quality and performance measurements;
- `DemandProfile`, `DayPeriod`, and `DaySchedule` — typed full-day configuration;
- `DaySimulation` — persistent inventory, network, period, history, and charging state.

Responsibility boundaries:

- the planner does not render the map;
- the UI does not optimize routes or decide stock movements;
- the benchmark adapter contains no optimization algorithm;
- execution does not select tasks;
- routing does not decide which stations to visit;
- `DaySimulation` derives period inputs and orchestrates transitions, but delegates route choice to `Planner`, pathfinding to `Router`, and stop execution to `Simulation`;
- directional arrows are a read-only UI projection of `PathResult`; they never change routing or execution.

## 3. Interaction rules

### Units

- distance — kilometres, `float`;
- time — minutes, `float`;
- full-day schedule times — minutes from midnight; Night ends at minute 1860, equivalent to 07:00 on the next day;
- legacy v1 benchmark coordinates — kilometres; v2 locations are graph node IDs;
- scooter counts — non-negative `int`;
- speed — km/h;
- identifiers — strings;
- `depot` — reserved depot identifier.

### Shared invariants

1. `Scenario` and the source JSON are never modified while solving.
2. The order of `Plan.routes` is significant for the full-day simulator, which executes routes sequentially. Benchmark v2 uses its own solution contract and replays vans in parallel time order.
3. Full-day trucks start empty at the depot and must return there for each executed plan; v2 trucks instead start at their supplied `start_node_id` and need not return.
4. Full-day charged and low-battery scooters share truck capacity.
5. Full-day station actions are applied in the order `drop → pickup → collect`; v2 permits only `pickup` and `drop`, both instantaneous.
6. Remaining full-day cargo is unloaded automatically at the depot and included in service time; v2 has no service-time field.
7. The full-day planner returns either a feasible plan or the best feasible partial plan found. The v2 optimizer retains only complete improving candidates after its initial construction.
8. A global scooter shortage is not a program error.
9. Identical inputs, network states, and random seeds must produce reproducible results.
10. Every benchmark v2 solution is checked by the unmodified external `validate_case()` and `evaluate()` with explicit paths. The full-day planner continues to use our execution model; v2 does not pass through that incompatible engine.
11. Each full-day period receives a newly derived immutable `Scenario`; the previous period's `Scenario` is never edited.
12. Charged and low-battery station stock, depot inventory, blocked edges, and live traffic multipliers survive period boundaries.
13. Customer demand is an atomic aggregate transition after rebalancing. It neither creates nor destroys scooters and never partially applies a period when stock is insufficient.
14. Per-period metrics are finalized before customer demand; cumulative day metrics aggregate those period results.
15. Full-day orchestration reuses `Planner` and `Simulation`; it must not bypass stock, capacity, distance, shift, or conservation validation.
16. A v2 solution contains only `routes`; each route contains only `truck_id` and `stops`; each stop contains only `station_id`, optional nonzero `pickup`/`drop`, and mandatory `edge_ids`. An empty edge list denotes a stop at the current node.
17. V2 quality comparisons require complete solutions first. Distance is the primary quality measure and makespan is reported separately; no combined score is invented.

### Errors

Use distinct error types:

- `InvalidInputError` — malformed scenario or malformed `day_schedule`;
- `NoPathError` — no route exists between two places;
- `InvalidPlanError` — the solution violates constraints;
- `SolverTimeout` — reserved for the case where not even an initial feasible plan can be returned.

A `NoPathError` for one candidate must not crash the entire scenario. The planner excludes that candidate and continues. During live execution, an unreachable active leg produces a visible `stuck` state instead of teleporting a van.

If aggregate demand exceeds a station's available charged stock, full-day execution enters `demand_blocked` and leaves the period's stock unchanged.

## 4. Modules and contracts

### 4.1. `core` — shared types

This is the only module on which almost all other modules depend. It contains data structures, identifiers, errors, and `Protocol` interfaces, but no algorithms.

```python
@dataclass(frozen=True)
class ScoreWeights:
    unmet_target: float
    uncollected: float
    distance_km: float


@dataclass(frozen=True)
class Place:
    id: str
    x_km: float
    y_km: float
    node_id: str | None  # Full-day graph node; None for legacy v1 Euclidean cases


@dataclass(frozen=True)
class StationSpec:
    id: str
    place_id: str
    kind: str
    available: int
    low_battery: int
    target: int
    collection_required: int


@dataclass(frozen=True)
class TruckSpec:
    id: str
    capacity: int
    max_distance_km: float
    shift_minutes: float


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

Solution representation:

```python
@dataclass(frozen=True)
class Stop:
    place_id: str
    pickup: int = 0   # Pick up charged scooters
    drop: int = 0     # Drop off charged scooters
    collect: int = 0  # Collect low-battery scooters


@dataclass(frozen=True)
class TruckRoute:
    truck_id: str
    stops: list[Stop]


@dataclass(frozen=True)
class Plan:
    routes: list[TruckRoute]
```

`Plan` does not include metrics, graph paths, comments, or solver settings. It supports the legacy v1 exporter and the full-day execution engine. Benchmark v2 uses a separate stop-only dictionary until `export_v2_solution()` attaches explicit paths, so v2 never inherits the full-day `collect` action. Full-day timeline data, charging state, and UI presentation state likewise remain outside `Plan`.

### 4.2. `adapters.input` — scenario loaders

Responsibility: convert external JSON into `Scenario` without implementing algorithms.

```python
class ScenarioLoader(Protocol):
    def load(self, path: Path) -> LoadedScenario:
        ...


@dataclass
class LoadedScenario:
    scenario: Scenario
    road_network: RoadNetwork | None
    raw_source: dict | None
```

Implementations:

- `BenchmarkLoader`: legacy v1 Euclidean cases only; the current benchmark runner rejects this version;
- `GraphLoader`: reads full-day stations, nodes, edges, lengths, travel times, traffic settings, and station-to-node assignments.

Both loaders return the same legacy/full-day `LoadedScenario` contract. Benchmark v2 deliberately keeps its raw typed-by-validation case dictionary because its fields and execution semantics do not fit `Scenario`. The external `validate_case()` is the authority for the v2 schema. For a full-day graph scenario, `raw_source` preserves the optional `day_schedule` object; `simulation.schedule` validates and types it when the day starts. Benchmark v2 JSON requires no full-day extension.

### 4.3. `routing` — distances, paths, and replanning

This module answers only one question: how to travel from place A to place B, and how long it takes.

```python
@dataclass(frozen=True)
class NetworkState:
    period: str
    blocked_edges: frozenset[str]
    traffic_multipliers: dict[str, float]
    revision: int


@dataclass(frozen=True)
class PathResult:
    origin_place_id: str
    destination_place_id: str
    place_ids: list[str]
    edge_ids: list[str]
    distance_km: float
    travel_minutes: float
    network_revision: int


class Router(Protocol):
    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        ...

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        ...
```

Implementations:

- `EuclideanRouter` — straight-line distance for legacy v1 cases;
- `GraphRouter` — A* over the full-day road graph with traffic and road-closure support;
- `WeightedGraphRouter` — Dijkstra over directed v2 edges, with static fastest paths for allocation and time-dependent earliest-arrival paths for explicit export.

`revision` increases after every full-day network change and at later full-day period preparation. It can be used to detect stale paths and distance matrices. Blocked edges are excluded from A*. The full-day effective edge time is its base time multiplied by its period and live traffic multipliers.

For benchmark v2, an edge is available only if its scheduled closure time is later than the actual entry minute. A van already on an edge may finish it. `path_at(source, target, departure)` therefore minimizes arrival time using the period weight and all closures known at each reached node. An empty edge list is emitted when source and target are the same node. This static scheduled-event handling is not represented as proof of online replanning.

Replanning is local:

```python
router.shortest_path(current_place, next_stop_place, new_network_state)
```

Reoptimizing every task after an incident is optional future functionality, not part of the current prototype.

### 4.4. `planner` — rebalancing optimization

The package has two deliberately different planning contracts. Both use the same reproducible `SolverConfig`, but neither applies the other pipeline's execution rules.

```python
@dataclass(frozen=True)
class SolverConfig:
    random_seed: int
    time_budget_ms: int
    max_iterations: int
```

#### Full-day `Planner`

```python
class Planner(Protocol):
    def plan(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
    ) -> Plan:
        ...
```

Its responsibilities are to calculate surpluses, deficits, and mandatory collection tasks; assign tasks and quantities to trucks; choose station order; insert intermediate depot visits; and improve a feasible solution within the available time.

Module constraints:

- never modifies `Scenario`;
- accesses roads only through `Router`;
- does not access files, the UI, or the console;
- returns an empty plan when no trucks are available;
- returns a partial solution when full coverage is impossible;
- returns the best feasible plan found when the time budget expires.

Internal components:

- `TaskBuilder` — surpluses, deficits, and collection tasks;
- `ConstructionHeuristic` — fast feasible multi-trip construction with two independent deterministic priorities: weighted score gain per distance and distance per moved/collected scooter;
- `HeuristicPlanner` — replays both initial plans and selects the feasible candidate with the lower objective value before improvement;
- `LocalSearch` — Simulated Annealing over trip order and truck assignment, with swap, move, reverse, and merge operators;
- `Objective` — full-day objective evaluation with a small makespan tie-break.

The merge operator concatenates two depot-to-depot trips while removing their shared intermediate depot stop. It can combine trips on one truck or move work between trucks. Every generated candidate is replayed by `execute_plan()`; an infeasible merge is discarded. Merge is included twice in the operation tuple so that the search samples this useful neighborhood more frequently.

The full-day and legacy-v1 internal objective is:

$$
\operatorname{score}=100U+50C+D,
$$

where $U$ is unmet target demand, $C$ is unfulfilled mandatory collection, and $D$ is total distance. Lower values are better. Maximum route duration may be used as a secondary criterion when scores are equal. This is not the current v2 comparison score; v2 defines no such combined score.

`DaySimulation` calls this planner before every period with carried stock and period-specific targets. The planner remains unaware of timeline rendering, customer-demand application, and charging.

#### Benchmark v2 `GraphV2Planner`

```python
StopSolution = dict[str, Any]
Evaluation = Callable[[StopSolution], tuple[dict[str, Any], dict[str, Any]]]

class GraphV2Planner:
    def construct(self, case: dict[str, Any]) -> StopSolution: ...
    def optimize(
        self,
        case: dict[str, Any],
        config: SolverConfig,
        evaluate: Evaluation,
    ) -> tuple[dict[str, Any], dict[str, Any]]: ...
```

For station $i$, available stock is $A_i$ and target stock is $T_i$. Surplus and deficit are:

$$
S_i=\max(0,A_i-T_i),
\qquad
D_i=\max(0,T_i-A_i).
$$

`construct()` creates pickup/drop job pairs. Deficits are processed in deterministic order. For each candidate source and truck, static fastest paths estimate the approach and delivery. The selected job minimizes earliest delivery and then distance per moved scooter; the quantity is limited by source surplus, remaining deficit, and truck capacity. This construction reproduces the supplied greedy stop allocation on all 1000 published v2 cases, which is an empirical regression property rather than a guarantee for arbitrary inputs.

`optimize()` first tries systematic whole-route swaps, then seeded randomized job swap, job move, job reversal, and whole-route swap within the iteration and wall-clock budgets. The evaluation callback exports actual time-dependent `edge_ids` and invokes the unchanged external evaluator for every candidate. A candidate replaces the incumbent only when:

1. it is complete while the incumbent is not; or
2. both are complete and distance decreases; or
3. both are complete, distance is equal within $10^{-9}$ km, and makespan decreases.

Incomplete candidates never improve an incomplete incumbent. This makes completeness a hard acceptance condition after construction, distance the primary objective, and makespan a tie-break rather than a hidden combined score.

Both planners are time-bounded heuristics, not exact global optimizers. Neither certifies minimum distance or an optimal zone order. Known-route tests and corpus comparisons provide regression and empirical evidence only.

### 4.5. `execution` — shared execution and validation model

Responsibility: execute a full-day or legacy `Plan` under those pipelines' shared rules and calculate the resulting final state. Benchmark v2 is executed exclusively by the external evaluator instead.

The full-day planner, simulator, and tests all use this model so that capacity, stock, and time constraints are not implemented in three different ways.

```python
@dataclass
class StationRuntime:
    available: int
    low_battery: int
    collected: int


@dataclass
class TruckRuntime:
    id: str
    place_id: str
    load_ready: int
    load_low: int
    distance_used_km: float
    minutes_used: float


@dataclass
class ExecutionState:
    stations: dict[str, StationRuntime]
    trucks: dict[str, TruckRuntime]
    completed_routes: list[CompletedRoute]
    events: list[ExecutionEvent]
```

Static validation:

```python
def execute_plan(
    scenario: Scenario,
    plan: Plan,
    router: Router,
    network_state: NetworkState,
) -> ExecutionResult:
    ...
```

`ExecutionResult` contains feasibility, violations, final stock, route metrics, and an operation log. `ExecutionState` additionally tracks charged and low-battery depot inventory created by intermediate and final unloading. `DaySimulation` collects this inventory at period finalization; it does not reimplement stop semantics.

### 4.6. `simulation` — dynamic and full-day demonstration

The package contains three cooperating layers:

- `service.py` — one independently planned scenario and its sequential live route execution;
- `schedule.py` — validated typed full-day configuration;
- `day.py` — persistent four-period orchestration around `service.py`.

#### Single-period live execution

`Simulation` uses `ExecutionState` and adds road events:

```python
@dataclass(frozen=True)
class RoadBlocked:
    edge_id: str


@dataclass(frozen=True)
class TrafficChanged:
    edge_id: str
    multiplier: float
```

Interface:

```python
class Simulation:
    def start(
        self,
        scenario: Scenario,
        plan: Plan,
        network_state: NetworkState | None = None,
    ) -> SimulationView: ...
    def step(self) -> SimulationView: ...
    def block_edge(self, edge_id: str) -> SimulationView: ...
    def unblock_edge(self, edge_id: str) -> SimulationView: ...
    def change_traffic(self, edge_id: str, multiplier: float) -> SimulationView: ...
    def reset(self) -> None: ...
```

`route_index` identifies the one active route. A later route starts only after the previous route has returned to the depot and unloaded. This is actual sequential domain execution, not only a sequential animation of a parallel result.

Events occur between leg traversals. Logically, a truck is located at a node, while the UI presents the active leg. This removes ambiguity around blocking an edge while a truck is halfway along it.

After a road closure or traffic change:

1. update `NetworkState` and increment its `revision`;
2. identify whether the active preview is affected;
3. run A* again for the affected next leg, or retry a stuck leg after reopening;
4. recalculate its distance and time;
5. record the old and new paths in the event log;
6. if no path exists, mark the truck as `stuck` instead of teleporting it.

One `step()` executes either one station stop or the implicit final return. Completed route metrics remain attached to their truck when execution advances to the next route.

#### Full-day schedule contracts

```python
@dataclass(frozen=True)
class DemandProfile:
    target: int
    collection_required: int
    rentals: int
    returns_charged: int
    returns_low: int


@dataclass(frozen=True)
class DayPeriod:
    id: str
    label: str
    start_minute: int
    end_minute: int
    stations: dict[str, DemandProfile]
    collect_all_low: bool = False


@dataclass(frozen=True)
class DaySchedule:
    periods: list[DayPeriod]
    charging_return_weights: dict[str, float]
```

`parse_day_schedule()` enforces:

- exactly four ordered periods: Morning 07:00–10:00, Daytime 10:00–17:00, Evening 17:00–22:00, and Night 22:00–07:00;
- a demand profile for every scenario station in every period;
- non-negative integer counts;
- `rentals <= target` for each station profile;
- conservation of customer movements within each period;
- known station IDs and a positive total for `charging_return_weights`.

For station $i$, let $A_i$ and $L_i$ be charged and low-battery stock before customer demand. Let $r_i$ be rentals, $c_i$ be charged returns, and $l_i$ be low-battery returns. The aggregate transition is:

$$
A_i' = A_i - r_i + c_i,
\qquad
L_i' = L_i + l_i.
$$

The schedule is valid only when:

$$
\sum_i r_i = \sum_i c_i + \sum_i l_i.
$$

This models conserved zone-level demand, not individual customers, origin–destination paths, timestamps, or continuous battery drain.

#### `DaySimulation` orchestration

```python
class DaySimulation:
    def __init__(
        self,
        loaded: LoadedScenario,
        router: Router,
        planner: Planner | None = None,
        config: SolverConfig | None = None,
    ): ...
    def start(self) -> SimulationView: ...
    def step(self) -> SimulationView: ...
    def block_edge(self, edge_id: str) -> SimulationView: ...
    def unblock_edge(self, edge_id: str) -> SimulationView: ...
    def change_traffic(self, edge_id: str, multiplier: float) -> SimulationView: ...
    def reset(self) -> None: ...
```

Persistent coordinator state includes:

- `schedule` and `period_index`;
- `active`, the current period's `Simulation`;
- `stocks`, the authoritative charged/low-battery station inventory between periods;
- `depot_ready` and `depot_low`;
- `network_state`, including blocked edges and live traffic multipliers;
- `period_results`, `history`, `current_metrics`, and `charged_today`;
- `status`, `phase`, and `awaiting_transition`.

Period preparation uses `dataclasses.replace()` to derive a fresh `Scenario`. For each station it copies carried charged and low-battery stock and applies the period target. Collection demand is the configured mandatory amount limited by available low-battery stock, except Night with `collect_all_low=True`, which requests every remaining low-battery scooter.

The coordinator then preserves the active network incidents, updates the period and revision, invokes the shared planner, and starts a fresh single-period `Simulation`. Each period therefore starts with empty vans at the depot while station and depot inventories remain continuous.

When that `Simulation` completes:

1. capture station stock and newly unloaded depot inventory;
2. calculate and store period metrics before customer demand;
3. preserve route events in full-day history;
4. enter `period_completed` with `awaiting_transition=True`.

The next `step()` applies customer demand atomically. If any station lacks sufficient charged stock, the coordinator enters `demand_blocked` without applying a partial transition. Otherwise it either advances to the next period or completes the day.

Before Night preparation, `_charge_depot(distribute=True)` moves all `depot_low` scooters into `depot_ready`, increments `charged_today`, and distributes all ready depot stock using `charging_return_weights`. Integer allocation uses largest-remainder rounding, so distribution conserves the exact scooter count. Night then collects remaining low-battery station stock.

After Night demand, `_charge_depot(distribute=False)` charges night-collected low-battery stock and retains it as `depot_ready`. The final view substitutes Morning targets and recomputes displayed deficits, so the map reports next-morning readiness rather than Night pre-demand targets.

A full-day `step()` therefore advances either one active route stop/final return or one period transition. Live mode repeatedly calls this same method; there is no separate accelerated execution path.

### 4.7. `metrics` — quality measurements

The internal `Metrics` type accepts a full-day `ExecutionResult` and never changes execution state. Benchmark v2 metrics are authoritative dictionaries returned by the external evaluator rather than instances of this internal type.

```python
@dataclass(frozen=True)
class Metrics:
    unmet_target: int
    uncollected: int
    target_coverage: float
    collection_coverage: float
    total_distance_km: float
    total_vehicle_minutes: float
    makespan_minutes: float
    score: float
    runtime_ms: float
```

Total vehicle time and overall completion time must remain distinct:

$$
T_{\text{sum}}=\sum_v T_v,
\qquad
T_{\max}=\max_v T_v.
$$

For benchmark v2, `vehicle_minutes` corresponds to $T_{\text{sum}}$ and `makespan_minutes` corresponds to actual parallel elapsed completion time. The evaluator replays all vans together in actual time order, including scheduled closures and deadlines. Its result also includes `complete`, `unmet_target`, `target_coverage`, `reroute_count`, `final_stock`, and actual route visits/traversals. There is no v1-style score or mandatory-collection metric in v2 output.

The full-day live simulator instead executes routes sequentially, so its actual sequential completion time is $T_{\text{sum}}$. Its reported per-period makespan $T_{\max}$ describes hypothetical parallel completion of the same route durations. Total distance and total vehicle time do not depend on parallelism. Cumulative full-day distance, vehicle time, unmet target, uncollected count, and internal score aggregate the finalized period metrics.

Full-day `day_metrics.parallel_minutes` combines the per-period makespans, including the active period's live value:

$$
T_{\text{parallel}}=\sum_p \max_v T_{p,v}.
$$

Periods remain sequential, while vans are treated as parallel only within each period for this hypothetical measurement. Therefore $T_{\text{parallel}} \leq T_{\text{sum}}$ for the day. The existing `day_metrics.makespan_minutes` remains the maximum single-period makespan; it is not the full-day parallel elapsed time. These full-day hypothetical values are never mixed with actual v2 parallel makespans.

### 4.8. `adapters.benchmark` — shared-suite integration

The current adapter binds `GraphV2Planner` to an externally supplied v2 `benchmark.py`. The legacy `export_solution(plan)` remains isolated for v1 compatibility and is not called by the current runner.

```python
def export_v2_solution(
    case: dict[str, Any],
    stop_solution: dict[str, Any],
    router: WeightedGraphRouter,
) -> dict[str, Any]: ...

def run_case(
    case_path: Path,
    planner: GraphV2Planner,
    evaluator_path: Path | None = None,
    config: SolverConfig | None = None,
) -> CaseRunResult: ...

def run_suite(
    cases_dir: Path,
    planner: GraphV2Planner,
    output_dir: Path = Path("results/benchmark"),
    evaluator_path: Path | None = None,
    config: SolverConfig | None = None,
) -> SuiteResult: ...
```

`export_v2_solution()` starts each van at its supplied `start_node_id` and minute zero. Before every stop it recomputes a directed path using the actual departure time and all closures applicable at subsequent edge-entry times. It checks the case deadline, writes `edge_ids` on every stop, emits an empty list for a same-node stop, and copies only nonzero `pickup` and `drop`. It never adds `collect`, a depot return, or v1 fields, and it does not mutate the stop-only input plan.

```json
{
  "routes": [
    {
      "truck_id": "v0",
      "stops": [
        {"station_id": "s002", "pickup": 5, "edge_ids": ["A_B", "B_C"]},
        {"station_id": "s000", "drop": 5, "edge_ids": ["C_D"]}
      ]
    }
  ]
}
```

`BenchmarkRunner.run_case()`:

1. reads raw JSON and calls the external `validate_case()`;
2. rejects non-v2 or malformed input through the external schema authority;
3. constructs `WeightedGraphRouter` and the explicit-path evaluation callback;
4. runs `GraphV2Planner.optimize()`;
5. returns the strict explicit solution, external metrics, runtime, and actual external route data;
6. records errors without interrupting the remaining suite.

The route sheet is a separate inspection artifact, not an extension of the strict evaluator schema. It contains case identity, `routing_mode: explicit_edge_ids`, the strict solution, metrics, final stock, and the evaluator's actual visits and edge traversals. It does not substitute internally predicted paths for external execution evidence.

`run_suite()` runs `ours`, explicit-path `greedy`, and `no_op`. Greedy receives the same explicit-path exporter, so its measurements are not mixed with automatic-router results. Quality comparisons first discard incomplete pairs; grouped distance, vehicle-time, makespan, and reroute averages include only complete solutions. A zero-distance incomplete no-op is not reported as a quality improvement.

When `manifest.json` is present, the runner requires version 2, the exact case list and count, and matching SHA-256 for every case. `summary.json` records corpus version, routing mode, solver configuration, evaluator path and SHA-256, manifest verification and SHA-256, completeness counts, comparisons, errors, and runtime. For every successful case the runner writes `solutions/<case_id>.ours.json` and `route_sheets/<case_id>.route-sheet.json`, plus suite-level `results.csv` and `summary.json`. The external evaluator and its corpus remain unchanged. Full-day orchestration is not injected into this path.

### 4.9. `app` — orchestrator and local application service

The file orchestrator wires full-day implementations together but contains no optimization algorithms.

```python
def solve_file(input_path: Path, config: SolverConfig) -> SolveResponse:
    ...
```

For full-day input it selects the graph loader and `GraphRouter`, runs `HeuristicPlanner`, executes the plan, calculates internal metrics, and returns the result to the UI. The CLI inspects the raw input first: when `version == 2`, it instead requires the external evaluator, invokes `BenchmarkRunner(GraphV2Planner(), ...)`, writes the complete `CaseRunResult`, and returns a nonzero exit status for errors or incomplete solutions. The `benchmark` subcommand always uses this v2 runner; v1 input is not silently routed through the legacy adapter.

`ApplicationService` owns the thread-safe interactive full-day state. It keeps the loaded scenario, router, solver configuration, last independent solution, and at most one active simulation mode:

- `simulation` for the original independent current-slot workflow;
- `day_simulation` for the persistent full-day workflow.

`start_day()` requires a Morning graph scenario with `day_schedule`, clears the independent solution, constructs `DaySimulation`, and starts at 07:00. The shared `step()`, incident, and traffic endpoints delegate to the active runner. `reset()` clears both modes and the last solution.

## 5. Main workflows

### Solving one benchmark

```text
v2-case.json
  → external validate_case()
  → GraphV2Planner.construct() / optimize()
  → WeightedGraphRouter static allocation paths
  → export_v2_solution() with path_at() at actual departure times
  → explicit edge_ids on every stop
  → external evaluate()
  → accept/reject each candidate by completeness, distance, then makespan
  → solution.json + route-sheet.json + aggregated metrics
```

### Independent single-period demonstration

```text
graph-scenario.json
  → GraphLoader
  → Scenario + GraphRouter
  → Planner.plan()
  → Plan
  → Simulation.start()
  → Simulation.step()
  → RoadBlocked / TrafficChanged
  → new NetworkState
  → A* for the affected next leg
  → SimulationView + Metrics
```

### Full-day demonstration

```text
POST /api/simulation/start-day
  → parse and validate day_schedule
  → prepare Morning from initial stock
  → plan and execute routes sequentially
  → finalize period metrics
  → apply conserved aggregate demand
  → repeat for Daytime and Evening with persistent stock and incidents
  → charge and distribute depot inventory
  → plan and execute Night collection
  → apply Night demand and charge collected stock
  → compare final station stock with next Morning targets
```

At any active leg, the same incident workflow remains available. A road closure changes only the affected next path; it does not silently reorder pending tasks or discard full-day inventory.

## 6. User interface API

The standard-library HTTP server exposes a small REST API:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/simulation/state` | Return scenario, solution, configuration, and simulation snapshot |
| `POST` | `/api/scenarios/load` | Load a named JSON file from the configured examples directory |
| `POST` | `/api/solve` | Build and validate an independent current-slot plan |
| `POST` | `/api/simulation/start` | Start the independent current-slot simulation |
| `POST` | `/api/simulation/start-day` | Start the persistent four-period workflow at 07:00 |
| `POST` | `/api/simulation/step` | Execute one stop/final return or one full-day transition |
| `POST` | `/api/simulation/block-edge` | Block a road and replan an affected next leg |
| `POST` | `/api/simulation/unblock-edge` | Reopen a road and retry a stuck route |
| `POST` | `/api/simulation/change-traffic` | Apply a positive live travel-time multiplier |
| `POST` | `/api/simulation/reset` | Clear both simulation modes and the last solution |

The UI receives a ready-to-render `SimulationView`:

```json
{
  "status": "running",
  "network_revision": 3,
  "stations": [],
  "trucks": [],
  "paths": [],
  "metrics": {},
  "events": [],
  "routes": [],
  "blocked_edges": [],
  "traffic_multipliers": {},
  "mode": "day",
  "phase": "rebalancing",
  "period": "morning",
  "period_label": "Morning",
  "period_index": 0,
  "periods": [],
  "clock_minutes": 420,
  "clock": "07:00",
  "day_metrics": {},
  "depot_ready": 0,
  "depot_low": 0
}
```

`metrics` contains current-period values in day mode. `periods` supplies the four-slot timeline and completed-period summaries, while `day_metrics` supplies cumulative totals and depot/station inventory. Its `parallel_minutes` field powers the top-right **Parallel time** display and updates on every live step; **Fleet time** continues to display `total_vehicle_minutes`. The per-slot **Slot makespan** card below the map remains separate. `routes` contains route sheets with actual live distance, time, and status.

Each route card lists its ordered stops and has an expandable per-leg path sheet. Before simulation starts, the cards use the solved plan's paths and metrics. Once a simulation exists, live route distance, minutes, and status take precedence over the stale pre-simulation summary, and paths are grouped by `truck_id`. Each leg displays origin, destination, distance, travel time, edge IDs, and whether it is active.

Each path includes `truck_id`, ordered `place_ids`, `edge_ids`, distance, travel time, and an `active` flag. Completed paths and already traversed legs have `active=false`; the current shortest-path preview has `active=true`.

### Map direction presentation

The browser projects `place_ids` into SVG coordinates. For every sufficiently long segment of the single active path, it places one triangular arrowhead at the segment midpoint and rotates it to the vector from the current endpoint to the next endpoint. Inactive/completed paths and ordinary road edges receive no arrowheads.

This is presentation-only behavior:

- no domain quantity is calculated from an arrow;
- no route direction is inferred by the backend from the UI;
- replanning replaces the active path and therefore its arrows;
- the arrows do not imply parallel van execution.

The root `index.html`, `app.js`, `style.css`, and `sw.js` mirror `src/scooter_rebalancing/static/`. Any frontend change must keep both copies byte-for-byte synchronized and advance the service-worker cache version so an installed dashboard does not retain stale assets. The detailed route-sheet update uses cache namespace `scooter-ops-v6`.

## 7. Work distribution

The original parallel-work allocation remains useful for maintenance:

| Team member | Main area of responsibility |
|---|---|
| 1 | `core`, loaders, orchestrator, and integration |
| 2 | `routing`: directed time-dependent v2 paths, A*, traffic, and replanning |
| 3 | `planner`: full-day and v2 initial construction and optimization |
| 4 | `execution`, `simulation`, full-day coordination, and constraint validation |
| 5 | Benchmark runner, metrics, UI, and demo preparation |

Cross-module changes must preserve the contracts above. In particular, UI work consumes `SimulationView`; it must not duplicate planner or execution rules. Full-day work changes period orchestration and schedule validation, not the strict v2 stop-only solution contract.

## 8. Implementation sequence

The completed implementation followed this sequence:

1. Finalize `Scenario`, `Plan`, `PathResult`, and measurement units.
2. Run `edge_single_transfer` through the initial benchmark pipeline.
3. Connect the external `evaluate()` without modifying it.
4. Reproduce `no_op` and `greedy` across the complete suite.
5. Add full-day score-oriented construction and Simulated Annealing.
6. Add the full-day road graph and A*.
7. Add sequential live execution, road-closure handling, and local replanning.
8. Connect the browser UI and REST API.
9. Produce result tables and route sheets for the presentation.
10. Add typed full-day schedules, persistent stock/depot/network state, aggregate demand, charging, and next-morning readiness.
11. Add the four-period timeline, live route metrics, active-path direction arrows, and responsive browser verification.
12. Add full-day distance-oriented dual construction, best-feasible initial selection, SA trip merging, and expandable per-leg UI details.
13. Migrate current benchmark execution to raw v2 validation, `GraphV2Planner`, `WeightedGraphRouter`, mandatory explicit paths, manifest/evaluator fingerprints, complete-only fair comparisons, actual external traversals, and v2 regression tests while retaining legacy v1 code only in isolation.

Future changes should update this document when they alter a contract, invariant, execution order, metric meaning, or module boundary. Purely visual adjustments need only keep the UI presentation section accurate.

## 9. Definition of done

### Contracts and loaders

- full-day graph input is converted into `Scenario`, while v2 input remains a raw case validated by the external authority;
- legacy v1 loading is isolated from current benchmark execution;
- source data remains unchanged;
- malformed inputs produce clear errors;
- a full-day schedule is typed, covers every station, and preserves customer-trip conservation.

### Planner

- the full-day planner never exceeds stock, capacity, distance, or shift constraints and supports empty, partial, and multi-trip solutions;
- the v2 planner respects stock and capacity, preserves pickup/drop pairing, and retains only complete improving candidates after construction;
- both planners are reproducible with a fixed seed, respect their configured budgets, and report empirical quality without claiming an exact global optimum;
- the full-day planner evaluates both score-oriented and distance-oriented initial plans and can merge feasible trips;
- the v2 planner uses completeness, distance, and equal-distance makespan in that order, without inventing a combined score.

### Execution and full-day orchestration

- full-day execution includes the return trip and automatic unloading and correctly handles shared station stock and sequential route order;
- station stock, depot stock, blocked roads, and live traffic persist across all four periods;
- demand is applied only after rebalancing and never creates, destroys, or partially moves an invalid demand profile;
- charging and redistribution conserve the total scooter count;
- final station deficits are presented against the next Morning targets.

### Benchmarks

- every v2 case is validated and evaluated by the unmodified external implementation, with failures recorded explicitly;
- every submitted stop has explicit `edge_ids`, including an empty list at the current node, and paths respect directed connectivity, actual entry times, scheduled closures, and deadlines;
- ours and greedy use the same explicit-path mode; automatic-router measurements are never substituted;
- incomplete solutions are excluded from quality comparisons and grouped distance/time averages, and an incomplete no-op is not an improvement;
- distance and actual parallel makespan are both stored and reported separately;
- solutions, external metrics, runtime, corpus version, evaluator fingerprint, manifest verification, and actual traversals are stored;
- every successful case has a route sheet with the strict solution, final stock, actual visits, and actual per-edge traversals;
- the external evaluator, manifest, cases, and strict solution schema remain unchanged.

### Demonstration

- zone assignments, routes, pickups, and drop-offs are visible;
- total distance, total vehicle time, and $T_{\max}$ are displayed with their distinct semantics;
- the timeline, clock, per-period metrics, cumulative metrics, route sheets, and morning-readiness state remain consistent;
- route sheets expose ordered stops and every path leg, and live metrics replace stale solved summaries after execution starts;
- blocking a road causes visible replanning and updates the active path;
- active-path arrowheads show the actual travel direction, while inactive paths remain uncluttered;
- unreachable destinations and insufficient demand stock are handled without crashing or teleporting;
- desktop and mobile layouts remain usable, with no browser console errors;
- both static asset copies and the service-worker cache version are updated together.
