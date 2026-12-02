"""Input adapters for benchmark and road-graph scenarios."""

from .benchmark_loader import BenchmarkLoader
from .graph_loader import GraphLoader

__all__ = ["BenchmarkLoader", "GraphLoader"]
