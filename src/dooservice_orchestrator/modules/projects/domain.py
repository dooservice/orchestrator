from __future__ import annotations

from datetime import datetime
import uuid

import msgspec

from dooservice_orchestrator.modules.access.domain import MembershipAccess, ProjectRole
from dooservice_orchestrator.modules.agents.domain import Agent

ProjectId = uuid.UUID


class ProjectAgent(msgspec.Struct):
    project_id: ProjectId
    agent_id: uuid.UUID
    project_name: str
    odoo_version: str
    region: str
    has_repository: bool
    repo_full_name: str | None
    user_id: uuid.UUID
    org_id: uuid.UUID | None
    created_at: datetime
    locked: bool = False

    @property
    def org(self) -> uuid.UUID:
        """Every project has one; the column is nullable only because it predates organizations."""
        if self.org_id is None:
            raise ValueError(f"project {self.project_id} belongs to no organization")
        return self.org_id


class VerifiedRepo(msgspec.Struct):
    """A repository GitHub confirmed the user may push to, under its canonical name."""

    repo_full_name: str
    repo_id: int
    default_branch: str


class LinkedRepo(msgspec.Struct):
    repo_full_name: str
    default_branch: str


class GitHubLink(msgspec.Struct):
    repo_full_name: str
    default_branch: str
    env_branch_map: dict[str, str]


class RepoCommit(msgspec.Struct):
    """Stored when first seen, so a force-push or a deleted branch does not remove it from the history."""

    sha: str
    message: str
    author_name: str
    author_login: str = ""
    avatar_url: str = ""
    url: str = ""
    committed_at: str = ""


class ProjectAccess(msgspec.Struct):
    """The server is read with the access, as it was then: the request's answers come from it."""

    membership: MembershipAccess
    mapping: ProjectAgent
    agent: Agent

    @classmethod
    def of_owner(cls, mapping: ProjectAgent, agent: Agent) -> ProjectAccess:
        """The creator's access, before any request carries one.

        Not a bypass: creating a project makes its creator administrator.
        """
        return cls(
            membership=MembershipAccess(
                project_id=mapping.project_id,
                user_id=mapping.user_id,
                role=ProjectRole.ADMIN,
                permissions=ProjectRole.ADMIN.permissions,
            ),
            mapping=mapping,
            agent=agent,
        )

    @property
    def agent_pk(self) -> uuid.UUID:
        return self.agent.id

    @property
    def agent_id(self) -> str:
        return self.agent.agent_id

    @property
    def project_id(self) -> ProjectId:
        return self.mapping.project_id

    @property
    def user_id(self) -> uuid.UUID:
        return self.membership.user_id
