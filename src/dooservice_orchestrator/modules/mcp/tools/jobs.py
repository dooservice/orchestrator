from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.environments.api import EnvironmentSnapshots
from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_orchestrator.modules.jobs.errors import JobNotFoundError

from ..access import ToolAccess
from .hints import READS


class JobTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.follow_job,
            name="follow_job",
            title="Follow a job",
            description=(
                "Say where a Dooservice job is: its kind, state, stage and progress, and why it failed if"
                " it did. Call it again until the state is final."
            ),
            annotations=READS,
        )

    async def follow_job(self, job_id: uuid.UUID) -> dict[str, Any]:
        """A job of an environment of a project the grant reaches; any other reads as unknown.

        The project is looked up among the environments kept, so one still being created is
        found too: its usage is only recorded once it runs.
        """
        grant = await self.access.grant()
        job = await JobRepository().get(job_id)
        project_id = await EnvironmentSnapshots().project_of(job.environment_id)
        if project_id is None or not grant.covers(project_id):
            raise JobNotFoundError(str(job_id))
        access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
        await self.access.record(grant, access, "follow_job", job.environment_id)
        return {
            "id": str(job.id),
            "kind": job.kind,
            "state": str(job.status),
            "stage": job.stage,
            "progress": job.pct,
            "environment_id": job.environment_id,
            "error": job.error,
            "error_code": job.error_code,
            "created_at": job.created_at.isoformat(),
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        }
