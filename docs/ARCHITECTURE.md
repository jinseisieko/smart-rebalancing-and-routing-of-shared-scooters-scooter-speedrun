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

The key decision is to have **one planner and one execution model, but two Router implementations and two input adapters**:

- `BenchmarkLoader + EuclideanRouter` for the shared benchmarks;
- `GraphLoader + GraphRouter` for the road graph, traffic, and road closures.

The full-day dashboard is an orchestration layer around these same components. It does not introduce a second planner, a second execution engine, or a benchmark-specific shortcut.

## 2. High-level overview

```text
Benchmark JSON ──► BenchmarkLoader ──┐
                                     ├──► Scenario ──► Planner ──► Plan
Graph JSON ──────► GraphLoader ──────┘                   ▲          │
                                                         │          ▼
                                              Router ◄───┘      Execution Engine
                                                ▲                     │
                                                │                     ▼
                                     RoadBlock / Traffic        ExecutionResult
                                                │                     │
                                                ▼                     ▼
                                        Dynamic Replanning          Metrics
                                                                      │
                                        ┌─────────────────────────────┤
                                        ▼                             ▼
                              Benchmark Solution JSON             Demo / UI
                                        │
                                        ▼
                              External evaluate()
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
- benchmark coordinates — kilometres;
- scooter counts — non-negative `int`;
- speed — km/h;
- identifiers — strings;
- `depot` — reserved depot identifier.

### Shared invariants

1. `Scenario` and the source JSON are never modified while solving.
2. The order of `Plan.routes` is significant: the benchmark and live simulator execute routes sequentially.
3. All trucks start empty at the depot and must return there for each executed plan.
4. Charged and low-battery scooters share truck capacity.
5. Station actions are applied in the order `drop → pickup → collect`.
6. Remaining cargo is unloaded automatically at the depot and included in service time.
7. The planner returns either a feasible plan or the best feasible partial plan found.
8. A global scooter shortage is not a program error.
9. Identical inputs, network states, and random seeds must produce reproducible results.
10. Every benchmark solution is checked by our execution model and the external `evaluate()` before submission.
11. Each full-day period receives a newly derived immutable `Scenario`; the previous period's `Scenario` is never edited.
12. Charged and low-battery station stock, depot inventory, blocked edges, and live traffic multipliers survive period boundaries.
13. Customer demand is an atomic aggregate transition after rebalancing. It neither creates nor destroys scooters and never partially applies a period when stock is insufficient.
14. Per-period metrics are finalized before customer demand; cumulative day metrics aggregate those period results.
15. Full-day orchestration reuses `Planner` and `Simulation`; it must not bypass stock, capacity, distance, shift, or conservation validation.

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
    node_id: str | None  # Graph node; None for the Euclidean benchmark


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

`Plan` does not include metrics, graph paths, comments, or solver settings. This allows direct export to the strict benchmark format without removing arbitrary fields. Full-day timeline data, charging state, and UI presentation state likewise remain outside `Plan`.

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

- `BenchmarkLoader`: reads `cases/*.json`, preserves coordinates and constraints, and sets `road_network=None`;
- `GraphLoader`: reads stations, nodes, edges, lengths, travel times, traffic settings, and station-to-node assignments.

Both loaders return the same contract. The planner does not know where the scenario came from. For a full-day graph scenario, `raw_source` preserves the optional `day_schedule` object; `simulation.schedule` validates and types it when the day starts. Benchmark JSON requires no full-day extension.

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

- `EuclideanRouter` — straight-line Euclidean distance for the benchmarks;
- `GraphRouter` — A* over the road graph with traffic and road-closure support.

`revision` increases after every network change and at later full-day period preparation. It can be used to detect stale paths and distance matrices. Blocked edges are excluded from A*. The effective edge time is its base time multiplied by its period and live traffic multipliers.

Replanning is local:

```python
router.shortest_path(current_place, next_stop_place, new_network_state)
```

Reoptimizing every task after an incident is optional future functionality, not part of the current prototype.

### 4.4. `planner` — rebalancing optimization

Responsibilities:

- calculate surpluses, deficits, and mandatory collection tasks;
- assign tasks to trucks;
- determine scooter quantities;
- choose station visiting orders;
- insert intermediate depot visits;
- improve a feasible solution within the available time.

```python
@dataclass(frozen=True)
class SolverConfig:
    random_seed: int
    time_budget_ms: int
    max_iterations: int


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
- `Objective` — objective-function evaluation with a small makespan tie-break.

The merge operator concatenates two depot-to-depot trips while removing their shared intermediate depot stop. It can combine trips on one truck or move work between trucks. Every generated candidate is replayed by `execute_plan()`; an infeasible merge is discarded. Merge is included twice in the operation tuple so that the search samples this useful neighborhood more frequently.

This is a time-bounded heuristic, not an exact global optimizer. It returns the best feasible plan found and does not certify minimum distance or an optimal zone order. A known-route regression test verifies one short expected path, while corpus comparisons measure empirical quality against the supplied baselines.

For benchmark comparisons, use its exact objective:

$$
\operatorname{score}=100U+50C+D,
$$

where $U$ is unmet target demand, $C$ is unfulfilled mandatory collection, and $D$ is total distance. Lower values are better. Maximum route duration may be used as a secondary criterion when scores are equal.

`DaySimulation` calls this same planner before every period with carried stock and period-specific targets. The planner remains unaware of timeline rendering, customer-demand application, and charging.

### 4.5. `execution` — shared execution and validation model

Responsibility: execute a plan under the shared rules and calculate the resulting final state.

The planner, simulator, and tests all use this model so that capacity, stock, and time constraints are not implemented in three different ways.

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

This module accepts `ExecutionResult` and never changes execution state.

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

The benchmark field `vehicle_minutes` corresponds to $T_{\text{sum}}$, while the hackathon brief additionally requires $T_{\max}$.

Because the benchmark and live simulator execute routes sequentially, actual sequential completion time is $T_{\text{sum}}$. The reported makespan $T_{\max}$ describes hypothetical parallel completion of the same route durations. Total distance and total vehicle time do not depend on parallelism. This distinction applies to every period; cumulative full-day distance, vehicle time, unmet target, uncollected count, and score aggregate the finalized period metrics.

Full-day `day_metrics.parallel_minutes` combines the per-period makespans, including the active period's live value:

$$
T_{\text{parallel}}=\sum_p \max_v T_{p,v}.
$$

Periods remain sequential, while vans are treated as parallel only within each period for this hypothetical measurement. Therefore $T_{\text{parallel}} \leq T_{\text{sum}}$ for the day. The existing `day_metrics.makespan_minutes` remains the maximum single-period makespan; it is not the full-day parallel elapsed time.

### 4.8. `adapters.benchmark` — shared-suite integration

This module contains three functions:

```python
def export_solution(plan: Plan) -> dict: ...
def run_case(case_path: Path, planner: Planner) -> CaseRunResult: ...
def run_suite(cases_dir: Path, planner: Planner) -> SuiteResult: ...
```

`export_solution()` returns only the permitted format:

```json
{
  "routes": [
    {
      "truck_id": "v0",
      "stops": [
        {"station_id": "s002", "pickup": 5},
        {"station_id": "s000", "drop": 5}
      ]
    }
  ]
}
```

`run_case()`:

1. reads the case;
2. creates a `Scenario` and `EuclideanRouter`;
3. runs the planner;
4. exports the strict `Plan` solution;
5. calls the external `evaluate()`;
6. checks internal and external score agreement;
7. returns the solution, metrics, runtime, and a complete route sheet;
8. records errors without interrupting the remaining suite.

The route sheet is a separate presentation artifact, not an extension of the strict evaluator schema. It contains the case identity, strict allocation solution, metrics including makespan, and every completed van route with stops, distance, minutes, and per-leg `PathResult` data. Each leg includes origin, destination, ordered place and edge IDs, distance, travel time, and network revision.

`run_suite()` produces CSV output, aggregates by difficulty and period, an `ours / greedy / no_op` comparison, an error list, and runtime statistics. For every successful case it writes both `solutions/<case_id>.ours.json` and `route_sheets/<case_id>.route-sheet.json`; `summary.json` records the route-sheet count. The external evaluator remains unchanged. Full-day orchestration is not injected into this strict benchmark path.

### 4.9. `app` — orchestrator and local application service

The file orchestrator wires implementations together but contains no optimization algorithms.

```python
def solve_file(input_path: Path, config: SolverConfig) -> SolveResponse:
    ...
```

It selects the loader and Router, runs the planner, executes the plan, calculates metrics, and returns the result to the UI or benchmark runner.

`ApplicationService` owns the thread-safe interactive state. It keeps the loaded scenario, router, solver configuration, last independent solution, and at most one active simulation mode:

- `simulation` for the original independent current-slot workflow;
- `day_simulation` for the persistent full-day workflow.

`start_day()` requires a Morning graph scenario with `day_schedule`, clears the independent solution, constructs `DaySimulation`, and starts at 07:00. The shared `step()`, incident, and traffic endpoints delegate to the active runner. `reset()` clears both modes and the last solution.

## 5. Main workflows

### Solving one benchmark

```text
case.json
  → BenchmarkLoader
  → Scenario + EuclideanRouter
  → Planner.plan()
  → Plan
  → execute_plan()
  → export_solution()
  → external evaluate()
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
| 2 | `routing`: Euclidean routing, A*, traffic, and replanning |
| 3 | `planner`: initial solution and optimization |
| 4 | `execution`, `simulation`, full-day coordination, and constraint validation |
| 5 | Benchmark runner, metrics, UI, and demo preparation |

Cross-module changes must preserve the contracts above. In particular, UI work consumes `SimulationView`; it must not duplicate planner or execution rules. Full-day work changes period orchestration and schedule validation, not the strict benchmark `Plan` format.

## 8. Implementation sequence

The completed implementation followed this sequence:

1. Finalize `Scenario`, `Plan`, `PathResult`, and measurement units.
2. Run `edge_single_transfer` through the complete pipeline.
3. Connect the external `evaluate()` without modifying it.
4. Reproduce `no_op` and `greedy` across the complete suite.
5. Add score-oriented construction and Simulated Annealing.
6. Add the road graph and A*.
7. Add sequential live execution, road-closure handling, and local replanning.
8. Connect the browser UI and REST API.
9. Produce result tables and route sheets for the presentation.
10. Add typed full-day schedules, persistent stock/depot/network state, aggregate demand, charging, and next-morning readiness.
11. Add the four-period timeline, live route metrics, active-path direction arrows, and responsive browser verification.
12. Add distance-oriented dual construction, best-feasible initial selection, SA trip merging, complete benchmark route-sheet exports, and expandable per-leg UI details.

Future changes should update this document when they alter a contract, invariant, execution order, metric meaning, or module boundary. Purely visual adjustments need only keep the UI presentation section accurate.

## 9. Definition of done

### Contracts and loaders

- both input formats are converted into the same `Scenario`;
- source data remains unchanged;
- malformed inputs produce clear errors;
- a full-day schedule is typed, covers every station, and preserves customer-trip conservation.

### Planner

- never exceeds stock, capacity, distance, or shift constraints;
- supports empty, partial, and multi-trip solutions;
- does not hang when global scooter supply is insufficient;
- is reproducible with a fixed seed;
- respects the configured time budget;
- evaluates both score-oriented and distance-oriented initial plans;
- can merge feasible trips to remove unnecessary depot returns;
- reports empirical quality without claiming an exact global optimum.

### Execution and full-day orchestration

- matches the benchmark authors' edge-case reference answers;
- includes the return trip and automatic unloading;
- correctly handles shared station stock and sequential route order;
- carries station stock, depot stock, blocked roads, and live traffic across all four periods;
- applies demand only after rebalancing and never creates, destroys, or partially moves an invalid demand profile;
- charges and redistributes stock without changing the total scooter count;
- presents final station deficits against the next Morning targets.

### Benchmarks

- every generated solution either passes the external `evaluate()` or appears explicitly in the error report;
- results are compared with `greedy` and `no_op` on identical cases;
- solutions, metrics, runtime, and corpus version are stored;
- every successful case has a complete route sheet with stops, per-van totals, and per-leg paths;
- the external evaluator and strict solution format remain unchanged.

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
