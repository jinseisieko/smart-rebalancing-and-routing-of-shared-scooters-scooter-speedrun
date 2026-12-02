"""Strict JSON export accepted by the external benchmark evaluator."""

from __future__ import annotations

from typing import Any

from ...core import Plan


def export_solution(plan: Plan) -> dict[str, Any]:
    """Emit only the fields permitted by the shared solution schema."""

    routes: list[dict[str, Any]] = []
    for route in plan.routes:
        stops: list[dict[str, Any]] = []
        for stop in route.stops:
            stop.validate()
            payload: dict[str, Any] = {"station_id": stop.place_id}
            for action in ("pickup", "drop", "collect"):
                value = getattr(stop, action)
                if value:
                    payload[action] = value
            stops.append(payload)
        routes.append({"truck_id": route.truck_id, "stops": stops})
    return {"routes": routes}


def export_v2_solution(
    case: dict[str, Any],
    stop_solution: dict[str, Any],
    router: Any,
) -> dict[str, Any]:
    """Attach an explicit closure-safe directed path to every v2 stop."""

    trucks = {truck["id"]: truck for truck in case["trucks"]}
    stations = {station["id"]: station for station in case["stations"]}
    routes: list[dict[str, Any]] = []
    for route in stop_solution["routes"]:
        truck_id = route["truck_id"]
        current_node = trucks[truck_id]["start_node_id"]
        minute = 0.0
        stops: list[dict[str, Any]] = []
        for stop in route["stops"]:
            station_id = stop["station_id"]
            path = router.path_at(current_node, stations[station_id]["node_id"], minute)
            if path.arrival_minute > case["deadline_minutes"] + 1e-9:
                raise ValueError(f"{truck_id}: deadline exceeded")
            payload: dict[str, Any] = {
                "station_id": station_id,
                "edge_ids": list(path.edge_ids),
            }
            for action in ("pickup", "drop"):
                value = stop.get(action, 0)
                if value:
                    payload[action] = value
            stops.append(payload)
            minute = path.arrival_minute
            if path.edge_ids:
                current_node = router.edges[path.edge_ids[-1]]["to"]
        routes.append({"truck_id": truck_id, "stops": stops})
    return {"routes": routes}
