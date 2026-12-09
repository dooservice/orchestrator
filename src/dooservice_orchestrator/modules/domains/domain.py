"""Values of the platform's zone that other modules name: who owns a hostname, and what a
reconciliation of the zone found."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class HostnameOwner(StrEnum):
    """What a hostname belongs to, and therefore what retires it."""

    AGENT = "agent"
    ENVIRONMENT = "environment"
    #: Names under a server's domain no environment has; its status page answers them.
    SERVER_WILDCARD = "server-wildcard"


@dataclass
class Reconciliation:
    checked: int = 0
    republished: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{self.checked} checked", f"{len(self.republished)} republished"]
        if self.failed:
            parts.append(f"{len(self.failed)} failed")
        return ", ".join(parts)
