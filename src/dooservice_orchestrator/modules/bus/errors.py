from __future__ import annotations

from dooservice_kernel.errors import UnavailableError


class BusDisconnectedError(UnavailableError):
    code = "bus_disconnected"
    title = "Bus Disconnected"

    def __init__(self) -> None:
        super().__init__("the orchestrator is not connected to NATS")
