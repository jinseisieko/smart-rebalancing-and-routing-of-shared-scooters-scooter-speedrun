# Optional benchmark-v2 comparison

This directory is our **isolated comparison boundary**. It is not part of the product runtime, planner, router, simulator, CLI solving, HTTP service, or dashboard.

## Ownership boundary

- `src/`, the product CLI, tests, and dashboard: our independent implementation.
- `third_party/benchmarks_v2/`: unchanged external code and data, except that generated `__pycache__` bytecode is not required for source distribution.
- `comparison/`: our translation, execution, and reporting boundary. No file in the other two directories is edited to make them compatible.

The external resource is loaded dynamically only when a comparison is explicitly requested.

## What is compared

Both `ours_tabu` and `third_party_greedy` receive the same external case. Their stop plans are evaluated by the same unchanged `benchmark.py` in **automatic-router mode**: exported stops contain no `edge_ids`, and the external evaluator selects every road path and applies every closure.

This mode compares stop-plan quality plus the evaluator's routing. It does not measure our A* implementation. Our A* and live incident response are tested independently by the product suite and dashboard.

Explicit-path results and automatic-router results answer different questions and must never be mixed in one table.

## Semantic translation

The external model differs from the product model: it has no low-battery collection or service time, does not require depot return, gives trucks individual start nodes, and simulates trucks in parallel.

The adapter handles those differences without changing either implementation:

- low-battery quantities, collection requirements, and service time are zero;
- distance limits are unlimited and the external deadline becomes the shift limit;
- travel to a synthetic depot has zero planning cost because the external model needs no return;
- travel from that depot uses the best external truck start for planning;
- depot stops are omitted from the exported stop plan;
- actual per-truck starts, deadlines, closures, completeness, distance, and time are judged only by the external evaluator.

The best-start rule is an approximation during planning, not a claim that all trucks share a start. If the translated plan misses the real external deadline, the adapter reports an error instead of hiding or repairing it.

## Metrics and runtime

Only externally evaluated metrics are reported: `complete`, `unmet_target`, `target_coverage`, `distance_km`, `makespan_minutes`, `vehicle_minutes`, and `reroute_count`. Here, makespan is the parallel completion time defined by the external evaluator.

`planning_runtime_ms` measures plan generation. `evaluation_runtime_ms` measures unchanged evaluator replay. `runtime_ms` includes both. Input translation is shared setup and is outside those timings. Planning has no wall-clock limit; the fixed random seed and `max_iterations` control reproducible search.

## Run

From the repository root:

```bash
PYTHONPATH=src python3 -m comparison.benchmark_v2_adapter \
  third_party/benchmarks_v2/cases/edge_single_transfer.json \
  --max-iterations 100
```

Isolated checks:

```bash
PYTHONPATH=src python3 -m unittest discover -s comparison/tests -p 'test_*.py' -v
```

The independent product test suite does not require the external resource.
