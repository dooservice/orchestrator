"""What the application assembles the replicas with: the registry that holds periodic work to the leader."""

from __future__ import annotations

from .gate import LeaderGatedRegistry, LeaderOnly

__all__ = [
    "LeaderGatedRegistry",
    "LeaderOnly",
]
