"""Events about projects. Imports nothing of the platform, so any module may import it."""

from __future__ import annotations

import uuid

import msgspec


class ProjectDeleted(msgspec.Struct, frozen=True):
    """A project is gone: every module deletes what it keeps of it."""

    project_id: uuid.UUID


class ProjectsReconciled(msgspec.Struct, frozen=True):
    """The projects that exist, published daily: rows of any other project are leftovers
    from a missed deletion and go."""

    existing: frozenset[uuid.UUID]
