from __future__ import annotations

import logging
import uuid

from spica.database.unit_of_work import UnitOfWork
from spica.events.events import Events

from dooservice_orchestrator.modules.access.api import AccessService
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.agents.domain import Agent, AgentPk
from dooservice_orchestrator.modules.agents.errors import AgentNotUsableError, AgentOfflineError
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.certificates.api import BackgroundIssuing, CertificateService
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.orgs.api import OrgService
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_protocol import EnvironmentMode
from dooservice_protocol.jobs import JobKind

from .constants import DEFAULT_AUTO_BACKUP_ENABLED
from .domain import ProjectAccess, ProjectId
from .errors import ProjectNameReservedError, ProjectNameTakenError
from .events import ProjectDeleted
from .names import ProjectNames
from .ports import (
    CodeReadingPort,
    GitHubIntegrationPort,
    ProjectQuotaPort,
    ProjectResourcesPort,
)
from .repository import ProjectRepository
from .schemas import CreateProjectRequest


class CreatedProject:
    def __init__(
        self,
        project_id: ProjectId,
        org_id: uuid.UUID,
        environment_id: uuid.UUID,
        env_job_id: uuid.UUID,
        agent_reply: dict,
        agent: Agent,
    ) -> None:
        self.project_id = project_id
        self.org_id = org_id
        self.environment_id = environment_id
        self.env_job_id = env_job_id
        self.agent_reply = agent_reply
        self.agent = agent


log = logging.getLogger(__name__)


class ProjectService:
    """Multi-step project flows, create and delete. Single-step operations stay in the router."""

    def __init__(
        self,
        transport: JobTransport,
        projects: ProjectRepository,
        agents: AgentRepository,
        access: AccessService,
        github: GitHubIntegrationPort,
        dispatcher: JobDispatcher,
        orgs: OrgService,
        resources: ProjectResourcesPort,
        domains: PlatformDomainsPort,
        code_reading: CodeReadingPort,
        quota: ProjectQuotaPort,
        certificates: CertificateService | None = None,
        events: Events | None = None,
    ) -> None:
        self.transport = transport
        self.events = events
        self.projects = projects
        self.agents = agents
        self.access = access
        self.github = github
        self.dispatcher = dispatcher
        self.orgs = orgs
        self.resources = resources
        self.domains = domains
        self.code_reading = code_reading
        self.quota = quota
        self.issuing = BackgroundIssuing(certificates)

    async def create(self, user_id: uuid.UUID, data: CreateProjectRequest) -> CreatedProject:
        organization = await self.orgs.resolve_default(data.org_id, user_id, OrgRole.DEVELOPER)
        await self.quota.ensure_room_for_project(
            organization.org_id, await self.projects.count_for_org(organization.org_id)
        )
        agent = await self.server_for(data.agent_pk, organization.org_id)

        if ProjectNames.reserved(data.name):
            raise ProjectNameReservedError(data.name)
        if await self.projects.name_exists(data.name) or await self.domains.is_taken(data.name):
            raise ProjectNameTakenError(data.name, self.domains.base_domain)

        if data.has_repository and data.repo_full_name:
            verified = await self.github.verify_repo(user_id, data.repo_full_name, data.repo_id)
            data = data.model_copy(
                update={
                    "repo_full_name": verified.repo_full_name,
                    "repo_id": verified.repo_id,
                    "default_branch": data.default_branch or verified.default_branch,
                }
            )

        environment_id = uuid.uuid4()
        await self.resources.claim_room(agent.id, environment_id, data.production_workers)
        try:
            return await self.create_on_server(user_id, organization.org_id, agent, data, environment_id)
        except BaseException:
            await self.resources.release_room(agent.id, environment_id)
            raise

    async def create_on_server(
        self, user_id: uuid.UUID, org_id: uuid.UUID, agent: Agent, data: CreateProjectRequest, environment_id: uuid.UUID
    ) -> CreatedProject:
        reply = await self.transport.request_agent(
            agent.agent_id,
            str(JobKind.PROJECT_CREATE),
            {
                "name": data.name,
                "has_repository": data.has_repository,
                "odoo_version": data.odoo_version,
                "timezone": data.timezone,
                "language": data.language,
                "repo_full_name": data.repo_full_name,
            },
        )
        project_id = uuid.UUID(reply["project_id"])
        await self.resources.room_belongs(environment_id, project_id)

        async with UnitOfWork.atomic():
            await self.projects.register(
                project_id,
                agent.id,
                user_id,
                org_id,
                project_name=data.name,
                odoo_version=data.odoo_version,
                region=agent.region,
                has_repository=data.has_repository,
                repo_full_name=data.repo_full_name,
            )
            await self.resources.create(project_id, data.production_workers)

        linked = None
        reading: dict = {}
        if data.has_repository and data.repo_full_name and data.repo_id:
            linked = await self.github.link_repo(
                project_id, user_id, data.repo_full_name, data.repo_id, data.default_branch, reply.get("public_key")
            )
            reading = await self.code_reading.for_branch(
                ProjectAccess.of_owner(await self.projects.get(project_id), agent),
                linked.default_branch if linked else data.default_branch,
            )

        branch = linked.default_branch if linked else None
        if linked is not None:
            await self.github.save_env_branch(project_id, environment_id, linked.default_branch)

        primary_domain = await self.domains.publish(
            self.domains.environment_name(data.name, EnvironmentMode.PRODUCTION, environment_id),
            agent.server_ip,
            HostnameOwner.ENVIRONMENT,
            str(environment_id),
            project_id=project_id,
            agent_pk=agent.id,
            suffix=agent.domain_suffix,
        )
        if agent.private:
            self.issuing.start(agent)

        env_job_id = await self.dispatcher.dispatch(
            agent.id,
            agent.agent_id,
            str(JobKind.ENV_PROVISION),
            {
                "project_id": str(project_id),
                "project_name": data.name,
                "mode": str(EnvironmentMode.PRODUCTION),
                "primary_domain": primary_domain,
                "environment_id": str(environment_id),
                "odoo_version": data.odoo_version,
                "admin_email": data.admin_email,
                "admin_password": data.admin_password,
                "timezone": data.timezone,
                "language": data.language,
                "repo_full_name": linked.repo_full_name if linked else None,
                "branch": branch,
                "has_repository": data.has_repository,
                "neutralize": False,
                "auto_backup_enabled": DEFAULT_AUTO_BACKUP_ENABLED,
                "base_workers": data.production_workers,
                **reading,
            },
            user_id,
            environment_id=str(environment_id),
        )
        return CreatedProject(project_id, org_id, environment_id, env_job_id, reply, agent)

    async def server_for(self, agent_pk: AgentPk, org_id: uuid.UUID) -> Agent:
        """Checks only that the agent is usable by the organization and online; room is
        claimed separately for the production instance."""
        agent = await self.agents.get(agent_pk)
        if not agent.usable_by(org_id):
            raise AgentNotUsableError(str(agent_pk))
        if not agent.online:
            raise AgentOfflineError(str(agent_pk))
        return agent

    async def delete(self, access: ProjectAccess) -> None:
        """Platform state goes first; the job clearing the server is dispatched last and
        arrives when the agent is back, so an unreachable agent cannot block the deletion.

        `ProjectDeleted` lets each module remove its own rows, so no table is forgotten.
        """
        project_id = access.project_id
        await self.github.cleanup_project(project_id)
        await self.domains.retract_project(project_id)
        await self.projects.delete(project_id)
        if self.events is not None:
            await self.events.publish(ProjectDeleted(project_id))
        await self.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.PROJECT_DELETE),
            {"project_id": str(project_id), "name": access.mapping.project_name},
            user_id=access.user_id,
        )
