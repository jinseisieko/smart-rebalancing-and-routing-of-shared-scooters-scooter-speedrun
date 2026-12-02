"""A* path quality, traffic, and road-closure tests."""

from __future__ import annotations

import unittest

from scooter_rebalancing.core import (
    NetworkState,
    NoPathError,
    Place,
    RoadEdge,
    RoadNetwork,
    RoadNode,
)
from scooter_rebalancing.routing import GraphRouter


class GraphRouterTests(unittest.TestCase):
    def setUp(self):
        nodes = {
            "a": RoadNode("a", 0, 0),
            "b": RoadNode("b", 1, 0),
            "c": RoadNode("c", 0.5, 0.5),
            "d": RoadNode("d", 2, 0),
        }
        edges = {
            "direct": RoadEdge("direct", "a", "b", 1, 10),
            "a_c": RoadEdge("a_c", "a", "c", 0.6, 2),
            "c_b": RoadEdge("c_b", "c", "b", 0.6, 2),
            "b_d": RoadEdge("b_d", "b", "d", 1, 2, bidirectional=False),
        }
        places = {
            "a": Place("a", 0, 0, "a"),
            "b": Place("b", 1, 0, "b"),
            "d": Place("d", 2, 0, "d"),
        }
        self.router = GraphRouter(places, RoadNetwork(nodes, edges))

    def test_astar_minimizes_time_not_distance(self):
        path = self.router.shortest_path("a", "b", NetworkState())
        self.assertEqual(path.edge_ids, ["a_c", "c_b"])
        self.assertAlmostEqual(path.travel_minutes, 4)
        self.assertAlmostEqual(path.distance_km, 1.2)

    def test_blocked_detour_uses_direct_edge(self):
        path = self.router.shortest_path(
            "a",
            "b",
            NetworkState(blocked_edges=frozenset({"a_c"})),
        )
        self.assertEqual(path.edge_ids, ["direct"])
        self.assertAlmostEqual(path.travel_minutes, 10)

    def test_live_and_period_multipliers_multiply(self):
        network = self.router.network
        network.edges["direct"].period_multipliers["morning"] = 2
        path = self.router.shortest_path(
            "a",
            "b",
            NetworkState(
                period="morning",
                blocked_edges=frozenset({"a_c"}),
                traffic_multipliers={"direct": 1.5},
            ),
        )
        self.assertAlmostEqual(path.travel_minutes, 30)

    def test_directed_unreachable_destination_is_explicit(self):
        with self.assertRaises(NoPathError):
            self.router.shortest_path("d", "a", NetworkState())

    def test_zero_length_path(self):
        path = self.router.shortest_path("a", "a", NetworkState())
        self.assertEqual(path.distance_km, 0)
        self.assertEqual(path.travel_minutes, 0)
        self.assertEqual(path.edge_ids, [])


if __name__ == "__main__":
    unittest.main()
