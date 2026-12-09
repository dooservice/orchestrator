from __future__ import annotations

from typing import Annotated

from dooservice_kernel.dependencies import AppConfig
from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.identity.api import UserRepositoryDep
from dooservice_orchestrator.modules.identity.ports import AttemptLimits
from dooservice_orchestrator.modules.notifications.api import BrandConfig, EmailTemplates, Mailer

from .invitation_mails import InvitationMails
from .invitation_repository import InvitationRepository
from .invitation_service import InvitationLimits, InvitationService
from .ports import OrgClosingPort, OrgResourcesPort
from .repository import OrganizationRepository, OrgMemberProjectRepository, OrgMemberRepository
from .service import OrgService


class OrgsDependencies:
    @staticmethod
    def provide_organization_repository() -> OrganizationRepository:
        return OrganizationRepository()

    @staticmethod
    def provide_org_member_repository() -> OrgMemberRepository:
        return OrgMemberRepository()

    @staticmethod
    def provide_org_member_project_repository() -> OrgMemberProjectRepository:
        return OrgMemberProjectRepository()

    @staticmethod
    def provide_org_resources_port(request: Request) -> OrgResourcesPort:
        return Ports.of(request.app).get(OrgResourcesPort)

    @staticmethod
    def provide_org_closing_port(request: Request) -> OrgClosingPort:
        return Ports.of(request.app).get(OrgClosingPort)

    @staticmethod
    def provide_org_service(
        organizations: OrganizationRepositoryDep,
        members: OrgMemberRepositoryDep,
        member_projects: OrgMemberProjectRepositoryDep,
        users: UserRepositoryDep,
        resources: OrgResourcesPortDep,
        closing: OrgClosingPortDep,
        request: Request,
    ) -> OrgService:
        return OrgService(
            organizations, members, member_projects, users, resources, closing, Ports.of(request.app).get(Events)
        )

    @staticmethod
    def provide_invitation_service(
        organizations: OrganizationRepositoryDep,
        members: OrgMemberRepositoryDep,
        member_projects: OrgMemberProjectRepositoryDep,
        users: UserRepositoryDep,
        config: AppConfig,
        request: Request,
    ) -> InvitationService:
        ports = Ports.of(request.app)
        mails = InvitationMails(
            ports.get(Mailer),
            ports.get(EmailTemplates),
            config.server.frontend_url,
            config.section(BrandConfig).product_name,
        )
        return InvitationService(
            InvitationRepository(),
            organizations,
            members,
            member_projects,
            users,
            mails,
            InvitationLimits(ports.get(AttemptLimits)),
            ports.get(Events),
        )


OrganizationRepositoryDep = Annotated[OrganizationRepository, Depends(OrgsDependencies.provide_organization_repository)]
OrgMemberRepositoryDep = Annotated[OrgMemberRepository, Depends(OrgsDependencies.provide_org_member_repository)]


OrgMemberProjectRepositoryDep = Annotated[
    OrgMemberProjectRepository, Depends(OrgsDependencies.provide_org_member_project_repository)
]


OrgResourcesPortDep = Annotated[OrgResourcesPort, Depends(OrgsDependencies.provide_org_resources_port)]


OrgClosingPortDep = Annotated[OrgClosingPort, Depends(OrgsDependencies.provide_org_closing_port)]


OrgServiceDep = Annotated[OrgService, Depends(OrgsDependencies.provide_org_service)]


InvitationServiceDep = Annotated[InvitationService, Depends(OrgsDependencies.provide_invitation_service)]
