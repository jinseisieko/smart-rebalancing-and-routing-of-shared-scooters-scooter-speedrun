"""Loader for weighted road-graph scenarios used by the live demo."""

from __future__ import annotations

from pathlib import Path

from ...core import (
    InvalidInputError,
    LoadedScenario,
    Place,
    RoadEdge,
    RoadNetwork,
    RoadNode,
    Scenario,
    ScoreWeights,
    StationSpec,
    TruckSpec,
)
from .common import require_int, require_list, require_number, require_text, read_json


class GraphLoader:
    """Load stations, fleet constraints, and a weighted directed road graph."""

    def load(self, path: Path) -> LoadedScenario:
        raw = read_json(path)
        nodes: dict[str, RoadNode] = {}
        for node_raw in require_list(raw.get("nodes"), "nodes"):
            node_id = require_text(node_raw.get("id"), "node.id")
            if node_id in nodes:
                raise InvalidInputError(f"Duplicate node id: {node_id}")
            nodes[node_id] = RoadNode(
                id=node_id,
                x_km=require_number(node_raw.get("x_km"), f"{node_id}.x_km"),
                y_km=require_number(node_raw.get("y_km"), f"{node_id}.y_km"),
            )
        if not nodes:
            raise InvalidInputError("Road graph requires at least one node")

        edges: dict[str, RoadEdge] = {}
        for edge_raw in require_list(raw.get("edges"), "edges"):
            edge_id = require_text(edge_raw.get("id"), "edge.id")
            if edge_id in edges:
                raise InvalidInputError(f"Duplicate edge id: {edge_id}")
            from_node = require_text(edge_raw.get("from_node"), f"{edge_id}.from_node")
            to_node = require_text(edge_raw.get("to_node"), f"{edge_id}.to_node")
            if from_node not in nodes or to_node not in nodes:
                raise InvalidInputError(f"{edge_id}: unknown endpoint")
            multipliers_raw = edge_raw.get("period_multipliers", {})
            if not isinstance(multipliers_raw, dict):
                raise InvalidInputError(f"{edge_id}.period_multipliers must be an object")
            multipliers = {
                require_text(key, "period"): require_number(value, f"{edge_id}.{key}", 0.001)
                for key, value in multipliers_raw.items()
            }
            edges[edge_id] = RoadEdge(
                id=edge_id,
                from_node=from_node,
                to_node=to_node,
                distance_km=require_number(edge_raw.get("distance_km"), f"{edge_id}.distance_km"),
                base_travel_minutes=require_number(
                    edge_raw.get("base_travel_minutes"), f"{edge_id}.base_travel_minutes", 0.001
                ),
                bidirectional=bool(edge_raw.get("bidirectional", True)),
                period_multipliers=multipliers,
            )
        network = RoadNetwork(nodes=nodes, edges=edges)

        depot_raw = raw.get("depot", {})
        depot_id = require_text(depot_raw.get("id", "depot"), "depot.id")
        if depot_id != "depot":
            raise InvalidInputError("The depot id must be 'depot'")
        depot_node = require_text(depot_raw.get("node_id"), "depot.node_id")
        if depot_node not in nodes:
            raise InvalidInputError("Unknown depot node")
        places = {
            "depot": Place(
                id="depot",
                x_km=nodes[depot_node].x_km,
                y_km=nodes[depot_node].y_km,
                node_id=depot_node,
            )
        }

        stations: dict[str, StationSpec] = {}
        for station_raw in require_list(raw.get("stations"), "stations"):
            station_id = require_text(station_raw.get("id"), "station.id")
            if station_id == "depot" or station_id in stations:
                raise InvalidInputError(f"Invalid or duplicate station id: {station_id}")
            node_id = require_text(station_raw.get("node_id"), f"{station_id}.node_id")
            if node_id not in nodes:
                raise InvalidInputError(f"{station_id}: unknown node {node_id}")
            available = require_int(station_raw.get("available"), f"{station_id}.available")
            low = require_int(station_raw.get("low_battery"), f"{station_id}.low_battery")
            required = require_int(
                station_raw.get("collection_required", 0), f"{station_id}.collection_required"
            )
            if required > low:
                raise InvalidInputError(f"{station_id}: collection requirement exceeds low-battery stock")
            places[station_id] = Place(
                id=station_id,
                x_km=require_number(station_raw.get("x_km", nodes[node_id].x_km), f"{station_id}.x_km"),
                y_km=require_number(station_raw.get("y_km", nodes[node_id].y_km), f"{station_id}.y_km"),
                node_id=node_id,
            )
            stations[station_id] = StationSpec(
                id=station_id,
                place_id=station_id,
                kind=require_text(station_raw.get("kind"), f"{station_id}.kind"),
                available=available,
                low_battery=low,
                target=require_int(station_raw.get("target"), f"{station_id}.target"),
                collection_required=required,
            )

        trucks: dict[str, TruckSpec] = {}
        for truck_raw in require_list(raw.get("trucks"), "trucks"):
            truck_id = require_text(truck_raw.get("id"), "truck.id")
            if truck_id in trucks:
                raise InvalidInputError(f"Duplicate truck id: {truck_id}")
            trucks[truck_id] = TruckSpec(
                id=truck_id,
                capacity=require_int(truck_raw.get("capacity"), f"{truck_id}.capacity", 1),
                max_distance_km=require_number(
                    truck_raw.get("max_distance_km"), f"{truck_id}.max_distance_km"
                ),
                shift_minutes=require_number(
                    truck_raw.get("shift_minutes"), f"{truck_id}.shift_minutes"
                ),
            )

        weights_raw = raw.get("weights", {})
        scenario = Scenario(
            id=require_text(raw.get("id"), "id"),
            period=require_text(raw.get("period"), "period"),
            depot_place_id="depot",
            places=places,
            stations=stations,
            trucks=trucks,
            service_minutes_per_scooter=require_number(
                raw.get("service_minutes_per_scooter", 0.5), "service_minutes_per_scooter"
            ),
            weights=ScoreWeights(
                unmet_target=require_number(weights_raw.get("unmet_target", 100), "weights.unmet_target"),
                uncollected=require_number(weights_raw.get("uncollected", 50), "weights.uncollected"),
                distance_km=require_number(weights_raw.get("distance_km", 1), "weights.distance_km"),
            ),
        )
        return LoadedScenario(scenario=scenario, road_network=network, raw_source=raw)
