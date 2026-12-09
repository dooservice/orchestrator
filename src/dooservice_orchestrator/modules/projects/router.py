from __future__ import annotations

from typing import Annotated
import uuid

from dooservice_kernel.ports import Ports
from fastapi import APIRouter, Depends, Request

from dooservice_orchestrator.modules.access.api import AccessServiceDep
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentReleasesDep
from dooservice_orchestrator.modules.audit.api import ProjectActionsDep
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrailDep
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.domains.api import PlatformDomainsDep
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.nats_identity.api import CredentialServiceDep
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.projects.names import ProjectNames

from .dependencies import ProjectRepositoryDep, ProjectServiceDep
from .domain import ProjectAccess
from .guards import ProjectGuard
from .ports import ProjectHoldPort
from .schemas import (
    CreateProjectRequest,
    CreateProjectResponse,
    LockResponse,
    NameAvailabilityResponse,
    ProjectResponse,
    StatusReply,
)

ProjectUpdateAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.PROJECT_UPDATE))]
ProjectDeleteAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.PROJECT_DELETE))]


class ProjectsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects", tags=["projects"])
        self.router.add_api_route(
            "/name-availability", self.name_availability, methods=["GET"], response_model=NameAvailabilityResponse
        )
        self.router.add_api_route("", self.list_projects, methods=["GET"], response_model=list[ProjectResponse])
        self.router.add_api_route(
            "", self.create_project, methods=["POST"], status_code=201, response_model=CreateProjectResponse
        )
        self.router.add_api_route("/{project_id}/lock", self.lock, methods=["PUT"], response_model=LockResponse)
        self.router.add_api_route("/{project_id}/lock", self.unlock, methods=["DELETE"], response_model=LockResponse)
        self.router.add_api_route("/{project_id}", self.delete_project, methods=["DELETE"], response_model=StatusReply)

    async def name_availability(
        self,
        name: str,
        user_id: CurrentUserId,
        projects: ProjectRepositoryDep,
        orgs: OrgServiceDep,
        org_id: uuid.UUID,
        domains: PlatformDomainsDep,
        agent_pk: uuid.UUID | None = None,
    ) -> NameAvailabilityResponse:
        """Platform-wide, so `agent_pk` is ignored; it is accepted only for existing callers."""
        await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        if not ProjectNames.usable(name):
            return NameAvailabilityResponse(available=False)
        taken = await projects.name_exists(name) or await domains.is_taken(name)
        return NameAvailabilityResponse(available=not taken)

    async def list_projects(
        self,
        request: Request,
        user_id: CurrentUserId,
        projects: ProjectRepositoryDep,
        access_service: AccessServiceDep,
        org_id: uuid.UUID,
    ) -> list[ProjectResponse]:
        """Projects reached by being named on them or by running their organization.

        `org_id` is required: there is no list spanning organizations.
        """
        standings = await access_service.standings(user_id)
        mappings = [
            mapping for mapping in await projects.list_for_projects(list(standings)) if mapping.org_id == org_id
        ]
        holds: ProjectHoldPort = Ports.of(request.app).get(ProjectHoldPort)
        stages = await holds.stages_of(org_id, [mapping.project_id for mapping in mappings])
        return [
            ProjectResponse.from_mapping(
                mapping,
                standings[mapping.project_id].role,
                standings[mapping.project_id].permissions,
                stages.get(mapping.project_id),
            )
            for mapping in mappings
        ]

    async def create_project(
        self,
        data: CreateProjectRequest,
        user_id: CurrentUserId,
        service: ProjectServiceDep,
        transport: AppTransport,
        credentials: CredentialServiceDep,
        releases: AgentReleasesDep,
        projects: ProjectRepositoryDep,
        audit: AuditTrailDep,
    ) -> CreateProjectResponse:
        releases.ensure_odoo(data.odoo_version)
        created = await service.create(
            user_id=user_id,
            org_id=data.org_id,
            agent_pk=data.agent_pk,
            name=data.name,
            odoo_version=data.odoo_version,
            timezone=data.timezone,
            language=data.language,
            admin_email=data.admin_email,
            admin_password=data.admin_password,
            has_repository=data.has_repository,
            repo_full_name=data.repo_full_name,
            repo_id=data.repo_id,
            default_branch=data.default_branch,
            production_workers=data.production_workers,
        )
        scope = AuditScope((await projects.get(created.project_id)).org_id, created.project_id)
        await audit.record(
            Actor.user(user_id),
            AuditAction.PROJECT_CREATED,
            Subject(SubjectKind.PROJECT, str(created.project_id)),
            scope,
            {"project_name": data.name},
        )
        if data.has_repository and data.repo_full_name:
            await audit.record(
                Actor.user(user_id),
                AuditAction.GITHUB_REPOSITORY_LINKED,
                Subject(SubjectKind.REPOSITORY, data.repo_full_name),
                scope,
                {"project_name": data.name},
            )
        return CreateProjectResponse(
            project_id=created.project_id,
            environment_id=created.environment_id,
            env_job_id=created.env_job_id,
            agent_pk=created.agent.id,
            agent_ownership=str(created.agent.ownership),
            nats_ws_url=transport.websocket_url(),
            nats_creds=credentials.for_browser(str(created.env_job_id)),
            public_key=created.agent_reply.get("public_key"),
        )

    async def lock(
        self, access: ProjectUpdateAccess, projects: ProjectRepositoryDep, audit: ProjectActionsDep
    ) -> LockResponse:
        await projects.set_lock(access.project_id, locked=True)
        await audit.record(access, AuditAction.PROJECT_LOCKED)
        return LockResponse(locked=True)

    async def unlock(
        self, access: ProjectUpdateAccess, projects: ProjectRepositoryDep, audit: ProjectActionsDep
    ) -> LockResponse:
        await projects.set_lock(access.project_id, locked=False)
        await audit.record(access, AuditAction.PROJECT_UNLOCKED)
        return LockResponse(locked=False)

    async def delete_project(
        self, access: ProjectDeleteAccess, service: ProjectServiceDep, audit: ProjectActionsDep
    ) -> StatusReply:
        await service.delete(access)
        await audit.record(access, AuditAction.PROJECT_DELETED)
        return StatusReply()
