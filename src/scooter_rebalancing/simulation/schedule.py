"""Validation and typed contracts for a continuous four-period operating day."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..adapters.input.common import require_int, require_list, require_number, require_text
from ..core import InvalidInputError


@dataclass(frozen=True)
class DemandProfile:
    """Rebalancing targets and customer trips associated with one station and period."""

    target: int
    collection_required: int
    rentals: int
    returns_charged: int
    returns_low: int


@dataclass(frozen=True)
class DayPeriod:
    """One named time slot; night may end on the following calendar day."""

    id: str
    label: str
    start_minute: int
    end_minute: int
    stations: dict[str, DemandProfile]
    collect_all_low: bool = False


@dataclass(frozen=True)
class DaySchedule:
    """Complete day configuration attached to a graph scenario."""

    periods: list[DayPeriod]
    charging_return_weights: dict[str, float]


EXPECTED_PERIODS = (
    ("morning", "Morning", 7 * 60, 10 * 60),
    ("daytime", "Daytime", 10 * 60, 17 * 60),
    ("evening", "Evening", 17 * 60, 22 * 60),
    ("night", "Night", 22 * 60, 31 * 60),
)


def parse_day_schedule(raw: dict[str, Any], station_ids: set[str]) -> DaySchedule:
    """Read the optional graph-scenario extension without affecting benchmark inputs."""

    schedule_raw = raw.get("day_schedule")
    if not isinstance(schedule_raw, dict):
        raise InvalidInputError("A full-day scenario requires a day_schedule object")
    periods_raw = require_list(schedule_raw.get("periods"), "day_schedule.periods")
    if len(periods_raw) != len(EXPECTED_PERIODS):
        raise InvalidInputError("day_schedule must contain morning, daytime, evening, and night")

    periods: list[DayPeriod] = []
    for period_raw, (expected_id, expected_label, start, end) in zip(
        periods_raw, EXPECTED_PERIODS, strict=True
    ):
        if not isinstance(period_raw, dict):
            raise InvalidInputError("Each day period must be an object")
        period_id = require_text(period_raw.get("id"), "day_schedule.period.id")
        if period_id != expected_id:
            raise InvalidInputError(f"Expected period {expected_id}, got {period_id}")
        if require_int(period_raw.get("start_minute"), f"{period_id}.start_minute") != start:
            raise InvalidInputError(f"{period_id} has an invalid start time")
        if require_int(period_raw.get("end_minute"), f"{period_id}.end_minute") != end:
            raise InvalidInputError(f"{period_id} has an invalid end time")

        stations_raw = period_raw.get("stations")
        if not isinstance(stations_raw, dict) or set(stations_raw) != station_ids:
            raise InvalidInputError(f"{period_id}.stations must cover every scenario station")
        profiles: dict[str, DemandProfile] = {}
        for station_id in sorted(station_ids):
            profile_raw = stations_raw[station_id]
            if not isinstance(profile_raw, dict):
                raise InvalidInputError(f"{period_id}.{station_id} must be an object")
            profiles[station_id] = DemandProfile(
                target=require_int(profile_raw.get("target"), f"{period_id}.{station_id}.target"),
                collection_required=require_int(
                    profile_raw.get("collection_required", 0),
                    f"{period_id}.{station_id}.collection_required",
                ),
                rentals=require_int(
                    profile_raw.get("rentals", 0), f"{period_id}.{station_id}.rentals"
                ),
                returns_charged=require_int(
                    profile_raw.get("returns_charged", 0),
                    f"{period_id}.{station_id}.returns_charged",
                ),
                returns_low=require_int(
                    profile_raw.get("returns_low", 0), f"{period_id}.{station_id}.returns_low"
                ),
            )
            if profiles[station_id].rentals > profiles[station_id].target:
                raise InvalidInputError(
                    f"{period_id}.{station_id}: rentals exceed the rebalancing target"
                )

        rentals = sum(profile.rentals for profile in profiles.values())
        returns = sum(
            profile.returns_charged + profile.returns_low for profile in profiles.values()
        )
        if rentals != returns:
            raise InvalidInputError(
                f"{period_id}: rentals ({rentals}) must equal all returns ({returns})"
            )
        periods.append(
            DayPeriod(
                id=period_id,
                label=require_text(period_raw.get("label", expected_label), f"{period_id}.label"),
                start_minute=start,
                end_minute=end,
                stations=profiles,
                collect_all_low=bool(period_raw.get("collect_all_low", False)),
            )
        )

    weights_raw = schedule_raw.get("charging_return_weights", {})
    if not isinstance(weights_raw, dict) or not weights_raw:
        raise InvalidInputError("day_schedule.charging_return_weights must be a non-empty object")
    if any(station_id not in station_ids for station_id in weights_raw):
        raise InvalidInputError("Charging return weights reference an unknown station")
    weights = {
        station_id: require_number(value, f"charging_return_weights.{station_id}")
        for station_id, value in weights_raw.items()
    }
    if sum(weights.values()) <= 0:
        raise InvalidInputError("At least one charging return weight must be positive")
    return DaySchedule(periods=periods, charging_return_weights=weights)
