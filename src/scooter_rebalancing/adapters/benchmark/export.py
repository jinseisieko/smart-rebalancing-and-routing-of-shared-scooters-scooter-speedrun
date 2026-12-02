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
