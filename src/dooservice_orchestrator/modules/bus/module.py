"""The bus: the NATS connection every job and query to an agent goes through.

The application opens and closes the connection around everything else, as a boundary, and
offers it as `JobTransport`; this module is where its code and its answers live.
"""

from __future__ import annotations

from dooservice_kernel.registry import Module


class BusModule(Module):
    name = "bus"
