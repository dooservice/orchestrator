from __future__ import annotations

import uuid

from dooservice_kernel.http import Response
from pydantic import Field

from dooservice_orchestrator.modules.projects.api import ProjectResponse

from .schemas import EnvironmentListResponse


class HostingServer(Response):
    """Only what the page needs of the server: it may belong to another organization, whose
    telemetry and addresses are not this reader's."""

    agent_pk: uuid.UUID
    online: bool
    capabilities: list[str] = Field(default_factory=list)


class ProjectOverviewResponse(Response):
    project: ProjectResponse
    environments: EnvironmentListResponse
    server: HostingServer
