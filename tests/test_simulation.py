"""Dynamic graph execution and incident-response tests."""

from __future__ import annotations

import unittest
from pathlib import Path

from scooter_rebalancing.adapters.input import GraphLoader
from scooter_rebalancing.core import NetworkState, SolverConfig
from scooter_rebalancing.planner import TabuPlanner
from scooter_rebalancing.routing import GraphRouter
from scooter_rebalancing.simulation import Simulation

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class SimulationTests(unittest.TestCase):
    def setUp(self):
        loaded = GraphLoader().load(PROJECT_ROOT / "examples" / "graph_demo.json")
        self.scenario = loaded.scenario
        self.router = GraphRouter(self.scenario.places, loaded.road_network)
        self.network = loaded.road_network
        self.state = NetworkState(period=self.scenario.period)
        self.plan = TabuPlanner().plan(
            self.scenario,
            self.router,
            self.state,
            SolverConfig(time_budget_ms=80, max_iterations=20),
        )

    def test_blocked_road_replans_and_completes(self):
        simulation = Simulation(self.router)
        view = simulation.start(self.scenario, self.plan, self.state)
        blocked_edge = view.paths[-1]["edge_ids"][0]
        view = simulation.block_edge(blocked_edge)
        replans = [event for event in view.events if event["kind"] == "route_replanned"]
        self.assertEqual(len(replans), 1)
        self.assertNotIn(blocked_edge, replans[0]["details"]["new_edge_ids"])
        self.assertIn(blocked_edge, view.blocked_edges)
        for _ in range(100):
            if view.status != "running":
                break
            view = simulation.step()
        self.assertEqual(view.status, "completed", view.events[-3:])
        self.assertGreater(view.metrics["total_distance_km"], 0)
        completed = {route.truck_id: route for route in simulation.state.completed_routes}
        for route in view.routes:
            self.assertEqual(route["distance_km"], completed[route["truck_id"]].distance_km)
            self.assertEqual(route["minutes"], completed[route["truck_id"]].minutes)

    def test_unreachable_next_leg_marks_truck_stuck(self):
        simulation = Simulation(self.router)
        view = simulation.start(self.scenario, self.plan, self.state)
        # Isolate whichever graph node the deterministic plan visits first.
        target_node = view.paths[-1]["place_ids"][-1]
        incident_edges = [
            edge.id
            for edge in self.network.edges.values()
            if target_node in {edge.from_node, edge.to_node}
        ]
        for edge_id in incident_edges:
            view = simulation.block_edge(edge_id)
        self.assertEqual(view.status, "stuck")
        self.assertIsNone(simulation.preview)
        view = simulation.unblock_edge(incident_edges[0])
        self.assertEqual(view.status, "running")
        self.assertIsNotNone(simulation.preview)

    def test_traffic_change_increments_revision(self):
        simulation = Simulation(self.router)
        view = simulation.start(self.scenario, self.plan, self.state)
        edge_id = view.paths[-1]["edge_ids"][0]
        previous = view.network_revision
        view = simulation.change_traffic(edge_id, 2.0)
        self.assertEqual(view.network_revision, previous + 1)
        self.assertEqual(view.traffic_multipliers[edge_id], 2.0)
        self.assertEqual(view.status, "running")


if __name__ == "__main__":
    unittest.main()
