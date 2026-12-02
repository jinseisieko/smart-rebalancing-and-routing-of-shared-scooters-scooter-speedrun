"""Continuous four-period simulation with customer demand and night charging."""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any

from ..core import LoadedScenario, NetworkState, Planner, Router, SolverConfig
from ..execution import ExecutionEvent, ExecutionResult
from ..metrics import calculate_metrics
from ..planner import HeuristicPlanner
from .models import SimulationView
from .schedule import DayPeriod, DaySchedule, parse_day_schedule
from .service import Simulation


def _clock(minutes: int) -> str:
    """Format a timeline minute, allowing night to cross midnight."""

    return f"{(minutes // 60) % 24:02d}:{minutes % 60:02d}"


class DaySimulation:
    """Compose the existing route simulator into one persistent operating day."""

    def __init__(
        self,
        loaded: LoadedScenario,
        router: Router,
        planner: Planner | None = None,
        config: SolverConfig | None = None,
    ):
        self.loaded = loaded
        self.router = router
        self.planner = planner or HeuristicPlanner()
        self.config = config or SolverConfig()
        self.schedule: DaySchedule | None = None
        self.active: Simulation | None = None
        self.period_index = 0
        self.status = "idle"
        self.phase = "idle"
        self.awaiting_transition = False
        self.network_state = NetworkState()
        self.stocks: dict[str, tuple[int, int]] = {}
        self.period_results: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self.current_metrics: dict[str, Any] | None = None
        self.depot_ready = 0
        self.depot_low = 0
        self.charged_today = 0

    @property
    def period(self) -> DayPeriod:
        if self.schedule is None:
            raise ValueError("Start the full-day simulation first")
        return self.schedule.periods[self.period_index]

    def start(self) -> SimulationView:
        raw = self.loaded.raw_source
        if raw is None:
            raise ValueError("The loaded scenario has no source configuration")
        self.schedule = parse_day_schedule(raw, set(self.loaded.scenario.stations))
        self.period_index = 0
        self.status = "running"
        self.phase = "rebalancing"
        self.awaiting_transition = False
        self.network_state = NetworkState(period=self.period.id)
        self.stocks = {
            station_id: (station.available, station.low_battery)
            for station_id, station in self.loaded.scenario.stations.items()
        }
        self.period_results = []
        self.history = []
        self.current_metrics = None
        self.depot_ready = 0
        self.depot_low = 0
        self.charged_today = 0
        self._prepare_period()
        return self.view()

    def reset(self) -> None:
        self.active = None
        self.schedule = None
        self.status = "idle"
        self.phase = "idle"
        self.awaiting_transition = False
        self.period_results = []
        self.history = []

    def _record(self, kind: str, message: str, details: dict[str, Any] | None = None) -> None:
        event = ExecutionEvent(kind=kind, message=message, details=details or {})
        if self.active is not None and not self.awaiting_transition and self.active.state is not None:
            self.active.state.events.append(event)
        else:
            self.history.append(asdict(event))

    def _prepare_period(self) -> None:
        """Create a scenario from carried stock, then solve before the slot starts."""

        base = self.loaded.scenario
        period = self.period
        stations = {}
        for station_id, station in base.stations.items():
            profile = period.stations[station_id]
            available, low_battery = self.stocks[station_id]
            collection_required = (
                low_battery
                if period.collect_all_low
                else min(low_battery, profile.collection_required)
            )
            stations[station_id] = replace(
                station,
                available=available,
                low_battery=low_battery,
                target=profile.target,
                collection_required=collection_required,
            )
        scenario = replace(
            base,
            id=f"{base.id}_{period.id}",
            period=period.id,
            stations=stations,
        )
        if self.active is not None:
            self.network_state = self.active.network_state
        self.network_state = NetworkState(
            period=period.id,
            blocked_edges=self.network_state.blocked_edges,
            traffic_multipliers=dict(self.network_state.traffic_multipliers),
            revision=self.network_state.revision + (1 if self.period_index else 0),
        )
        plan = self.planner.plan(scenario, self.router, self.network_state, self.config)
        self.active = Simulation(self.router)
        self.active.start(scenario, plan, self.network_state)
        self.awaiting_transition = False
        self.current_metrics = None
        self.phase = "rebalancing"
        self._record(
            "period_started",
            f"{period.label} rebalancing started at {_clock(period.start_minute)}",
            {
                "period": period.id,
                "routes": len(plan.routes),
                "available": sum(stock[0] for stock in self.stocks.values()),
                "low_battery": sum(stock[1] for stock in self.stocks.values()),
                "depot_ready": self.depot_ready,
                "depot_low": self.depot_low,
            },
        )

    def _finalize_period(self) -> None:
        if self.active is None or self.active.scenario is None or self.active.state is None:
            raise ValueError("No active period to finalize")
        if self.awaiting_transition:
            return
        result = ExecutionResult(feasible=True, violations=[], state=self.active.state)
        metrics = calculate_metrics(self.active.scenario, result)
        self.current_metrics = metrics.to_dict()
        self.stocks = {
            station_id: (station.available, station.low_battery)
            for station_id, station in self.active.state.stations.items()
        }
        self.depot_ready += self.active.state.depot_ready
        self.depot_low += self.active.state.depot_low
        self.period_results.append(
            {
                "period": self.period.id,
                "label": self.period.label,
                "metrics": self.current_metrics,
                "initial_stock": {
                    station_id: station.available
                    for station_id, station in self.active.scenario.stations.items()
                },
                "final_stock": {station_id: stock[0] for station_id, stock in self.stocks.items()},
                "demand": None,
            }
        )
        self._record(
            "period_completed",
            f"{self.period.label} routes completed; {metrics.unmet_target} unmet target",
            {
                "period": self.period.id,
                "distance_km": metrics.total_distance_km,
                "makespan_minutes": metrics.makespan_minutes,
                "unmet_target": metrics.unmet_target,
                "uncollected": metrics.uncollected,
            },
        )
        self.history.extend(asdict(event) for event in self.active.state.events)
        self.awaiting_transition = True
        self.phase = "period_completed"

    def _apply_demand(self) -> None:
        """Apply conserved customer trips after rebalancing and before the next slot."""

        period = self.period
        updated: dict[str, tuple[int, int]] = {}
        details: dict[str, Any] = {}
        for station_id, (available, low_battery) in self.stocks.items():
            profile = period.stations[station_id]
            if profile.rentals > available:
                self.status = "stuck"
                self.phase = "demand_blocked"
                self._record(
                    "demand_blocked",
                    f"Insufficient scooters for {period.label.lower()} demand at {station_id}",
                    {
                        "period": period.id,
                        "station_id": station_id,
                        "required": profile.rentals,
                        "available": available,
                    },
                )
                return
            updated[station_id] = (
                available - profile.rentals + profile.returns_charged,
                low_battery + profile.returns_low,
            )
            details[station_id] = {
                "rentals": profile.rentals,
                "returns_charged": profile.returns_charged,
                "returns_low": profile.returns_low,
            }
        self.stocks = updated
        if self.active is not None and self.active.state is not None:
            for station_id, (available, low_battery) in updated.items():
                self.active.state.stations[station_id].available = available
                self.active.state.stations[station_id].low_battery = low_battery
        demand = {
            "rentals": sum(profile.rentals for profile in period.stations.values()),
            "returns_charged": sum(
                profile.returns_charged for profile in period.stations.values()
            ),
            "returns_low": sum(profile.returns_low for profile in period.stations.values()),
            "stations": details,
        }
        self.period_results[-1]["demand"] = demand
        self._record(
            "demand_applied",
            f"{period.label} demand moved {demand['rentals']} scooters between zones",
            {"period": period.id, **demand},
        )

    def _charge_depot(self, distribute: bool) -> None:
        """Charge collected scooters; before night, return existing stock to hubs."""

        charged = self.depot_low
        if charged:
            self.depot_low = 0
            self.depot_ready += charged
            self.charged_today += charged
            self._record(
                "charging_completed",
                f"Charging completed for {charged} scooters",
                {"count": charged, "period": self.period.id},
            )
        if not distribute or not self.depot_ready or self.schedule is None:
            return
        amount = self.depot_ready
        weights = self.schedule.charging_return_weights
        total_weight = sum(weights.values())
        exact = {
            station_id: amount * weight / total_weight for station_id, weight in weights.items()
        }
        allocation = {station_id: int(value) for station_id, value in exact.items()}
        remainder = amount - sum(allocation.values())
        by_fraction = sorted(
            weights,
            key=lambda station_id: (exact[station_id] - allocation[station_id], station_id),
            reverse=True,
        )
        for station_id in by_fraction[:remainder]:
            allocation[station_id] += 1
        for station_id, count in allocation.items():
            available, low_battery = self.stocks[station_id]
            self.stocks[station_id] = (available + count, low_battery)
        self.depot_ready = 0
        self._record(
            "charged_stock_returned",
            f"Returned {amount} charged scooters to stations for night rebalancing",
            {"count": amount, "allocation": allocation},
        )

    def step(self) -> SimulationView:
        """Execute one stop or one period transition; live mode repeats this method."""

        if self.active is None or self.status not in {"running", "stuck"}:
            return self.view()
        if self.status == "stuck":
            return self.view()
        if self.awaiting_transition:
            self._apply_demand()
            if self.status == "stuck":
                return self.view()
            if self.schedule is not None and self.period_index == len(self.schedule.periods) - 1:
                self._charge_depot(distribute=False)
                self.status = "completed"
                self.phase = "day_completed"
                self._record(
                    "day_completed",
                    "Full operating day completed; morning readiness achieved",
                    self._day_metrics(),
                )
                return self.view()
            self.period_index += 1
            if self.period.id == "night":
                self._charge_depot(distribute=True)
            self._prepare_period()
            return self.view()

        self.active.step()
        if self.active.status == "stuck":
            self.phase = "stuck"
        elif self.active.status == "completed":
            self._finalize_period()
        return self.view()

    def block_edge(self, edge_id: str) -> SimulationView:
        if self.active is None:
            raise ValueError("Start the full-day simulation before changing roads")
        self.active.block_edge(edge_id)
        self.phase = "stuck" if self.active.status == "stuck" else self.phase
        return self.view()

    def unblock_edge(self, edge_id: str) -> SimulationView:
        if self.active is None:
            raise ValueError("Start the full-day simulation before changing roads")
        self.active.unblock_edge(edge_id)
        if self.active.status == "running":
            self.phase = "rebalancing"
        return self.view()

    def change_traffic(self, edge_id: str, multiplier: float) -> SimulationView:
        if self.active is None:
            raise ValueError("Start the full-day simulation before changing traffic")
        self.active.change_traffic(edge_id, multiplier)
        return self.view()

    def _day_metrics(self) -> dict[str, Any]:
        metrics = [result["metrics"] for result in self.period_results]
        if (
            self.active is not None
            and not self.awaiting_transition
            and self.active.scenario is not None
        ):
            current = self.active.view().metrics
            if current:
                metrics.append(current)
        return {
            "unmet_target": sum(item["unmet_target"] for item in metrics),
            "uncollected": sum(item["uncollected"] for item in metrics),
            "total_distance_km": sum(item["total_distance_km"] for item in metrics),
            "total_vehicle_minutes": sum(item["total_vehicle_minutes"] for item in metrics),
            "parallel_minutes": sum(item["makespan_minutes"] for item in metrics),
            "makespan_minutes": max((item["makespan_minutes"] for item in metrics), default=0.0),
            "score": sum(item["score"] for item in metrics),
            "completed_periods": len(self.period_results),
            "charged_scooters": self.charged_today,
            "depot_ready": self.depot_ready,
            "depot_low": self.depot_low,
            "station_ready": sum(stock[0] for stock in self.stocks.values()),
            "station_low": sum(stock[1] for stock in self.stocks.values()),
        }

    def _timeline(self) -> list[dict[str, Any]]:
        if self.schedule is None:
            return []
        results = {result["period"]: result for result in self.period_results}
        timeline = []
        for index, period in enumerate(self.schedule.periods):
            if index < self.period_index or self.status == "completed":
                status = "completed"
            elif index == self.period_index:
                status = "current"
            else:
                status = "upcoming"
            result = results.get(period.id)
            timeline.append(
                {
                    "id": period.id,
                    "label": period.label,
                    "start_minute": period.start_minute,
                    "end_minute": period.end_minute,
                    "time_range": f"{_clock(period.start_minute)}–{_clock(period.end_minute)}",
                    "status": status,
                    "metrics": result["metrics"] if result else None,
                    "demand": result["demand"] if result else None,
                }
            )
        return timeline

    def view(self) -> SimulationView:
        if self.active is None or self.schedule is None:
            return SimulationView(
                status=self.status,
                network_revision=self.network_state.revision,
                mode="day",
                phase=self.phase,
                periods=self._timeline(),
                day_metrics=self._day_metrics(),
            )
        view = self.active.view()
        view.mode = "day"
        view.status = "stuck" if self.active.status == "stuck" else self.status
        view.phase = self.phase
        view.period = self.period.id
        view.period_label = self.period.label
        view.period_index = self.period_index
        view.periods = self._timeline()
        view.clock_minutes = (
            self.period.end_minute if self.awaiting_transition else self.period.start_minute
        )
        view.clock = _clock(view.clock_minutes)
        view.day_metrics = self._day_metrics()
        view.depot_ready = self.depot_ready
        view.depot_low = self.depot_low
        if self.current_metrics is not None:
            view.metrics = self.current_metrics
        if self.status == "completed":
            morning = self.schedule.periods[0]
            for station in view.stations:
                target = morning.stations[station["id"]].target
                station["target"] = target
                station["deficit"] = max(0, target - station["available"])
        current_events = [] if self.awaiting_transition else [asdict(event) for event in self.active.state.events]
        view.events = (self.history + current_events)[-150:]
        return view
