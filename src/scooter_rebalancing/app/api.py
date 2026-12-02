"""Standard-library REST API and static dashboard server."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..core import LoadedScenario, NetworkState, SolverConfig
from ..planner import HeuristicPlanner
from ..simulation import DaySimulation, Simulation, SimulationView
from .orchestrator import SolveResponse, load_scenario, solve_file


class ApplicationService:
    """Thread-safe orchestration state for the local demonstration server."""

    def __init__(self, scenario_path: Path, config: SolverConfig | None = None):
        self.scenario_path = scenario_path
        self.examples_dir = scenario_path.parent.resolve()
        self.config = config or SolverConfig()
        self.loaded, self.router = load_scenario(scenario_path)
        self.last_solution: SolveResponse | None = None
        self.simulation: Simulation | None = None
        self.day_simulation: DaySimulation | None = None
        self.lock = threading.RLock()

    def _scenario_payload(self) -> dict[str, Any]:
        scenario = self.loaded.scenario
        network = self.loaded.road_network
        return {
            "id": scenario.id,
            "period": scenario.period,
            "depot_place_id": scenario.depot_place_id,
            "places": [asdict(place) for place in scenario.places.values()],
            "stations": [asdict(station) for station in scenario.stations.values()],
            "trucks": [asdict(truck) for truck in scenario.trucks.values()],
            "nodes": [asdict(node) for node in network.nodes.values()] if network else [],
            "edges": [asdict(edge) for edge in network.edges.values()] if network else [],
            "supports_full_day": bool(
                scenario.period == "morning"
                and self.loaded.raw_source
                and self.loaded.raw_source.get("day_schedule")
            ),
        }

    def _view(self) -> SimulationView:
        if self.day_simulation is not None:
            return self.day_simulation.view()
        if self.simulation is not None:
            return self.simulation.view()
        return SimulationView(status="idle", network_revision=0)

    def snapshot(self) -> dict[str, Any]:
        view = self._view()
        return {
            "scenario": self._scenario_payload(),
            "simulation": asdict(view),
            "solution": self.last_solution.to_dict() if self.last_solution else None,
            "config": asdict(self.config),
        }

    def load(self, scenario_name: str) -> dict[str, Any]:
        """Load only a named JSON file from the configured examples directory."""

        safe_name = Path(scenario_name).name
        if safe_name != scenario_name or not safe_name.endswith(".json"):
            raise ValueError("Scenario name must be a JSON filename from the examples directory")
        path = (self.examples_dir / safe_name).resolve()
        if path.parent != self.examples_dir or not path.is_file():
            raise ValueError(f"Unknown example scenario: {scenario_name}")
        loaded, router = load_scenario(path)
        self.scenario_path = path
        self.loaded = loaded
        self.router = router
        self.last_solution = None
        self.simulation = None
        self.day_simulation = None
        return self.snapshot()

    def solve(self) -> dict[str, Any]:
        self.last_solution = solve_file(self.scenario_path, self.config)
        self.simulation = None
        self.day_simulation = None
        return self.snapshot()

    def start(self) -> dict[str, Any]:
        if self.last_solution is None:
            self.solve()
        assert self.last_solution is not None
        self.day_simulation = None
        self.simulation = Simulation(self.last_solution.router)
        self.simulation.start(
            self.loaded.scenario,
            self.last_solution.plan,
            NetworkState(period=self.loaded.scenario.period),
        )
        return self.snapshot()

    def start_day(self) -> dict[str, Any]:
        """Start at 07:00 and carry stock, charging, and incidents through all slots."""

        if not self._scenario_payload()["supports_full_day"]:
            raise ValueError("The loaded scenario has no full-day schedule")
        self.simulation = None
        self.last_solution = None
        self.day_simulation = DaySimulation(
            self.loaded,
            self.router,
            HeuristicPlanner(),
            self.config,
        )
        self.day_simulation.start()
        return self.snapshot()

    def step(self) -> dict[str, Any]:
        if self.day_simulation is not None:
            self.day_simulation.step()
        elif self.simulation is None:
            self.start()
        else:
            self.simulation.step()
        return self.snapshot()

    def block_edge(self, edge_id: str, blocked: bool = True) -> dict[str, Any]:
        runner = self.day_simulation or self.simulation
        if runner is None:
            raise ValueError("Start the simulation before changing a road")
        if blocked:
            runner.block_edge(edge_id)
        else:
            runner.unblock_edge(edge_id)
        return self.snapshot()

    def change_traffic(self, edge_id: str, multiplier: float) -> dict[str, Any]:
        runner = self.day_simulation or self.simulation
        if runner is None:
            raise ValueError("Start the simulation before changing traffic")
        runner.change_traffic(edge_id, multiplier)
        return self.snapshot()

    def reset(self) -> dict[str, Any]:
        if self.simulation is not None:
            self.simulation.reset()
        if self.day_simulation is not None:
            self.day_simulation.reset()
        self.simulation = None
        self.day_simulation = None
        self.last_solution = None
        return self.snapshot()


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """Serve the REST contract and the browser assets from one process."""

    service: ApplicationService
    static_dir: Path

    def log_message(self, format: str, *args: Any) -> None:
        # Keep the demo console readable; errors are still returned as JSON.
        return

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 1_000_000:
            raise ValueError("Request body is too large")
        if not length:
            return {}
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        return payload

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            self._json(200, {"status": "ok"})
            return
        if path == "/api/simulation/state":
            with self.service.lock:
                self._json(200, self.service.snapshot())
            return
        if path.startswith("/api/"):
            self._json(404, {"error": "Unknown API endpoint"})
            return
        self._static(path)

    def _static(self, path: str) -> None:
        relative = "index.html" if path in {"", "/"} else path.lstrip("/")
        candidate = (self.static_dir / relative).resolve()
        if candidate.parent != self.static_dir.resolve() or not candidate.is_file():
            self._json(404, {"error": "File not found"})
            return
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".webmanifest": "application/manifest+json",
        }
        content = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_types.get(candidate.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._body()
            with self.service.lock:
                if path == "/api/scenarios/load":
                    result = self.service.load(body.get("scenario", "graph_demo.json"))
                elif path == "/api/solve":
                    result = self.service.solve()
                elif path == "/api/simulation/start":
                    result = self.service.start()
                elif path == "/api/simulation/start-day":
                    result = self.service.start_day()
                elif path == "/api/simulation/step":
                    result = self.service.step()
                elif path == "/api/simulation/block-edge":
                    result = self.service.block_edge(str(body["edge_id"]), True)
                elif path == "/api/simulation/unblock-edge":
                    result = self.service.block_edge(str(body["edge_id"]), False)
                elif path == "/api/simulation/change-traffic":
                    result = self.service.change_traffic(
                        str(body["edge_id"]),
                        float(body["multiplier"]),
                    )
                elif path == "/api/simulation/reset":
                    result = self.service.reset()
                else:
                    self._json(404, {"error": "Unknown API endpoint"})
                    return
            self._json(200, result)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._json(400, {"error": str(error)})
        except Exception as error:
            self._json(500, {"error": str(error)})


def run_server(
    scenario_path: Path,
    host: str = "127.0.0.1",
    port: int = 8000,
    config: SolverConfig | None = None,
) -> None:
    """Run the local demonstration until interrupted."""

    service = ApplicationService(scenario_path, config)
    static_dir = Path(__file__).resolve().parents[1] / "static"
    handler = type(
        "ConfiguredDashboardHandler",
        (DashboardRequestHandler,),
        {"service": service, "static_dir": static_dir},
    )
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Scooter operations dashboard: http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
