from __future__ import annotations

from dooservice_kernel.errors import BadRequestError, NotFoundError, UnavailableError, UpstreamError


class CloudNotConfiguredError(NotFoundError):
    code = "cloud_not_configured"
    title = "Cloud Not Configured"

    def __init__(self, cloud: str) -> None:
        super().__init__(f"this organization has no {cloud} key saved")


class CloudRejectedError(UpstreamError):
    code = "cloud_rejected"
    title = "Cloud Rejected"

    def __init__(self, cloud: str, reason: str) -> None:
        super().__init__(f"{cloud} answered: {reason}")


class ServerNameNotUsableError(BadRequestError):
    code = "server_name_not_usable"
    title = "Server Name Not Usable"

    def __init__(self, name: str) -> None:
        super().__init__(f"'{name}' cannot be a server name: use letters, digits and hyphens")


class ProvisionedServerNotFoundError(NotFoundError):
    code = "provisioned_server_not_found"
    title = "Server Not Found"

    def __init__(self, server_id: str) -> None:
        super().__init__(f"no server {server_id} was created from here")


class ProvisioningNotConfiguredError(UnavailableError):
    code = "provisioning_not_configured"
    title = "Provisioning Not Configured"

    def __init__(self) -> None:
        super().__init__("this platform has no agent NATS address set, so a new server could not reach it")
