# Scooter Speedrun — Presentation Source

This document describes only the independent product implementation. Numerical evidence is added after a fresh run of the current planner; no measurements from superseded implementations are retained.

## Product

Scooter Speedrun plans and visualizes charged-scooter transfers and low-battery collection across a complete operating day. It uses regret-2 mission allocation, feasible regret insertion, Tabu Search, A* road routing, incident replanning, conserved customer demand, charging, and next-morning readiness checks.

## Team responsibilities

| Member | Responsibility |
|---|---|
| jinseisieko | Core contracts, planner, A* routing, simulation integration, dashboard |
| arinamnova | Unit, integration, regression, and browser tests |
| Minnezing | Architecture, README, and presentation documentation |
| unkgen01 | Measurements, generated charts, and presentation evidence |
| Rena-ln | Optional comparison boundary and its isolated tests |

The presentation should distinguish implemented work from future ideas and should not claim global optimality.

## Algorithm explanation

For station $i$, available charged stock is $A_i$, target stock is $T_i$, and low-battery stock is $L_i$:

$$
S_i=\max(0,A_i-T_i),
\qquad
D_i=\max(0,T_i-A_i).
$$

Transfer missions consume surplus and deficit. Collection missions consume low-battery stock and mandatory collection requirements. Quantities respect the largest van capacity before scheduling.

For deficit $d$, regret-2 source selection uses the best and second-best source costs:

$$
\operatorname{regret}_d=c_{d,2}-c_{d,1}.
$$

Regret insertion then tests every mission at every feasible trip position. Every candidate is replayed by the shared execution engine. A mission with few feasible placements receives high priority.

Tabu Search improves the initial plan through relocate, exchange, segment-reversal, and chain-merge moves. It selects the best admissible candidate, allows temporary worsening, and stores a separate best-so-far solution. A tabu move is accepted early only through aspiration when it improves that best solution.

The internal objective is:

$$
V=100U+50C+D+10^{-7}T_{\max},
$$

where $U$ is unmet target demand, $C$ is unfulfilled mandatory collection, $D$ is total distance, and $T_{\max}$ is the largest route duration.

A* minimizes effective road time:

$$
f(n)=g(n)+h(n),
\qquad
t_e=t_{e,\mathrm{base}}\cdot m_{e,\mathrm{period}}\cdot m_{e,\mathrm{live}}.
$$

Blocked roads are excluded. A live incident changes the network revision and replans the affected next leg.

## Full-day demonstration

| Period | Time | Operations |
|---|---|---|
| Morning | 07:00–10:00 | Rebalance initial stock, then apply conserved demand |
| Daytime | 10:00–17:00 | Replan from carried stock and current traffic |
| Evening | 17:00–22:00 | Rebalance return flow with persistent incidents |
| Night | 22:00–07:00 | Charge/distribute depot stock, collect low-battery scooters, charge collected stock |

Customer movement is aggregate and conserved:

$$
A_i'=A_i-r_i+c_i,
\qquad
L_i'=L_i+l_i,
\qquad
\sum_i r_i=\sum_i c_i+\sum_i l_i.
$$

Fleet time sums route durations. Parallel time sums per-period makespans and is hypothetical; actual domain replay is sequential.

## Live demonstration script

```bash
python3 -m pip install -e .
python3 -m scooter_rebalancing serve
```

Open `http://127.0.0.1:8000`.

1. Start the full day and show the automatically produced Morning plan.
2. Expand a route sheet and explain pickup, drop, collection, and per-leg A* paths.
3. Block an active cyan road and show the replanning event and changed arrows.
4. Step through station actions and period transitions, then run live.
5. Show persistent inventory and incidents, Night charging, and final next-morning readiness.

## Pros

- One execution engine validates both planning candidates and live routes.
- Regret insertion prioritizes constrained missions instead of fixed station order.
- Tabu Search can leave a local optimum through controlled non-improving moves.
- A* reacts to live closures and traffic with visible route evidence.
- Persistent inventory, conserved demand, charging, and morning readiness cover the full-day task.
- Reproducible seed, standard-library runtime, responsive dashboard, and inspectable route sheets.

## Cons

- No global-optimality certificate.
- Tight stock or fleet limits can leave an explicit partial solution.
- Full-candidate replay makes large instances more expensive than small demonstrations.
- Incident response re-plans the active leg, not every remaining assignment.
- Customer trips and battery changes are aggregate/discrete.
- Parallel time is hypothetical because live replay is sequential.

## Future work

1. Add exact solvers for small instances to measure heuristic optimality gaps.
2. Reoptimize all remaining assignments after major incidents under an explicit budget.
3. Add individual customer trips, timestamps, and continuous battery consumption.
4. Calibrate demand, traffic, and charging from operational data.
5. Add persistent multi-user scenario storage and richer result visualizations.
6. Explore explicit multi-objective search for distance, coverage, and completion time.

## Source

GitHub: <https://github.com/jinseisieko/smart-rebalancing-and-routing-of-shared-scooters-scooter-speedrun>
