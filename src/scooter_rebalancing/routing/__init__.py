"""Replaceable Euclidean and weighted-graph routing implementations."""

from .euclidean import EuclideanRouter
from .graph import GraphRouter

__all__ = ["EuclideanRouter", "GraphRouter"]
