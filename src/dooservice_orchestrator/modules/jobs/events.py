"""Events about jobs. Imports nothing of the platform, so any module may import it."""

from __future__ import annotations

import uuid

import msgspec


class JobChanged(msgspec.Struct, frozen=True):
    """A job was queued, started or settled; a step of progress is not a change."""

    job_id: uuid.UUID
    agent_pk: uuid.UUID
    status: str
    environment_id: str
