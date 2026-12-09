"""Who hears an organization's alerts, and how much of them."""

from __future__ import annotations

from enum import StrEnum

import msgspec

from dooservice_orchestrator.modules.alerts.domain import AlertSeverity


class AlertLevel(StrEnum):
    ALL = "all"
    CRITICAL = "critical"
    NONE = "none"

    def hears(self, severity: AlertSeverity | None) -> bool:
        """`severity=None` is a test mail, heard by every level except `NONE`."""
        if self is AlertLevel.NONE:
            return False
        return self is AlertLevel.ALL or severity in (None, AlertSeverity.CRITICAL)


class AlertAddress(msgspec.Struct, frozen=True):
    address: str
    language: str
    level: AlertLevel = AlertLevel.ALL
    leave_token: str = ""
