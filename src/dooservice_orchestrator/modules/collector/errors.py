from __future__ import annotations

from dooservice_kernel.errors import ConflictError


class CollectorUnavailableError(ConflictError):
    code = "collector_unavailable"
    title = "Cleaning Unavailable"

    def __init__(self) -> None:
        super().__init__("this server cannot clean its leftovers yet; update its agent")


class CollectorOfflineError(ConflictError):
    code = "collector_offline"
    title = "Server Offline"

    def __init__(self) -> None:
        super().__init__("this server is not connected; it cleans once it is back")
