"""Loader for the shared Euclidean benchmark corpus."""

from __future__ import annotations

from pathlib import Path

from ...core import (
    InvalidInputError,
    LoadedScenario,
    Place,
    Scenario,
    ScoreWeights,
    StationSpec,
    TruckSpec,
)
from .common import require_int, require_list, require_number, require_text, read_json


class BenchmarkLoader:
    """Convert a benchmark case into the shared immutable scenario contract."""

    def load(self, path: Path) -> LoadedScenario:
        raw = read_json(path)
        if raw.get("version") != 1 or raw.get("distance_model") != "euclidean_km":
            raise InvalidInputError("Expected benchmark version 1 with euclidean_km distances")

        period = require_text(raw.get("period"), "period")
        if period not in {"morning", "daytime", "evening", "night"}:
            raise InvalidInputError(f"Unknown period: {period}")

        weights_raw = raw.get("weights", {})
        weights = ScoreWeights(
            unmet_target=require_number(weights_raw.get("unmet_target"), "weights.unmet_target"),
            uncollected=require_number(weights_raw.get("uncollected"), "weights.uncollected"),
            distance_km=require_number(weights_raw.get("distance_km"), "weights.distance_km"),
        )

        depot_raw = raw.get("depot", {})
        depot = Place(
            id="depot",
            x_km=require_number(depot_raw.get("x_km"), "depot.x_km"),
            y_km=require_number(depot_raw.get("y_km"), "depot.y_km"),
        )
        places = {depot.id: depot}
        stations: dict[str, StationSpec] = {}
        for station_raw in require_list(raw.get("stations"), "stations"):
            station_id = require_text(station_raw.get("id"), "station.id")
            if station_id == "depot" or station_id in stations:
                raise InvalidInputError(f"Invalid or duplicate station id: {station_id}")
            place = Place(
                id=station_id,
                x_km=require_number(station_raw.get("x_km"), f"{station_id}.x_km"),
                y_km=require_number(station_raw.get("y_km"), f"{station_id}.y_km"),
            )
            available = require_int(station_raw.get("available"), f"{station_id}.available")
            low = require_int(station_raw.get("low_battery"), f"{station_id}.low_battery")
            required = require_int(
                station_raw.get("collection_required"), f"{station_id}.collection_required"
            )
            if required > low:
                raise InvalidInputError(f"{station_id}: collection requirement exceeds low-battery stock")
            places[station_id] = place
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

        require_number(raw.get("speed_kmh"), "speed_kmh", 0.001)
        scenario = Scenario(
            id=require_text(raw.get("id"), "id"),
            period=period,
            depot_place_id="depot",
            places=places,
            stations=stations,
            trucks=trucks,
            service_minutes_per_scooter=require_number(
                raw.get("service_minutes_per_scooter"), "service_minutes_per_scooter"
            ),
            weights=weights,
        )
        return LoadedScenario(scenario=scenario, road_network=None, raw_source=raw)
