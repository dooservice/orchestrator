"""What a person does to an environment, the same from the panel and from an agent through MCP.

Callers have already checked that the environment is the project's; what is decided here is
what the action itself requires, such as an admin for production.
"""

from __future__ import annotations

import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.errors import ImageRenewalUnavailableError
from dooservice_orchestrator.modules.audit.api import ProjectActions
from dooservice_orchestrator.modules.audit.domain import AuditAction
from dooservice_orchestrator.modules.audit.ports import AuditTrail
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import AgentCapability, BackupOrigin, BackupType
from dooservice_protocol.jobs import JobKind

from .clone_source import CloneFromBackup
from .errors import EnvironmentWithoutRepositoryError, ImageRenewalBusyError, RestartUnsupportedError
from .ownership import EnvironmentOwnership
from .schemas import CloneEnvironmentRequest
from .service import EnvironmentService, ProvisionedEnvironment
from .snapshots import EnvironmentSnapshots


class EnvironmentActions:
    def __init__(self, service: EnvironmentService, transport: JobTransport, audit: ProjectActions) -> None:
        self.service = service
        self.transport = transport
        self.audit = audit

    @classmethod
    def of(cls, app: FastAPI) -> EnvironmentActions:
        ports = Ports.of(app)
        return cls(
            EnvironmentService.of(app),
            ports.get(JobTransport),
            ProjectActions(ports.get(AuditTrail)),
        )

    async def clone(
        self, access: ProjectAccess, source_environment_id: str, data: CloneEnvironmentRequest
    ) -> ProvisionedEnvironment:
        if data.backup_id and not data.temporary:
            CloneFromBackup.ensure_possible(access.agent)
        cloned = await self.service.clone(access, source_environment_id, data)
        await self.audit.on_environment(
            access,
            AuditAction.ENVIRONMENT_CLONED,
            str(cloned.environment_id),
            {"source": source_environment_id, "backup_id": data.backup_id or None, "temporary": data.temporary},
        )
        return cloned

    async def rebuild(self, access: ProjectAccess, environment_id: str) -> uuid.UUID:
        await EnvironmentOwnership.ensure_admin_for_production(access, environment_id, self.transport)
        return await self.send(
            access,
            JobKind.ENV_REBUILD,
            environment_id,
            {"environment_id": environment_id, **await self.service.reading_for(access, environment_id)},
        )

    async def renew_image(self, access: ProjectAccess, environment_id: str) -> uuid.UUID:
        """The agent backs up first and goes back to the old image if the new one does not come up."""
        agent = access.agent
        if not agent.can(AgentCapability.PLATFORM):
            raise ImageRenewalUnavailableError(agent.agent_id)
        await EnvironmentOwnership.ensure_admin_for_production(access, environment_id, self.transport)
        if await JobRepository().busy_on(environment_id, [str(JobKind.ENV_RENEW_IMAGE)]):
            raise ImageRenewalBusyError()
        return await self.send(access, JobKind.ENV_RENEW_IMAGE, environment_id, {"environment_id": environment_id})

    async def start(self, access: ProjectAccess, environment_id: str) -> uuid.UUID:
        """A stopped environment holds no memory, so starting one must fit like creating it."""
        kept = await EnvironmentSnapshots().get(uuid.UUID(environment_id))
        config = (kept.listing.get("config") or {}) if kept is not None else {}
        workers = int(config.get("base_workers") or 0) + int(config.get("extra_workers") or 0)
        (await self.service.capacity.of(access.agent_pk)).check(workers)
        return await self.operate(JobKind.ENV_START, access, environment_id)

    async def stop(self, access: ProjectAccess, environment_id: str) -> uuid.UUID:
        return await self.operate(JobKind.ENV_STOP, access, environment_id)

    async def restart(self, access: ProjectAccess, environment_id: str) -> uuid.UUID:
        if not access.agent.can(AgentCapability.ENV_RESTART):
            raise RestartUnsupportedError(access.agent.agent_id)
        return await self.operate(JobKind.ENV_RESTART, access, environment_id)

    async def delete(self, access: ProjectAccess, environment_id: str) -> uuid.UUID:
        """Recorded when asked; what pointed at the environment goes when the server reports it deleted."""
        await EnvironmentOwnership.ensure_admin_for_production(access, environment_id, self.transport)
        name = await UsageRepository().environment_name(environment_id)
        job_id = await self.operate(JobKind.ENV_DELETE, access, environment_id, {"expired": False})
        await self.audit.on_environment(
            access, AuditAction.ENVIRONMENT_DELETED, environment_id, {"environment_name": name or None}
        )
        return job_id

    async def deploy_branch(self, access: ProjectAccess, environment_id: str, branch: str) -> uuid.UUID:
        """The environment follows the branch from now on: its pushes deploy there, as its own did."""
        if not access.mapping.has_repository:
            raise EnvironmentWithoutRepositoryError()
        await self.service.github.save_env_branch(access.project_id, uuid.UUID(environment_id), branch)
        return await self.send(
            access,
            JobKind.GIT_PULL,
            environment_id,
            {
                "environment_id": environment_id,
                "branch": branch,
                **await self.service.code_reading.for_branch(access, branch),
            },
        )

    async def restore(
        self, access: ProjectAccess, environment_id: str, backup_id: str, origin: BackupOrigin = BackupOrigin.ANY
    ) -> uuid.UUID:
        """The agent backs the environment up as it is before it restores."""
        job_id = await self.service.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.BACKUP_RESTORE),
            {"environment_id": environment_id, "backup_id": backup_id, "origin": str(origin)},
            access.user_id,
        )
        await self.audit.on_environment(
            access, AuditAction.ENVIRONMENT_RESTORED, environment_id, {"backup_id": backup_id}
        )
        return job_id

    async def rollback(self, access: ProjectAccess, environment_id: str, revision: int) -> uuid.UUID:
        job_id = await self.service.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.ENV_ROLLBACK),
            {
                "environment_id": environment_id,
                "revision": revision,
                **await self.service.reading_for(access, environment_id),
            },
            access.user_id,
            environment_id=environment_id,
        )
        await self.audit.on_environment(
            access, AuditAction.DEPLOYMENT_ROLLED_BACK, environment_id, {"revision": revision}
        )
        return job_id

    async def create_backup(
        self, access: ProjectAccess, environment_id: str, backup_type: BackupType, description: str
    ) -> uuid.UUID:
        return await self.service.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.BACKUP_CREATE),
            {"environment_id": environment_id, "backup_type": backup_type, "description": description},
            access.user_id,
        )

    async def operate(
        self, kind: JobKind, access: ProjectAccess, environment_id: str, args: dict | None = None
    ) -> uuid.UUID:
        return await self.send(
            access,
            kind,
            environment_id,
            {"project_id": str(access.project_id), "environment_id": environment_id, **(args or {})},
        )

    async def send(self, access: ProjectAccess, kind: JobKind, environment_id: str, args: dict) -> uuid.UUID:
        """A job followed from where it was asked, never a call held open while the server works."""
        return await self.service.dispatcher.dispatch(
            access.agent_pk, access.agent_id, str(kind), args, access.user_id, environment_id=environment_id
        )
