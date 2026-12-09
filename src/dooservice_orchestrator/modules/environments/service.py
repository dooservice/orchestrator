from __future__ import annotations

import logging
import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.certificates.api import BackgroundIssuing, CertificateService
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort, GitHubIntegrationPort
from dooservice_orchestrator.modules.resources.api import AgentCapacity
from dooservice_protocol import EnvironmentMode
from dooservice_protocol.jobs import JobKind

from .constants import DEVELOPMENT_WORKERS
from .schemas import CloneEnvironmentRequest, ProvisionEnvironmentRequest
from .snapshots import EnvironmentSnapshots
from .temporary import TemporaryCopies


class ProvisionedEnvironment:
    def __init__(self, job_id: uuid.UUID, environment_id: uuid.UUID) -> None:
        self.job_id = job_id
        self.environment_id = environment_id


log = logging.getLogger(__name__)


class EnvironmentService:
    def __init__(
        self,
        transport: JobTransport,
        github: GitHubIntegrationPort,
        dispatcher: JobDispatcher,
        domains: PlatformDomainsPort,
        agents: AgentRepository,
        code_reading: CodeReadingPort,
        certificates: CertificateService | None = None,
    ) -> None:
        self.transport = transport
        self.github = github
        self.code_reading = code_reading
        self.dispatcher = dispatcher
        self.domains = domains
        self.agents = agents
        self.capacity = AgentCapacity()
        self.issuing = BackgroundIssuing(certificates)
        self.snapshots = EnvironmentSnapshots()

    @classmethod
    def of(cls, app: FastAPI) -> EnvironmentService:
        ports = Ports.of(app)
        return cls(
            ports.get(JobTransport),
            ports.get(GitHubIntegrationPort),
            JobDispatcher.of(app),
            ports.get(PlatformDomainsPort),
            AgentRepository(),
            ports.get(CodeReadingPort),
            ports.get(CertificateService),
        )

    async def reading_for(self, access: ProjectAccess, environment_id: str) -> dict:
        link = await self.github.find_link(access.project_id)
        if link is None:
            return {}
        branch = link.env_branch_map.get(environment_id) or link.default_branch
        return await self.code_reading.for_branch(access, branch)

    async def claim_hostname(
        self, access: ProjectAccess, project_name: str, mode: EnvironmentMode, environment_id: uuid.UUID
    ) -> str:
        """The DNS record is created before the container exists: Traefik asks for a certificate as soon
        as it appears, and an HTTP-01 challenge on an unresolvable name fails and backs off.
        """
        agent = await self.agents.get(access.agent_pk)
        fqdn = await self.domains.publish(
            self.domains.environment_name(project_name, mode, environment_id),
            agent.server_ip,
            HostnameOwner.ENVIRONMENT,
            str(environment_id),
            project_id=access.project_id,
            agent_pk=access.agent_pk,
            suffix=agent.domain_suffix,
        )
        if agent.private:
            self.issuing.start(agent)
        return fqdn

    async def provision(self, access: ProjectAccess, data: ProvisionEnvironmentRequest) -> ProvisionedEnvironment:
        environment_id = uuid.uuid4()
        await self.capacity.claim(access.agent_pk, environment_id, DEVELOPMENT_WORKERS, access.project_id)
        try:
            return await self.dispatch_provision(access, data, environment_id)
        except BaseException:
            await self.capacity.release(access.agent_pk, environment_id)
            raise

    async def dispatch_provision(
        self,
        access: ProjectAccess,
        data: ProvisionEnvironmentRequest,
        environment_id: uuid.UUID,
    ) -> ProvisionedEnvironment:
        mapping = access.mapping
        link = await self.github.find_link(access.project_id)

        repo_full_name = link.repo_full_name if mapping.has_repository and link else None
        branch = (data.branch or link.default_branch) if mapping.has_repository and link else None

        if mapping.has_repository and link:
            if data.new_branch and data.branch:
                await self.github.ensure_env_branch(
                    access.project_id, data.branch, data.source_branch or link.default_branch
                )
            if branch:
                await self.github.save_env_branch(access.project_id, environment_id, branch)

        primary_domain = await self.claim_hostname(
            access, mapping.project_name, EnvironmentMode.DEVELOPMENT, environment_id
        )

        job_id = await self.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.ENV_PROVISION),
            {
                "project_id": str(access.project_id),
                "project_name": mapping.project_name,
                "mode": str(EnvironmentMode.DEVELOPMENT),
                "primary_domain": primary_domain,
                "environment_id": str(environment_id),
                "odoo_version": data.odoo_version,
                "admin_email": data.admin_email,
                "admin_password": data.admin_password,
                "timezone": data.timezone,
                "language": data.language,
                "repo_full_name": repo_full_name,
                "branch": branch,
                "has_repository": mapping.has_repository,
                "neutralize": data.neutralize,
                "base_workers": DEVELOPMENT_WORKERS,
                **(await self.code_reading.for_branch(access, branch) if branch else {}),
            },
            access.user_id,
            environment_id=str(environment_id),
        )
        await self.snapshots.expect(access.project_id, access.agent_pk, environment_id, EnvironmentMode.DEVELOPMENT)
        return ProvisionedEnvironment(job_id, environment_id)

    async def clone(
        self, access: ProjectAccess, source_environment_id: str, data: CloneEnvironmentRequest
    ) -> ProvisionedEnvironment:
        environment_id = uuid.uuid4()
        await self.capacity.claim(access.agent_pk, environment_id, DEVELOPMENT_WORKERS, access.project_id)
        try:
            cloned = await self.dispatch_clone(access, source_environment_id, data, environment_id)
        except BaseException:
            await self.capacity.release(access.agent_pk, environment_id)
            raise
        if data.temporary:
            await TemporaryCopies().remember(access.project_id, str(environment_id), access.user_id)
        return cloned

    async def dispatch_clone(
        self,
        access: ProjectAccess,
        source_environment_id: str,
        data: CloneEnvironmentRequest,
        environment_id: uuid.UUID,
    ) -> ProvisionedEnvironment:
        mapping = access.mapping
        link = await self.github.find_link(access.project_id)

        branch: str | None = None
        if mapping.has_repository and link:
            source_env_branch = link.env_branch_map.get(source_environment_id)
            if data.temporary:
                branch = source_env_branch or link.default_branch
            elif data.new_branch:
                branch = data.branch or "development"
                fork_from = data.source_branch or source_env_branch or link.default_branch
                await self.github.ensure_env_branch(access.project_id, branch, fork_from)
            else:
                branch = data.branch or link.default_branch
            await self.github.save_env_branch(access.project_id, environment_id, branch)

        primary_domain = await self.claim_hostname(
            access, mapping.project_name, EnvironmentMode.DEVELOPMENT, environment_id
        )

        job_id = await self.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.ENV_CLONE),
            {
                "source_environment_id": source_environment_id,
                "mode": str(EnvironmentMode.DEVELOPMENT),
                "primary_domain": primary_domain,
                "environment_id": str(environment_id),
                "branch": branch,
                "neutralize": data.neutralize or data.temporary,
                "base_workers": DEVELOPMENT_WORKERS,
                "backup_id": "" if data.temporary else data.backup_id,
                "origin": str(data.origin),
                **await self.reading_for(access, str(environment_id)),
            },
            access.user_id,
            environment_id=str(environment_id),
        )
        await self.snapshots.expect(access.project_id, access.agent_pk, environment_id, EnvironmentMode.DEVELOPMENT)
        return ProvisionedEnvironment(job_id, environment_id)
