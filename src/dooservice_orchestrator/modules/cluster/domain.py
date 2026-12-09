from __future__ import annotations


class EveryReplica:
    """Marks a periodic task that keeps something of its own process up to date, such as a
    cache, so every replica runs it instead of only the leader."""
