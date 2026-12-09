from __future__ import annotations

from dooservice_kernel.errors import ConflictError, ForbiddenError


class ConnectUnavailableError(ConflictError):
    code = "connect_unavailable"
    title = "Connect Unavailable"

    def __init__(self) -> None:
        super().__init__("this server cannot take a link from the panel yet; update its agent")


class ConnectNoAddressError(ConflictError):
    code = "connect_no_address"
    title = "Connect No Address"

    def __init__(self) -> None:
        super().__init__("this environment has no address to sign in at")


class ConnectProductionNeedsAdminError(ForbiddenError):
    code = "connect_production_needs_admin"
    title = "Connect Production Needs Admin"

    def __init__(self) -> None:
        super().__init__("only an admin of the project connects to production")
