"""Who may do what on a project, for the modules that guard their routes with it."""

from __future__ import annotations

from .dependencies import AccessServiceDep
from .service import AccessService

__all__ = [
    "AccessService",
    "AccessServiceDep",
]
