"""The project actions other modules show; the trail itself is a port (`ports.AuditTrailDep`)."""

from __future__ import annotations

from .dependencies import ProjectActionsDep
from .project_actions import ProjectActions

__all__ = [
    "ProjectActions",
    "ProjectActionsDep",
]
