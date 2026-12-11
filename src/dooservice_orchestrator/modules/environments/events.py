"""Environment events. Imports nothing of the platform, so any module may import it."""

from __future__ import annotations

import uuid

import msgspec


class EnvironmentRemoved(msgspec.Struct, frozen=True):
    """Modules drop what they keep of the environment; work still pending on it never runs."""

    project_id: uuid.UUID
    environment_id: str


class EnvironmentsGone(msgspec.Struct, frozen=True):
    """Daily, every environment a completed deletion removed: modules drop what they still keep of them."""

    environment_ids: frozenset[str]


class EnvironmentChanged(msgspec.Struct, frozen=True):
    """A job on the environment settled, so what is kept of it may have moved."""

    project_id: uuid.UUID
    environment_id: str
