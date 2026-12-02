"""Discrete route execution with live traffic and local A* replanning."""

from __future__ import annotations

from dataclasses import asdict, replace

from ..core import NetworkState, NoPathError, PathResult, Plan, Router, Scenario
from ..execution import (
    CompletedRoute,
    ExecutionEvent,
    ExecutionResult,
    ExecutionState,
    initial_execution_state,
)
from ..execution.engine import (
    _RouteReplay,
    _Violation,
    _apply_stop,
    _travel,
    _unload_at_depot,
)
from ..metrics import calculate_metrics
from .models import SimulationView


class Simulation:
    """Advance one station stop or final return per step, never across a blocked edge."""

    def __init__(self, router: Router):
        self.router = router
        self.scenario: Scenario | None = None
        self.plan = Plan(routes=[])
        self.network_state = NetworkState()
        self.state: ExecutionState | None = None
        self.status = "idle"
        self.route_index = 0
        self.stop_index = 0
        self.replay = _RouteReplay()
        self.preview: PathResult | None = None

    def start(
        self,
        scenario: Scenario,
        plan: Plan,
        network_state: NetworkState | None = None,
    ) -> SimulationView:
        self.scenario = scenario
        self.plan = plan
        self.network_state = network_state or NetworkState(period=scenario.period)
        self.state = initial_execution_state(scenario)
        self.status = "running" if plan.routes else "completed"
        self.route_index = 0
        self.stop_index = 0
        self.replay = _RouteReplay()
        self.preview = None
        self.state.events.append(
            ExecutionEvent(kind="simulation_started", message="Simulation started")
        )
        if self.plan.routes:
            self.state.trucks[self.plan.routes[0].truck_id].status = "running"
            self._refresh_preview()
        return self.view()

    def reset(self) -> None:
        self.scenario = None
        self.plan = Plan(routes=[])
        self.network_state = NetworkState()
        self.state = None
        self.status = "idle"
        self.route_index = 0
        self.stop_index = 0
        self.replay = _RouteReplay()
        self.preview = None

    def _current_destination(self) -> str | None:
        if self.scenario is None or self.route_index >= len(self.plan.routes):
            return None
        route = self.plan.routes[self.route_index]
        if self.stop_index < len(route.stops):
            return route.stops[self.stop_index].place_id
        return self.scenario.depot_place_id

    def _refresh_preview(self) -> None:
        if self.scenario is None or self.state is None or self.status != "running":
            self.preview = None
            return
        destination = self._current_destination()
        if destination is None:
            self.preview = None
            return
        route = self.plan.routes[self.route_index]
        truck = self.state.trucks[route.truck_id]
        try:
            self.preview = self.router.shortest_path(
                truck.place_id,
                destination,
                self.network_state,
            )
            if self.status == "stuck":
                self.status = "running"
                truck.status = "running"
        except NoPathError:
            self.preview = None
            self.status = "stuck"
            truck.status = "stuck"

    def _fail(self, message: str, truck_id: str) -> None:
        if self.state is None:
            return
        self.status = "stuck"
        self.state.trucks[truck_id].status = "stuck"
        self.state.events.append(
            ExecutionEvent(kind="route_stuck", message=message, truck_id=truck_id)
        )

    def step(self) -> SimulationView:
        """Execute the next stop, or the implicit return when a route is exhausted."""

        if self.scenario is None or self.state is None or self.status != "running":
            return self.view()
        if self.route_index >= len(self.plan.routes):
            self.status = "completed"
            return self.view()
        route = self.plan.routes[self.route_index]
        truck = self.state.trucks[route.truck_id]
        truck.status = "running"
        route_finished = False
        try:
            if self.stop_index < len(route.stops):
                stop = route.stops[self.stop_index]
                _travel(
                    self.scenario,
                    self.router,
                    self.network_state,
                    truck,
                    stop.place_id,
                    self.replay,
                )
                _apply_stop(self.scenario, self.state, truck, stop, self.replay)
                self.stop_index += 1
            else:
                _travel(
                    self.scenario,
                    self.router,
                    self.network_state,
                    truck,
                    self.scenario.depot_place_id,
                    self.replay,
                )
                _unload_at_depot(self.scenario, self.state, truck, self.replay)
                minutes = (
                    sum(path.travel_minutes for path in self.replay.paths)
                    + self.replay.handled * self.scenario.service_minutes_per_scooter
                )
                spec = self.scenario.trucks[truck.id]
                if self.replay.distance_km > spec.max_distance_km + 1e-9:
                    raise _Violation(f"{truck.id}: distance budget exceeded")
                if minutes > spec.shift_minutes + 1e-9:
                    raise _Violation(f"{truck.id}: shift exceeded")
                completed = CompletedRoute(
                    truck_id=truck.id,
                    distance_km=self.replay.distance_km,
                    minutes=minutes,
                    stops=list(route.stops),
                    paths=list(self.replay.paths),
                )
                self.state.completed_routes.append(completed)
                self.state.events.append(
                    ExecutionEvent(
                        kind="route_completed",
                        message=f"{truck.id} returned to the depot",
                        truck_id=truck.id,
                        place_id=self.scenario.depot_place_id,
                        details={"distance_km": completed.distance_km, "minutes": minutes},
                    )
                )
                truck.distance_used_km = completed.distance_km
                truck.minutes_used = completed.minutes
                truck.status = "completed"
                self.route_index += 1
                self.stop_index = 0
                self.replay = _RouteReplay()
                route_finished = True
                if self.route_index < len(self.plan.routes):
                    next_truck = self.plan.routes[self.route_index].truck_id
                    self.state.trucks[next_truck].status = "running"
                else:
                    self.status = "completed"
            if self.status == "running" and not route_finished:
                truck.distance_used_km = self.replay.distance_km
                truck.minutes_used = (
                    sum(path.travel_minutes for path in self.replay.paths)
                    + self.replay.handled * self.scenario.service_minutes_per_scooter
                )
                self._refresh_preview()
        except _Violation as error:
            self._fail(str(error), truck.id)
        except NoPathError as error:
            self._fail(str(error), truck.id)
        return self.view()

    def block_edge(self, edge_id: str) -> SimulationView:
        """Block an edge and replan the next leg if its preview uses that edge."""

        return self._set_blocked(edge_id, True)

    def unblock_edge(self, edge_id: str) -> SimulationView:
        """Reopen an edge so a stuck route can be retried."""

        return self._set_blocked(edge_id, False)

    def _set_blocked(self, edge_id: str, blocked: bool) -> SimulationView:
        if self.scenario is None or self.state is None:
            raise ValueError("Start a simulation before changing roads")
        if self.scenario is None or not self.scenario.places:
            raise ValueError("No scenario loaded")
        # GraphRouter owns edge validation; Euclidean demos cannot block roads.
        network = getattr(self.router, "network", None)
        if network is None or edge_id not in network.edges:
            raise ValueError(f"Unknown road edge: {edge_id}")
        blocked_edges = set(self.network_state.blocked_edges)
        if blocked:
            blocked_edges.add(edge_id)
        else:
            blocked_edges.discard(edge_id)
        old_preview = self.preview
        self.network_state = NetworkState(
            period=self.network_state.period,
            blocked_edges=frozenset(blocked_edges),
            traffic_multipliers=dict(self.network_state.traffic_multipliers),
            revision=self.network_state.revision + 1,
        )
        self.state.events.append(
            ExecutionEvent(
                kind="road_blocked" if blocked else "road_unblocked",
                message=f"Road {edge_id} {'blocked' if blocked else 'reopened'}",
                details={"edge_id": edge_id},
            )
        )
        affected = old_preview is not None and edge_id in old_preview.edge_ids
        if affected or self.status == "stuck":
            if self.status == "stuck":
                self.status = "running"
            self._refresh_preview()
            if self.preview is not None and old_preview is not None:
                self.state.events.append(
                    ExecutionEvent(
                        kind="route_replanned",
                        message="A* found a new path around the incident",
                        truck_id=self.plan.routes[self.route_index].truck_id,
                        details={
                            "old_edge_ids": old_preview.edge_ids,
                            "new_edge_ids": self.preview.edge_ids,
                            "old_distance_km": old_preview.distance_km,
                            "new_distance_km": self.preview.distance_km,
                            "old_minutes": old_preview.travel_minutes,
                            "new_minutes": self.preview.travel_minutes,
                        },
                    )
                )
        return self.view()

    def change_traffic(self, edge_id: str, multiplier: float) -> SimulationView:
        """Apply a positive live multiplier and refresh the affected next leg."""

        if self.scenario is None or self.state is None:
            raise ValueError("Start the simulation before changing traffic")
        network = getattr(self.router, "network", None)
        if network is None or edge_id not in network.edges:
            raise ValueError(f"Unknown road edge: {edge_id}")
        if multiplier <= 0:
            raise ValueError("Traffic multiplier must be positive")
        multipliers = dict(self.network_state.traffic_multipliers)
        multipliers[edge_id] = multiplier
        self.network_state = NetworkState(
            period=self.network_state.period,
            blocked_edges=self.network_state.blocked_edges,
            traffic_multipliers=multipliers,
            revision=self.network_state.revision + 1,
        )
        self.state.events.append(
            ExecutionEvent(
                kind="traffic_changed",
                message=f"Traffic on {edge_id} changed to {multiplier:.2f}x",
                details={"edge_id": edge_id, "multiplier": multiplier},
            )
        )
        if self.status == "running":
            self._refresh_preview()
        return self.view()

    def _metrics(self) -> dict:
        if self.scenario is None or self.state is None:
            return {}
        temporary = ExecutionResult(feasible=self.status != "stuck", violations=[], state=self.state)
        metrics = calculate_metrics(self.scenario, temporary)
        if self.status == "running" and self.route_index < len(self.plan.routes):
            current_minutes = (
                sum(path.travel_minutes for path in self.replay.paths)
                + self.replay.handled * self.scenario.service_minutes_per_scooter
            )
            metrics = replace(
                metrics,
                total_distance_km=metrics.total_distance_km + self.replay.distance_km,
                total_vehicle_minutes=metrics.total_vehicle_minutes + current_minutes,
                makespan_minutes=max(metrics.makespan_minutes, current_minutes),
            )
        return metrics.to_dict()

    def view(self) -> SimulationView:
        """Return a snapshot with stock, fleet, active paths, metrics, and route sheets."""

        if self.scenario is None or self.state is None:
            return SimulationView(status=self.status, network_revision=self.network_state.revision)
        stations = []
        for station_id, runtime in self.state.stations.items():
            spec = self.scenario.stations[station_id]
            place = self.scenario.places[spec.place_id]
            stations.append(
                {
                    "id": station_id,
                    "kind": spec.kind,
                    "x_km": place.x_km,
                    "y_km": place.y_km,
                    "available": runtime.available,
                    "low_battery": runtime.low_battery,
                    "collected": runtime.collected,
                    "target": spec.target,
                    "deficit": max(0, spec.target - runtime.available),
                }
            )
        trucks = []
        for truck_id, runtime in self.state.trucks.items():
            place = self.scenario.places.get(runtime.place_id)
            trucks.append(
                {
                    "id": truck_id,
                    "place_id": runtime.place_id,
                    "x_km": place.x_km if place else 0.0,
                    "y_km": place.y_km if place else 0.0,
                    "load_ready": runtime.load_ready,
                    "load_low": runtime.load_low,
                    "capacity": self.scenario.trucks[truck_id].capacity,
                    "distance_km": runtime.distance_used_km,
                    "minutes": runtime.minutes_used,
                    "status": runtime.status,
                }
            )
        paths: list[dict] = []
        for completed in self.state.completed_routes:
            for path in completed.paths:
                paths.append({"truck_id": completed.truck_id, "active": False, **asdict(path)})
        current_truck = None
        if self.route_index < len(self.plan.routes):
            current_truck = self.plan.routes[self.route_index].truck_id
            for path in self.replay.paths:
                paths.append({"truck_id": current_truck, "active": False, **asdict(path)})
        if self.preview is not None and current_truck is not None:
            paths.append({"truck_id": current_truck, "active": True, **asdict(self.preview)})
        routes = [
            {
                "truck_id": route.truck_id,
                "stops": [asdict(stop) for stop in route.stops],
                "distance_km": self.state.trucks[route.truck_id].distance_used_km,
                "minutes": self.state.trucks[route.truck_id].minutes_used,
                "status": self.state.trucks[route.truck_id].status,
            }
            for route in self.plan.routes
        ]
        return SimulationView(
            status=self.status,
            network_revision=self.network_state.revision,
            stations=stations,
            trucks=trucks,
            paths=paths,
            metrics=self._metrics(),
            events=[asdict(event) for event in self.state.events[-100:]],
            routes=routes,
            blocked_edges=sorted(self.network_state.blocked_edges),
            traffic_multipliers=dict(self.network_state.traffic_multipliers),
        )
