"""People in every position an organization can put them in, and the project they reach."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import uuid

from httpx import AsyncClient

from dooservice_orchestrator.modules.access.domain import Permission, ProjectRole
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.identity.constants import SESSION_COOKIE_NAME
from dooservice_orchestrator.modules.identity.domain import User
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.orgs.domain import Organization, OrgRole
from dooservice_orchestrator.modules.projects.models import ProjectAgentModel
from dooservice_orchestrator.modules.resources.models import UsageCurrentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_protocol.jobs import JobKind


class Caller(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    DEVELOPER = "developer"
    TRUSTED_DEVELOPER = "trusted-developer"
    VIEWER = "viewer"
    SCOPED_ELSEWHERE = "viewer-scoped-elsewhere"
    OUTSIDER = "outsider"

    @property
    def org_role(self) -> OrgRole | None:
        return {
            Caller.OWNER: OrgRole.OWNER,
            Caller.ADMIN: OrgRole.ADMIN,
            Caller.DEVELOPER: OrgRole.DEVELOPER,
            Caller.TRUSTED_DEVELOPER: OrgRole.DEVELOPER,
            Caller.VIEWER: OrgRole.VIEWER,
            Caller.SCOPED_ELSEWHERE: OrgRole.VIEWER,
        }.get(self)

    @property
    def project_permissions(self) -> frozenset[Permission] | None:
        """Written out rather than read from the standing adapter, so the matrix checks it too."""
        match self:
            case Caller.OWNER | Caller.ADMIN:
                return ProjectRole.ADMIN.permissions
            case Caller.DEVELOPER:
                return ProjectRole.DEVELOPER.permissions
            case Caller.TRUSTED_DEVELOPER:
                return ProjectRole.DEVELOPER.permissions | {Permission.ENVIRONMENT_CONSOLE_PRODUCTION}
            case Caller.VIEWER:
                return ProjectRole.VIEWER.permissions
            case _:
                return None

    @classmethod
    def org_callers(cls) -> list[Caller]:
        return [cls.OWNER, cls.ADMIN, cls.DEVELOPER, cls.VIEWER, cls.OUTSIDER]


class Sessions:
    """One signed-in session per caller, made once and swapped onto the client per request."""

    def __init__(self, client: AsyncClient) -> None:
        self.client = client
        self.users: dict[Caller, User] = {}
        self.cookies: dict[Caller, str] = {}
        self.not_unlocked = ""

    @classmethod
    async def open(cls, factory: Factory) -> Sessions:
        sessions = cls(factory.client)
        for caller in Caller:
            user = await factory.user(f"{caller}@example.com")
            await factory.sign_in(user)
            sessions.users[caller] = user
            sessions.cookies[caller] = factory.client.cookies[SESSION_COOKIE_NAME]
        await factory.sign_in(sessions.users[Caller.OWNER], unlocked=False)
        sessions.not_unlocked = factory.client.cookies[SESSION_COOKIE_NAME]
        await factory.org(sessions.users[Caller.OUTSIDER], name="elsewhere")
        return sessions

    def act_as(self, caller: Caller | None) -> None:
        self.client.cookies.clear()
        if caller is not None:
            self.client.cookies.set(SESSION_COOKIE_NAME, self.cookies[caller])

    def act_without_a_fresh_code(self) -> None:
        self.client.cookies.clear()
        self.client.cookies.set(SESSION_COOKIE_NAME, self.not_unlocked)


@dataclass
class World:
    """An organization with every caller in it, a project, and a decoy project only the scoped
    viewer is named on. Each has one development environment its server reported; the decoy's
    is busy with a job, so a route that leaks another project's environment shows it."""

    organization: Organization
    agent: AgentModel
    project: ProjectAgentModel
    decoy: ProjectAgentModel
    environment: UsageCurrentModel
    decoy_environment: UsageCurrentModel

    @classmethod
    async def build(cls, factory: Factory, sessions: Sessions, locked: bool = False) -> World:
        owner = sessions.users[Caller.OWNER]
        organization = await factory.org(owner, name=f"org-{uuid.uuid4().hex[:8]}")
        for caller in (
            Caller.ADMIN,
            Caller.DEVELOPER,
            Caller.TRUSTED_DEVELOPER,
            Caller.VIEWER,
            Caller.SCOPED_ELSEWHERE,
        ):
            role = caller.org_role
            assert role is not None
            await factory.org_member(organization, sessions.users[caller], role)
        await factory.org_members.set_role(
            organization.id, sessions.users[Caller.TRUSTED_DEVELOPER].id, OrgRole.DEVELOPER, production_console=True
        )
        agent = await factory.agent(owner_org_id=organization.id)
        project = await factory.project(
            owner, agent, name=f"p{uuid.uuid4().hex[:10]}", locked=locked, org_id=organization.id
        )
        decoy = await factory.project(owner, agent, name=f"p{uuid.uuid4().hex[:10]}", org_id=organization.id)
        await factory.scoped_to(organization, sessions.users[Caller.SCOPED_ELSEWHERE], decoy.project_id)
        decoy_environment = await factory.usage(agent, decoy, organization, mode="development")
        await JobRepository().record(
            uuid.uuid4(), agent.id, None, str(JobKind.SUBMODULE_SYNC), str(decoy_environment.environment_id)
        )
        return cls(
            organization=organization,
            agent=agent,
            project=project,
            decoy=decoy,
            environment=await factory.usage(agent, project, organization, mode="development"),
            decoy_environment=decoy_environment,
        )

    def path_values(self, **overrides: str) -> dict[str, str]:
        """Every other path parameter gets an id nothing has, which only matters past the guard."""
        values = {
            "project_id": str(self.project.project_id),
            "environment_id": str(self.environment.environment_id),
            "org_id": str(self.organization.id),
            "agent_pk": str(self.agent.id),
        }
        return Unnamed({**values, **overrides})


class Unnamed(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return str(uuid.uuid4())
