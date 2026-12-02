# Scooter Rebalancing System Architecture

> Status: proposed architecture for the hackathon prototype.
>
> This document defines independent modules and their contracts so that five team members can work in parallel without duplicating logic.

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

Core entities:

- `Scenario` — immutable input data;
- `Plan` — the planner output: routes and stop actions;
- `NetworkState` — traffic conditions and blocked roads;
- `ExecutionState` — changing stock, truck loads, and truck positions;
- `ExecutionResult` — the result of executing a plan;
- `Metrics` — quality and performance measurements.

Responsibility boundaries:

- the planner does not render the map;
- the UI does not optimize routes;
- the benchmark adapter contains no optimization algorithm;
- execution does not select tasks;
- routing does not decide which stations to visit.

## 3. Interaction rules

### Units

- distance — kilometres, `float`;
- time — minutes, `float`;
- benchmark coordinates — kilometres;
- scooter counts — non-negative `int`;
- speed — km/h;
- identifiers — strings;
- `depot` — reserved depot identifier.

### Shared invariants

1. `Scenario` and the source JSON are never modified while solving.
2. The order of `Plan.routes` is significant: the benchmark executes routes sequentially.
3. All trucks start empty at the depot and must return there.
4. Charged and low-battery scooters share truck capacity.
5. Station actions are applied in the order `drop → pickup → collect`.
6. Remaining cargo is unloaded automatically at the depot and included in service time.
7. The planner returns either a feasible plan or the best feasible partial plan found.
8. A global scooter shortage is not a program error.
9. Identical inputs, network states, and random seeds must produce reproducible results.
10. Every solution is checked by our execution model and the external `evaluate()` before submission.

### Errors

Use distinct error types:

- `InvalidInputError` — malformed scenario;
- `NoPathError` — no route exists between two places;
- `InvalidPlanError` — the solution violates constraints;
- `SolverTimeout` — reserved for the case where not even an initial feasible plan can be returned.

A `NoPathError` for one candidate must not crash the entire scenario. The planner excludes that candidate and continues.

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

`Plan` does not include metrics, graph paths, comments, or solver settings. This allows direct export to the strict benchmark format without removing arbitrary fields.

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

Both loaders return the same contract. The planner does not know where the scenario came from.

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

`revision` increases after every network change. It can be used to detect stale paths and distance matrices.

For the MVP, replanning is local:

```python
router.shortest_path(current_place, next_stop_place, new_network_state)
```

Reoptimizing every task after an incident is optional extra functionality, not part of the minimum prototype.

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

Recommended internal components:

- `TaskBuilder` — surpluses, deficits, and collection tasks;
- `ConstructionHeuristic` — fast initial solution;
- `LocalSearch` — Tabu Search or Simulated Annealing;
- `PlanRepair` — constraint-violation repair;
- `Objective` — objective-function evaluation.

For benchmark comparisons, use its exact objective:

$$
\operatorname{score}=100U+50C+D,
$$

where $U$ is unmet target demand, $C$ is unfulfilled mandatory collection, and $D$ is total distance. Lower values are better. Maximum route duration may be used as a secondary criterion when scores are equal.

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

`ExecutionResult` contains feasibility, violations, final stock, route metrics, and an operation log.

### 4.6. `simulation` — dynamic demonstration

This module uses `ExecutionState` and adds road events:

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
    def start(self, scenario: Scenario, plan: Plan) -> None: ...
    def step(self) -> SimulationView: ...
    def block_edge(self, edge_id: str) -> SimulationView: ...
    def change_traffic(self, edge_id: str, multiplier: float) -> SimulationView: ...
    def reset(self) -> None: ...
```

For the MVP, events occur between edge traversals. Logically, a truck is located at a node, while the UI merely animates its movement. This removes ambiguity around blocking an edge while a truck is halfway along it.

After a road closure:

1. update `NetworkState` and increment its `revision`;
2. identify affected routes;
3. run A* again for every affected leg;
4. recalculate distance and time;
5. record the old and new paths in the event log;
6. if no path exists, mark the truck as `stuck` instead of teleporting it.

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
4. exports the `Plan`;
5. calls the external `evaluate()`;
6. saves the solution, metrics, and runtime;
7. records errors without interrupting the remaining suite.

`run_suite()` produces CSV output, aggregates by difficulty and period, an `ours / greedy / no_op` comparison, an error list, and runtime statistics. The external evaluator remains unchanged.

### 4.9. `app` — orchestrator

The orchestrator wires implementations together but contains no algorithms.

```python
def solve_file(input_path: Path, config: SolverConfig) -> SolveResponse:
    ...
```

It selects the loader and Router, runs the planner, executes the plan, calculates metrics, and returns the result to the UI or benchmark runner.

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
  → solution.json + metrics.json
```

### Main demonstration

```text
graph-scenario.json
  → GraphLoader
  → Scenario + GraphRouter
  → Planner.plan()
  → Plan
  → Simulation.start()
  → Simulation.step()
  → RoadBlocked
  → new NetworkState
  → A* for affected legs
  → SimulationView + Metrics
```

## 6. User interface API

For a browser-based UI, a small REST API is sufficient:

| Method | Purpose |
|---|---|
| `POST /api/scenarios/load` | Load a scenario |
| `POST /api/solve` | Build a plan |
| `POST /api/simulation/start` | Start the simulation |
| `POST /api/simulation/step` | Execute one step |
| `POST /api/simulation/block-edge` | Block a road |
| `POST /api/simulation/reset` | Reset the state |
| `GET /api/simulation/state` | Get the current state |

The UI receives a ready-to-render `SimulationView`:

```json
{
  "status": "running",
  "network_revision": 3,
  "stations": [],
  "trucks": [],
  "paths": [],
  "metrics": {},
  "events": []
}
```

The UI does not calculate stock, truck loads, or metrics itself.

## 7. Work distribution

| Team member | Main area of responsibility |
|---|---|
| 1 | `core`, loaders, orchestrator, and integration |
| 2 | `routing`: Euclidean routing, A*, traffic, and replanning |
| 3 | `planner`: initial solution and optimization |
| 4 | `execution`, `simulation`, and constraint validation |
| 5 | Benchmark runner, metrics, UI, and demo preparation |

The team first agrees on `core`. Members can then work against stubs:

- the planner temporarily uses `greedy`;
- routing initially implements only Euclidean distance;
- the UI uses a saved test `SimulationView`;
- simulation initially executes one simple transfer.

## 8. Implementation sequence

1. Finalize `Scenario`, `Plan`, `PathResult`, and measurement units.
2. Run `edge_single_transfer` through the complete pipeline.
3. Connect the external `evaluate()`.
4. Reproduce `no_op` and `greedy` across the complete suite.
5. Add our planner.
6. Add the road graph and A*.
7. Add road-closure simulation.
8. Connect the UI.
9. Produce result tables and route sheets for the presentation.

## 9. Definition of done

### Contracts and loaders

- both input formats are converted into the same `Scenario`;
- source data remains unchanged;
- malformed inputs produce clear errors.

### Planner

- never exceeds stock, capacity, distance, or shift constraints;
- supports empty, partial, and multi-trip solutions;
- does not hang when global scooter supply is insufficient;
- is reproducible with a fixed seed;
- respects the configured time budget.

### Execution

- matches the benchmark authors' edge-case reference answers;
- includes the return trip and automatic unloading;
- correctly handles shared station stock and route order.

### Benchmarks

- every generated solution either passes the external `evaluate()` or appears explicitly in the error report;
- results are compared with `greedy` and `no_op` on identical cases;
- solutions, metrics, runtime, and corpus version are stored.

### Demonstration

- zone assignments, routes, pickups, and drop-offs are visible;
- total distance and $T_{\max}$ are displayed;
- blocking a road causes visible replanning;
- unreachable destinations are handled without crashing.
