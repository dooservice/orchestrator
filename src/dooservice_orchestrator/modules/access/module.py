from __future__ import annotations

from dooservice_kernel.registry import Module


class AccessModule(Module):
    """No routes or tables: membership lives in the organization, role permissions are fixed and
    the projects module provides the organization standing."""

    name = "access"

    def __init__(self) -> None:
        self.routers = ()
