"""An environment's deployments, newest first, each with the commit it took as the repository
described it when it was first seen."""

from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.projects.domain import ProjectAccess, RepoCommit
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort
from dooservice_protocol import ListedDeployment

from .constants import AGENT_UNREACHABLE
from .schemas import CommitsBetweenResponse, DeploymentListResponse, DeploymentResponse, RepoCommitResponse


class DeploymentHistory:
    def __init__(self, queries: AgentQueries, github: GitHubIntegrationPort) -> None:
        self.queries = queries
        self.github = github

    async def of(self, access: ProjectAccess, environment_id: str) -> DeploymentListResponse:
        """Empty and `unavailable` when the server did not answer, rather than the page broken."""
        try:
            reply = await self.queries.deployments(access.agent_id, environment_id)
        except AGENT_UNREACHABLE:
            return DeploymentListResponse(deployments=[], unavailable=True)
        return DeploymentListResponse(deployments=await self.described(access.project_id, reply.deployments))

    async def described(self, project_id: uuid.UUID, deployments: list[ListedDeployment]) -> list[DeploymentResponse]:
        known = await self.github.commits(project_id, [each.commit_sha for each in deployments if each.commit_sha])
        return [self.one(deployment, known.get(deployment.commit_sha)) for deployment in deployments]

    @staticmethod
    def one(deployment: ListedDeployment, commit: RepoCommit | None) -> DeploymentResponse:
        described = DeploymentResponse.model_validate(deployment)
        described.commit = RepoCommitResponse.model_validate(commit) if commit else None
        return described

    async def commits_between(self, access: ProjectAccess, base: str, head: str) -> CommitsBetweenResponse:
        commits = await self.github.commits_between(access.project_id, base, head)
        return CommitsBetweenResponse(
            known=commits is not None, commits=[RepoCommitResponse.model_validate(each) for each in commits or []]
        )
