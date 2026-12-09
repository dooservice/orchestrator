"""Events about alerts. Imports nothing of the platform, so any module may import it."""

from __future__ import annotations

import uuid

import msgspec


class AlertChanged(msgspec.Struct, frozen=True):
    """An alert opened or was resolved; `opened` tells which."""

    alert_id: str
    org_id: uuid.UUID | None
    agent_pk: uuid.UUID
    project_id: uuid.UUID | None
    kind: str
    opened: bool
