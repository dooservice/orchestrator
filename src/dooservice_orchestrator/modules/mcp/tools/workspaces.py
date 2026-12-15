"""Working on a project's code in a workspace of the agent's own, on the server.

gitd makes it from a development environment's branch, apart from the environment, on a
branch of its own. The agent reads and writes files there, sees its diff, and publishes it
as a pull request into the environment's branch; to try it, it deploys that branch to a
copy with `deploy_branch`. Nothing reaches an environment until somebody merges.
"""

from __future__ import annotations

import logging
from typing import Any
import uuid

from dooservice_kernel.errors import DomainError
from dooservice_kernel.ports import Ports
from dooservice_transport.errors import AgentError
from fastapi import FastAPI
from mcp.server.mcpserver import MCPServer
import msgspec

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.api import EnvironmentActions
from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort
from dooservice_protocol import AgentCapability, WorkspaceArgs
from dooservice_protocol.jobs import JobKind

from ..access import ToolAccess
from ..constants import WORKSPACE_ALREADY_GONE, WORKSPACE_BRANCH, WORKSPACE_BRANCH_ID_LENGTH
from ..domain import Grant, GrantLevel
from ..errors import McpWorkspaceNotFoundError, McpWorkspacesUnavailableError
from ..models import McpWorkspaceModel
from ..repository import WorkspaceRecord
from .hints import ENDS, READS, WORKS

log = logging.getLogger(__name__)

#: What an agent is told once a job of a workspace started.
FOLLOW = "Call follow_job with job_id until its state is final."


class WorkspaceTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access
        self.record = WorkspaceRecord()

    def register(self, server: MCPServer) -> None:
        add = server.add_tool
        add(
            self.workspace_open,
            name="workspace_open",
            title="Open a code workspace",
            description=(
                "Open a workspace of a development environment's repository on the server, apart from the "
                "environment, on a branch of its own made at the environment's branch. Clone production first "
                f"to work on what it runs. {FOLLOW} Then read, write and publish in it with workspace_id."
            ),
            annotations=WORKS,
        )
        add(
            self.workspace_files,
            name="workspace_files",
            title="List a workspace's files",
            description="List the files of a workspace, all of them or those under path, without .git.",
            annotations=READS,
        )
        add(
            self.workspace_read,
            name="workspace_read",
            title="Read a file of a workspace",
            description="Read one file of a workspace, up to 256 KiB.",
            annotations=READS,
        )
        add(
            self.workspace_write,
            name="workspace_write",
            title="Write a file of a workspace",
            description=(
                "Write one file of a workspace whole, or delete it with delete. Never inside .git, through a "
                "link or in a submodule."
            ),
            annotations=WORKS,
        )
        add(
            self.workspace_diff,
            name="workspace_diff",
            title="See a workspace's changes",
            description="The unified diff of everything changed in a workspace since it was opened.",
            annotations=READS,
        )
        add(
            self.workspace_publish,
            name="workspace_publish",
            title="Publish a workspace",
            description=(
                "Commit everything changed in a workspace, as the person you work for, and publish its branch with "
                "a pull request into the environment's branch. The title and body follow the project's pull "
                "request rules; a refusal says which. Then deploy_branch that branch to a copy to try it. "
                f"{FOLLOW}"
            ),
            annotations=WORKS,
        )
        add(
            self.workspace_close,
            name="workspace_close",
            title="Close a workspace",
            description="Take a workspace away once done; what was published stays. Workspaces close after a week.",
            annotations=ENDS,
        )

    async def workspace_open(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_CONSOLE, GrantLevel.WORK)
        target = str(environment_id)
        await self.access.workable(access, target)
        await self.reachable(access)
        await self.access.admit_job(grant)
        workspace_id = uuid.uuid4()
        branch = WORKSPACE_BRANCH.format(workspace=workspace_id.hex[:WORKSPACE_BRANCH_ID_LENGTH])
        reading = await EnvironmentActions.of(self.access.app).service.reading_for(access, target)
        args = WorkspaceArgs(environment_id=target, workspace_id=str(workspace_id))
        job_id = await self.dispatch(access, JobKind.WORKSPACE_OPEN, args, reading)
        await self.record.open(workspace_id, grant, access.project_id, target, branch)
        await self.access.jobs.add(job_id, grant, str(JobKind.WORKSPACE_OPEN), target)
        await self.access.record(grant, access, "workspace_open", target, {"branch": branch})
        return {"workspace_id": str(workspace_id), "branch": branch, "job_id": str(job_id), "next": FOLLOW}

    async def workspace_files(self, workspace_id: uuid.UUID, path: str = "") -> dict[str, Any]:
        return await self.ask(workspace_id, JobKind.WORKSPACE_FILES, "workspace_files", path=path)

    async def workspace_read(self, workspace_id: uuid.UUID, path: str) -> dict[str, Any]:
        return await self.ask(workspace_id, JobKind.WORKSPACE_READ, "workspace_read", path=path)

    async def workspace_write(
        self, workspace_id: uuid.UUID, path: str, content: str = "", delete: bool = False
    ) -> dict[str, Any]:
        return await self.ask(
            workspace_id, JobKind.WORKSPACE_WRITE, "workspace_write", path=path, content=content, delete=delete
        )

    async def workspace_diff(self, workspace_id: uuid.UUID) -> dict[str, Any]:
        return await self.ask(workspace_id, JobKind.WORKSPACE_DIFF, "workspace_diff")

    async def workspace_publish(self, workspace_id: uuid.UUID, message: str, title: str, body: str) -> dict[str, Any]:
        grant, access, workspace = await self.workspace(workspace_id, Permission.CODE_PUBLISH)
        await self.access.admit_job(grant)
        person = await UserRepository().get(grant.user_id)
        token = await self.access.ports.get(GitHubIntegrationPort).sealed_token(access.project_id, access.agent_pk)
        args = WorkspaceArgs(
            environment_id=workspace.environment_id,
            workspace_id=str(workspace.id),
            message=message,
            title=title,
            body=body,
            author_name=person.display_name or person.email,
            author_email=person.email,
            requested_by=person.display_name or person.email,
            language=person.language,
            sealed_token=token,
        )
        job_id = await self.dispatch(access, JobKind.WORKSPACE_PUBLISH, args)
        await self.access.jobs.add(job_id, grant, str(JobKind.WORKSPACE_PUBLISH), workspace.environment_id)
        await self.access.record(
            grant, access, "workspace_publish", workspace.environment_id, {"branch": workspace.branch}
        )
        return {
            "job_id": str(job_id),
            "branch": workspace.branch,
            "next": f"{FOLLOW} Then deploy_branch {workspace.branch} to a copy to try it.",
        }

    async def workspace_close(self, workspace_id: uuid.UUID) -> dict[str, Any]:
        answer = await self.ask(workspace_id, JobKind.WORKSPACE_REMOVE, "workspace_close")
        await self.record.close(workspace_id)
        return answer

    async def workspace(
        self, workspace_id: uuid.UUID, permission: Permission
    ) -> tuple[Grant, ProjectAccess, McpWorkspaceModel]:
        """A workspace this connection opened, on a project its person may still work on."""
        grant = await self.access.grant()
        workspace = await self.record.of(workspace_id, grant)
        if workspace is None:
            raise McpWorkspaceNotFoundError()
        access = await self.access.project(grant, workspace.project_id, permission, GrantLevel.WORK)
        return grant, access, workspace

    async def ask(self, workspace_id: uuid.UUID, kind: JobKind, tool: str, **values: Any) -> dict[str, Any]:
        grant, access, workspace = await self.workspace(workspace_id, Permission.ENVIRONMENT_CONSOLE)
        args = WorkspaceArgs(environment_id=workspace.environment_id, workspace_id=str(workspace.id), **values)
        reply = await AgentQueries(self.access.transport).workspace(access.agent_id, kind, args)
        if kind is not JobKind.WORKSPACE_READ and kind is not JobKind.WORKSPACE_FILES:
            await self.access.record(
                grant, access, tool, workspace.environment_id, {"path": values.get("path") or None}
            )
        return reply.answer

    async def dispatch(
        self, access: ProjectAccess, kind: JobKind, args: WorkspaceArgs, extra: dict[str, Any] | None = None
    ) -> uuid.UUID:
        payload = msgspec.to_builtins(args) | (extra or {})
        dispatcher = JobDispatcher.of(self.access.app)
        target = args.environment_id
        return await dispatcher.dispatch(
            access.agent_pk, access.agent_id, str(kind), payload, access.user_id, environment_id=target
        )

    @staticmethod
    async def reachable(access: ProjectAccess) -> None:
        if not (await AgentRepository().get(access.agent_pk)).can(AgentCapability.WORKSPACES):
            raise McpWorkspacesUnavailableError()


class WorkspaceSweep:
    """Workspaces left open a week are taken away from their servers; a server that does not
    answer is asked again at the next round, one that no longer has it is not."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def run(self) -> None:
        record = WorkspaceRecord()
        queries = AgentQueries(Ports.of(self.app).get(JobTransport))
        for workspace in await record.stale():
            try:
                agent = await AgentRepository().get((await ProjectRepository().get(workspace.project_id)).agent_id)
                args = WorkspaceArgs(environment_id=workspace.environment_id, workspace_id=str(workspace.id))
                await queries.workspace(agent.agent_id, JobKind.WORKSPACE_REMOVE, args)
            except AgentError as error:
                if error.code not in WORKSPACE_ALREADY_GONE:
                    log.info("workspace %s: its server did not take it away yet", workspace.id)
                    continue
            except DomainError:
                log.info("workspace %s: its server did not take it away yet", workspace.id)
                continue
            await record.close(workspace.id)
