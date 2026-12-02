"""Shared sequential execution model for planning, validation, and benchmarks."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core import (
    NetworkState,
    NoPathError,
    PathResult,
    Plan,
    Router,
    Scenario,
    Stop,
    TruckRoute,
)
from .models import (
    CompletedRoute,
    ExecutionEvent,
    ExecutionResult,
    ExecutionState,
    StationRuntime,
    TruckRuntime,
)

EPSILON = 1e-9


class _Violation(Exception):
    """Abort the replay at the first constraint violation."""


@dataclass
class _RouteReplay:
    """Mutable accumulators that are private to one route replay."""

    distance_km: float = 0.0
    handled: int = 0
    paths: list[PathResult] = field(default_factory=list)


def initial_execution_state(scenario: Scenario) -> ExecutionState:
    """Create the empty-fleet, depot-start state without changing the scenario."""

    return ExecutionState(
        stations={
            station_id: StationRuntime(
                available=station.available,
                low_battery=station.low_battery,
            )
            for station_id, station in scenario.stations.items()
        },
        trucks={
            truck_id: TruckRuntime(id=truck_id, place_id=scenario.depot_place_id)
            for truck_id in scenario.trucks
        },
    )


def _travel(
    scenario: Scenario,
    router: Router,
    network_state: NetworkState,
    truck: TruckRuntime,
    destination: str,
    replay: _RouteReplay,
) -> None:
    if destination not in scenario.places:
        raise _Violation(f"{truck.id}: unknown place {destination}")
    try:
        path = router.shortest_path(truck.place_id, destination, network_state)
    except NoPathError as error:
        raise _Violation(str(error)) from error
    replay.distance_km += path.distance_km
    replay.paths.append(path)
    truck.place_id = destination


def _unload_at_depot(
    scenario: Scenario,
    state: ExecutionState,
    truck: TruckRuntime,
    replay: _RouteReplay,
) -> None:
    unloaded_ready = truck.load_ready
    unloaded_low = truck.load_low
    state.depot_ready += unloaded_ready
    state.depot_low += unloaded_low
    replay.handled += truck.load
    truck.load_ready = 0
    truck.load_low = 0
    state.events.append(
        ExecutionEvent(
            kind="depot_unload",
            message=f"{truck.id} unloaded {unloaded_ready + unloaded_low} scooters",
            truck_id=truck.id,
            place_id=scenario.depot_place_id,
            details={"ready": unloaded_ready, "low_battery": unloaded_low},
        )
    )


def _apply_stop(
    scenario: Scenario,
    state: ExecutionState,
    truck: TruckRuntime,
    stop: Stop,
    replay: _RouteReplay,
) -> None:
    try:
        stop.validate()
    except ValueError as error:
        raise _Violation(f"{truck.id}: {error}") from error
    if stop.place_id == scenario.depot_place_id:
        if stop.pickup or stop.drop or stop.collect:
            raise _Violation(f"{truck.id}: depot stop cannot contain actions")
        _unload_at_depot(scenario, state, truck, replay)
        return

    station = state.stations.get(stop.place_id)
    if station is None:
        raise _Violation(f"{truck.id}: unknown station {stop.place_id}")
    if stop.drop > truck.load_ready:
        raise _Violation(f"{truck.id}: drop exceeds charged load")

    # This order is part of the external benchmark contract.
    truck.load_ready -= stop.drop
    station.available += stop.drop
    if stop.pickup > station.available or stop.collect > station.low_battery:
        truck.load_ready += stop.drop
        station.available -= stop.drop
        raise _Violation(f"{truck.id}: pickup or collection exceeds stock at {stop.place_id}")

    truck.load_ready += stop.pickup
    truck.load_low += stop.collect
    station.available -= stop.pickup
    station.low_battery -= stop.collect
    station.collected += stop.collect
    replay.handled += stop.pickup + stop.drop + stop.collect
    if truck.load > scenario.trucks[truck.id].capacity:
        raise _Violation(f"{truck.id}: capacity exceeded at {stop.place_id}")
    state.events.append(
        ExecutionEvent(
            kind="station_serviced",
            message=f"{truck.id} serviced {stop.place_id}",
            truck_id=truck.id,
            place_id=stop.place_id,
            details={
                "pickup": stop.pickup,
                "drop": stop.drop,
                "collect": stop.collect,
                "load": truck.load,
            },
        )
    )


def _replay_route(
    scenario: Scenario,
    route: TruckRoute,
    router: Router,
    network_state: NetworkState,
    state: ExecutionState,
) -> CompletedRoute:
    if route.truck_id not in scenario.trucks:
        raise _Violation(f"Unknown truck: {route.truck_id}")
    truck = state.trucks[route.truck_id]
    if truck.place_id != scenario.depot_place_id or truck.load:
        raise _Violation(f"{route.truck_id}: repeated truck route")
    spec = scenario.trucks[route.truck_id]
    replay = _RouteReplay()
    truck.status = "running"
    for stop in route.stops:
        _travel(scenario, router, network_state, truck, stop.place_id, replay)
        _apply_stop(scenario, state, truck, stop, replay)

    # Return and final unloading are implicit, exactly as in evaluate().
    _travel(scenario, router, network_state, truck, scenario.depot_place_id, replay)
    _unload_at_depot(scenario, state, truck, replay)
    travel_minutes = sum(path.travel_minutes for path in replay.paths)
    minutes = travel_minutes + replay.handled * scenario.service_minutes_per_scooter
    truck.distance_used_km = replay.distance_km
    truck.minutes_used = minutes
    truck.status = "completed"
    if replay.distance_km > spec.max_distance_km + EPSILON:
        raise _Violation(f"{truck.id}: distance budget exceeded")
    if minutes > spec.shift_minutes + EPSILON:
        raise _Violation(f"{truck.id}: shift exceeded")
    completed = CompletedRoute(
        truck_id=truck.id,
        distance_km=replay.distance_km,
        minutes=minutes,
        stops=list(route.stops),
        paths=replay.paths,
    )
    state.completed_routes.append(completed)
    return completed


def execute_plan(
    scenario: Scenario,
    plan: Plan,
    router: Router,
    network_state: NetworkState,
) -> ExecutionResult:
    """Replay a plan sequentially and return the first violation, if any."""

    state = initial_execution_state(scenario)
    used_trucks: set[str] = set()
    violations: list[str] = []
    for route in plan.routes:
        if route.truck_id in used_trucks:
            violations.append(f"Unknown or repeated truck: {route.truck_id}")
            break
        used_trucks.add(route.truck_id)
        try:
            _replay_route(scenario, route, router, network_state, state)
        except _Violation as error:
            violations.append(str(error))
            if route.truck_id in state.trucks:
                state.trucks[route.truck_id].status = "invalid"
            state.events.append(
                ExecutionEvent(
                    kind="violation",
                    message=str(error),
                    truck_id=route.truck_id,
                )
            )
            break

    feasible = not violations
    if feasible:
        initial_ready = sum(station.available for station in scenario.stations.values())
        initial_low = sum(station.low_battery for station in scenario.stations.values())
        final_ready = sum(station.available for station in state.stations.values())
        final_low = sum(station.low_battery for station in state.stations.values())
        if final_ready + state.depot_ready != initial_ready:
            violations.append("Charged scooter conservation failed")
        if final_low + state.depot_low != initial_low:
            violations.append("Low-battery scooter conservation failed")
        feasible = not violations
    return ExecutionResult(feasible=feasible, violations=violations, state=state)
