"""The panel's consent page: what an agent asks for, and the person's answer to it."""

from __future__ import annotations

from urllib.parse import urlparse
import uuid

from mcp.server.auth.provider import construct_redirect_uri

from dooservice_orchestrator.modules.access.api import AccessService
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrail
from dooservice_orchestrator.modules.orgs.api import OrgService
from dooservice_orchestrator.modules.projects.api import ProjectRepository

from .constants import CODE_SECONDS
from .domain import GrantLevel
from .errors import (
    McpOrgClosedError,
    McpProjectsRequiredError,
    McpProposeNotAllowedError,
    McpRequestNotFoundError,
    McpWorkNotAllowedError,
)
from .models import McpRequestModel
from .repository import ClientRepository, GrantRepository, OrgPolicyRepository, RequestRepository, SecretRepository
from .schemas import ConsentApproval, ConsentOrg, ConsentProject, ConsentRequestResponse
from .secrets import SecretKind

#: What a client is told when the person says no (RFC 6749 §4.1.2.1).
ACCESS_DENIED = "access_denied"


class Consent:
    """An agent sees only the projects the person picks, of one organization, and only those
    the person may read themselves; a grant never reaches further than its person does."""

    def __init__(self, access: AccessService, orgs: OrgService, trail: AuditTrail) -> None:
        self.access = access
        self.orgs = orgs
        self.trail = trail
        self.requests = RequestRepository()
        self.clients = ClientRepository()
        self.grants = GrantRepository()
        self.secrets = SecretRepository()
        self.policies = OrgPolicyRepository()
        self.projects = ProjectRepository()

    async def describe(self, request_id: str, user_id: uuid.UUID) -> ConsentRequestResponse:
        request = await self.pending(request_id)
        readable = await self.access.list_permitted_project_ids(user_id, Permission.PROJECT_READ)
        workable = set(await self.access.list_permitted_project_ids(user_id, Permission.ENVIRONMENT_OPERATE))
        administered = set(await self.access.list_permitted_project_ids(user_id, Permission.BACKUP_RESTORE))
        mappings = await self.projects.list_for_projects(readable)
        orgs = []
        for organization, _role in await self.orgs.list_for_user(user_id):
            projects = [
                ConsentProject(
                    id=mapping.project_id,
                    name=mapping.project_name,
                    odoo_version=mapping.odoo_version,
                    can_work=mapping.project_id in workable,
                    can_propose=mapping.project_id in administered,
                )
                for mapping in sorted(mappings, key=lambda mapping: mapping.project_name)
                if mapping.org_id == organization.id
            ]
            orgs.append(
                ConsentOrg(
                    id=organization.id,
                    name=organization.name,
                    enabled=await self.policies.enabled(organization.id),
                    projects=projects,
                )
            )
        return ConsentRequestResponse(
            client_name=await self.clients.name_of(request.client_id),
            redirect_host=urlparse(request.parameters["redirect_uri"]).netloc,
            scopes=request.parameters.get("scopes") or [str(GrantLevel.READ)],
            orgs=orgs,
        )

    async def approve(self, request_id: str, user_id: uuid.UUID, approval: ConsentApproval) -> str:
        request = await self.pending(request_id)
        if not await self.policies.enabled(approval.org_id):
            raise McpOrgClosedError()
        chosen = await self.chosen(user_id, approval)
        await self.ensure_level(user_id, approval.level, chosen)
        grant_id = await self.grants.create(request.client_id, user_id, approval.org_id, chosen, approval.level)
        client_name = await self.clients.name_of(request.client_id)
        parameters = request.parameters
        code, _ = await self.secrets.issue(
            SecretKind.CODE,
            grant_id,
            CODE_SECONDS,
            details={
                "client_id": request.client_id,
                "scopes": parameters.get("scopes") or [str(GrantLevel.READ)],
                "code_challenge": parameters["code_challenge"],
                "redirect_uri": parameters["redirect_uri"],
                "redirect_uri_provided_explicitly": parameters["redirect_uri_provided_explicitly"],
                "resource": parameters.get("resource"),
            },
        )
        await self.requests.close(request_id)
        await self.trail.record(
            Actor.user(user_id),
            AuditAction.MCP_CONNECTED,
            Subject(SubjectKind.AI_CONNECTION, str(grant_id)),
            AuditScope(approval.org_id),
            {"client": client_name, "projects": len(chosen), "level": str(approval.level)},
        )
        return construct_redirect_uri(parameters["redirect_uri"], code=code, state=parameters.get("state"))

    async def ensure_level(self, user_id: uuid.UUID, level: GrantLevel, chosen: list[uuid.UUID]) -> None:
        """Working needs a chosen project the person may change; proposing, one they administer."""
        if level is GrantLevel.READ:
            return
        needed = Permission.BACKUP_RESTORE if level is GrantLevel.PROPOSE else Permission.ENVIRONMENT_OPERATE
        if not set(chosen) & set(await self.access.list_permitted_project_ids(user_id, needed)):
            raise McpProposeNotAllowedError() if level is GrantLevel.PROPOSE else McpWorkNotAllowedError()

    async def deny(self, request_id: str) -> str:
        request = await self.pending(request_id)
        await self.requests.close(request_id)
        parameters = request.parameters
        return construct_redirect_uri(parameters["redirect_uri"], error=ACCESS_DENIED, state=parameters.get("state"))

    async def pending(self, request_id: str) -> McpRequestModel:
        request = await self.requests.find(request_id)
        if request is None:
            raise McpRequestNotFoundError()
        return request

    async def chosen(self, user_id: uuid.UUID, approval: ConsentApproval) -> list[uuid.UUID]:
        """The projects asked for that the person reads and that belong to the organization."""
        readable = set(await self.access.list_permitted_project_ids(user_id, Permission.PROJECT_READ))
        asked = [project_id for project_id in dict.fromkeys(approval.project_ids) if project_id in readable]
        mappings = await self.projects.list_for_projects(asked)
        chosen = [mapping.project_id for mapping in mappings if mapping.org_id == approval.org_id]
        if not chosen:
            raise McpProjectsRequiredError()
        return chosen
