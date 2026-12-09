from __future__ import annotations

from typing import Protocol
import uuid

from dooservice_orchestrator.modules.audience.domain import AlertAddress

from .domain import AlertSeverity


class AlertRecipientPort(Protocol):
    """Who hears an organization's alerts: its owner, administrators and the addresses it added."""

    async def recipients(self, org_id: uuid.UUID, severity: AlertSeverity | None) -> list[AlertAddress]:
        """`severity=None` is a test mail, heard by everyone who hears anything."""
        ...
