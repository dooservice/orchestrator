"""Why something failed in an environment, in one answer: the job, the deployment that brought
it and the commits it took, and the lines of Odoo's log worth reading."""

from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.environments.api import DeploymentHistory
from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_orchestrator.modules.jobs.domain import Job
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort
from dooservice_protocol import DeploymentState

from ..access import ToolAccess
from ..constants import (
    FAILURE_COMMITS,
    FAILURE_CONTEXT_LINES,
    FAILURE_EXCERPT_LINES,
    FAILURE_LOG_LINES,
    FAILURE_MARKS,
)
from .hints import READS


class FailureTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.explain_failure,
            name="explain_failure",
            title="Explain a failure",
            description=(
                "Gather why something failed in an environment: the failed job (job_id, or the last one that "
                "failed there), the last deployment and the commits it brought since the one that worked, and "
                "the error lines of Odoo's log with what surrounds them. Start here when a deploy, an update or "
                "Odoo itself failed, then fix it in a workspace and try it on a copy."
            ),
            annotations=READS,
        )

    async def explain_failure(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, job_id: uuid.UUID | None = None
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_LOGS)
        await self.access.project(grant, project_id, Permission.DEPLOYMENT_READ)
        target = str(environment_id)
        await self.access.environment(access, target)
        job = await self.job(target, job_id)
        logs = await AgentQueries(self.access.transport).logs(access.agent_id, target, FAILURE_LOG_LINES)
        await self.access.record(grant, access, "explain_failure", target)
        return {
            "job": self.described(job),
            "deployment": await self.deployment(access, target),
            "log": LogExcerpt(logs.logs).useful(),
        }

    @staticmethod
    async def job(environment_id: str, job_id: uuid.UUID | None) -> Job | None:
        jobs = JobRepository()
        if job_id is None:
            return await jobs.last_failed_on(environment_id)
        found = await jobs.find(job_id)
        return found if found and found.environment_id == environment_id else None

    @staticmethod
    def described(job: Job | None) -> dict[str, Any] | None:
        if job is None:
            return None
        return {
            "id": str(job.id),
            "kind": job.kind,
            "state": str(job.status),
            "stage": job.stage,
            "error": job.error,
            "error_code": job.error_code,
            "at": job.created_at.isoformat(),
        }

    async def deployment(self, access: ProjectAccess, environment_id: str) -> dict[str, Any] | None:
        """The last deployment, and when it failed, what came in since the last one that worked."""
        history = DeploymentHistory(AgentQueries(self.access.transport), self.access.ports.get(GitHubIntegrationPort))
        listed = (await history.of(access, environment_id)).deployments
        if not listed:
            return None
        last = listed[0]
        answer: dict[str, Any] = last.model_dump(mode="json", exclude={"environment_id"})
        worked = next((each for each in listed[1:] if each.status is DeploymentState.SUCCESS), None)
        if last.status is not DeploymentState.SUCCESS and worked and worked.commit_after and last.commit_after:
            between = await history.commits_between(access, worked.commit_after, last.commit_after)
            answer["since_last_working"] = {
                "commit": worked.commit_after,
                "commits": [commit.model_dump(mode="json") for commit in between.commits[-FAILURE_COMMITS:]],
            }
        return answer


class LogExcerpt:
    """The lines of a log worth reading after a failure: each marked one with a few around it,
    and every line of a traceback, in order and never twice."""

    def __init__(self, text: str) -> None:
        self.lines = text.splitlines()

    def useful(self) -> dict[str, Any]:
        kept: set[int] = set()
        in_traceback = False
        for number, line in enumerate(self.lines):
            if "Traceback (most recent call last)" in line:
                in_traceback = True
            elif in_traceback and line and not line.startswith((" ", "\t")):
                kept.add(number)
                in_traceback = False
            if in_traceback or any(mark in line for mark in FAILURE_MARKS):
                start = max(0, number - FAILURE_CONTEXT_LINES)
                kept.update(range(start, min(len(self.lines), number + FAILURE_CONTEXT_LINES + 1)))
        chosen = [self.lines[number] for number in sorted(kept)][-FAILURE_EXCERPT_LINES:]
        return {"errors": chosen, "last": self.lines[-20:], "read": len(self.lines)}
