"""Working in development and staging: cloning, deploying a branch, rebuilding, starting and
stopping, bringing submodules in, and deleting the temporary copies the agent made.

Every tool needs a grant that may work and the person's own permission; none touches
production, which an agent only clones.
"""

from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer
from spica.fields.validated import OptionalIdentifier

from dooservice_orchestrator.fields.validated import BranchName
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.addons.api import SubmoduleSync
from dooservice_orchestrator.modules.environments.api import (
    CloneEnvironmentRequest,
    EnvironmentActions,
    TemporaryCopies,
)
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from ..access import ToolAccess
from ..domain import Grant, GrantLevel
from ..errors import McpNotAgentsEnvironmentError
from .hints import ENDS, WORKS

#: What every tool that starts a job answers with.
FOLLOW = "Call follow_job with job_id until its state is final."


class WorkTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        add = server.add_tool
        add(
            self.clone_environment,
            name="clone_environment",
            title="Clone an environment",
            description=(
                "Clone an environment, production included, into a new one with its data neutralized. "
                "temporary (the default) makes a copy on the source's branch that deletes itself after a "
                "day; otherwise it is a lasting development environment on branch, created from the "
                f"source's branch when it does not exist. backup_id clones that backup instead. {FOLLOW}"
            ),
            annotations=WORKS,
        )
        add(
            self.deploy_branch,
            name="deploy_branch",
            title="Deploy a branch",
            description=(
                "Deploy the latest commit of a branch to a development or staging environment, which "
                f"follows that branch from then on. A backup is taken first. {FOLLOW}"
            ),
            annotations=WORKS,
        )
        add(
            self.rebuild_environment,
            name="rebuild_environment",
            title="Rebuild an environment",
            description=(
                "Rebuild a development or staging environment from its branch; renew_image also moves it "
                f"to the platform's current Odoo image, backing up first. {FOLLOW}"
            ),
            annotations=WORKS,
        )
        add(
            self.start_environment,
            name="start_environment",
            title="Start an environment",
            description=f"Start a stopped development or staging environment. {FOLLOW}",
            annotations=WORKS,
        )
        add(
            self.stop_environment,
            name="stop_environment",
            title="Stop an environment",
            description=f"Stop a development or staging environment; its data stays. {FOLLOW}",
            annotations=ENDS,
        )
        add(
            self.restart_environment,
            name="restart_environment",
            title="Restart an environment",
            description=f"Restart a running development or staging environment's Odoo as it is. {FOLLOW}",
            annotations=WORKS,
        )
        add(
            self.sync_submodules,
            name="sync_submodules",
            title="Bring submodules in",
            description=(
                "Check out a development or staging environment's submodules as its branch declares them, "
                f"fetching the branch first. Refused while a deployment runs there. {FOLLOW}"
            ),
            annotations=WORKS,
        )
        add(
            self.remove_environment,
            name="remove_environment",
            title="Delete a temporary copy",
            description=(
                "Delete a temporary environment this same connection cloned, once done with it. No other "
                f"environment can be deleted here. {FOLLOW}"
            ),
            annotations=ENDS,
        )

    async def clone_environment(
        self,
        project_id: uuid.UUID,
        source_environment_id: uuid.UUID,
        temporary: bool = True,
        branch: BranchName | None = None,
        backup_id: OptionalIdentifier = "",
    ) -> dict[str, Any]:
        grant, access = await self.working(project_id, Permission.ENVIRONMENT_CREATE)
        source = str(source_environment_id)
        await self.access.environment(access, source)
        data = CloneEnvironmentRequest(temporary=temporary, branch=branch, backup_id=backup_id)
        cloned = await EnvironmentActions.of(self.access.app).clone(access, source, data)
        environment_id = str(cloned.environment_id)
        await self.access.jobs.add(cloned.job_id, grant, str(JobKind.ENV_CLONE), environment_id)
        await self.access.record(
            grant, access, "clone_environment", environment_id, {"source": source, "temporary": temporary}
        )
        return {"job_id": str(cloned.job_id), "environment_id": environment_id, "next": FOLLOW}

    async def deploy_branch(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, branch: BranchName
    ) -> dict[str, Any]:
        grant, access, target = await self.target(project_id, environment_id, Permission.ENVIRONMENT_OPERATE)
        job_id = await EnvironmentActions.of(self.access.app).deploy_branch(access, target, branch)
        return await self.started(grant, access, "deploy_branch", JobKind.GIT_PULL, job_id, target, {"branch": branch})

    async def rebuild_environment(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, renew_image: bool = False
    ) -> dict[str, Any]:
        grant, access, target = await self.target(
            project_id, environment_id, Permission.ENVIRONMENT_OPERATE, unlocked=True
        )
        actions = EnvironmentActions.of(self.access.app)
        if renew_image:
            job_id = await actions.renew_image(access, target)
            kind = JobKind.ENV_RENEW_IMAGE
        else:
            job_id = await actions.rebuild(access, target)
            kind = JobKind.ENV_REBUILD
        return await self.started(grant, access, "rebuild_environment", kind, job_id, target)

    async def start_environment(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant, access, target = await self.target(project_id, environment_id, Permission.ENVIRONMENT_OPERATE)
        job_id = await EnvironmentActions.of(self.access.app).start(access, target)
        return await self.started(grant, access, "start_environment", JobKind.ENV_START, job_id, target)

    async def stop_environment(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant, access, target = await self.target(project_id, environment_id, Permission.ENVIRONMENT_OPERATE)
        job_id = await EnvironmentActions.of(self.access.app).stop(access, target)
        return await self.started(grant, access, "stop_environment", JobKind.ENV_STOP, job_id, target)

    async def restart_environment(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant, access, target = await self.target(project_id, environment_id, Permission.ENVIRONMENT_OPERATE)
        job_id = await EnvironmentActions.of(self.access.app).restart(access, target)
        return await self.started(grant, access, "restart_environment", JobKind.ENV_RESTART, job_id, target)

    async def sync_submodules(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant, access, target = await self.target(
            project_id, environment_id, Permission.SUBMODULE_MANAGE, unlocked=True
        )
        job_id = uuid.UUID(await SubmoduleSync(self.access.app).run(access, target))
        return await self.started(grant, access, "sync_submodules", JobKind.SUBMODULE_SYNC, job_id, target)

    async def remove_environment(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant, access, target = await self.target(
            project_id, environment_id, Permission.ENVIRONMENT_DELETE, unlocked=True
        )
        temporary = target in await TemporaryCopies().of_project(access.project_id)
        if not temporary or not await self.access.jobs.cloned(grant.id, str(JobKind.ENV_CLONE), target):
            raise McpNotAgentsEnvironmentError()
        job_id = await EnvironmentActions.of(self.access.app).delete(access, target)
        return await self.started(grant, access, "remove_environment", JobKind.ENV_DELETE, job_id, target)

    async def working(
        self, project_id: uuid.UUID, permission: Permission, unlocked: bool = False
    ) -> tuple[Grant, ProjectAccess]:
        """A grant that may work, on a project its person may change, with room for one more job."""
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, permission, GrantLevel.WORK, unlocked)
        await self.access.admit_job(grant)
        return grant, access

    async def target(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, permission: Permission, unlocked: bool = False
    ) -> tuple[Grant, ProjectAccess, str]:
        grant, access = await self.working(project_id, permission, unlocked)
        target = str(environment_id)
        await self.access.workable(access, target)
        return grant, access, target

    async def started(
        self,
        grant: Grant,
        access: ProjectAccess,
        tool: str,
        kind: JobKind,
        job_id: uuid.UUID,
        environment_id: str,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        await self.access.jobs.add(job_id, grant, str(kind), environment_id)
        await self.access.record(grant, access, tool, environment_id, data)
        return {"job_id": str(job_id), "environment_id": environment_id, "next": FOLLOW}
