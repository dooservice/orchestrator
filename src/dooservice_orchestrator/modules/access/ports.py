"""What an organization grants inside its projects, answered by the projects module through a port.

This module never imports project data; doing so would be an import cycle.
"""

from __future__ import annotations

from typing import Protocol
import uuid

from .domain import ProjectId, ProjectStanding


class OrgStandingPort(Protocol):
    async def floor_for(self, project_id: ProjectId, user_id: uuid.UUID) -> ProjectStanding | None: ...

    async def floor_in(
        self, org_id: uuid.UUID | None, project_id: ProjectId, user_id: uuid.UUID
    ) -> ProjectStanding | None: ...

    async def floors_for(self, user_id: uuid.UUID) -> dict[ProjectId, ProjectStanding]: ...
