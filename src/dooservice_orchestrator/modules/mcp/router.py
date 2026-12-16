"""The panel's side of MCP: the consent page, a person's connections, and an organization's."""

from __future__ import annotations

import uuid

from dooservice_kernel.ports import Ports
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from dooservice_orchestrator.modules.access.api import AccessServiceDep
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrail
from dooservice_orchestrator.modules.identity.api import CurrentUserId, UserRepository
from dooservice_orchestrator.modules.orgs.api import OrgAdminAccess, OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.orgs.errors import OrganizationNotFoundError, OrgPermissionDeniedError
from dooservice_orchestrator.modules.resources.api import UsageRepository

from .consent import Consent
from .domain import Proposal
from .errors import McpGrantNotFoundError, McpOdooAuthorizationNotFoundError
from .odoo_links import OdooAuthorizeLinks
from .proposals import ProposalNames, Proposals
from .repository import GrantRepository, OdooAuthorizations, OrgPolicyRepository
from .schemas import (
    ConsentAnswer,
    ConsentApproval,
    ConsentRequestResponse,
    GrantResponse,
    OdooAuthorizationResponse,
    OrgMcpResponse,
    OrgMcpUpdate,
    ProposalResponse,
)


class McpController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["mcp"])
        add = self.router.add_api_route
        add("/mcp/requests/{request_id}", self.describe, methods=["GET"], response_model=ConsentRequestResponse)
        add("/mcp/requests/{request_id}/approve", self.approve, methods=["POST"], response_model=ConsentAnswer)
        add("/mcp/requests/{request_id}/deny", self.deny, methods=["POST"], response_model=ConsentAnswer)
        add("/mcp/grants", self.mine, methods=["GET"], response_model=list[GrantResponse])
        add("/mcp/grants/{grant_id}", self.revoke, methods=["DELETE"], status_code=204)
        add(
            "/mcp/odoo-authorizations",
            self.odoo_authorizations,
            methods=["GET"],
            response_model=list[OdooAuthorizationResponse],
        )
        add("/mcp/odoo-authorizations/{authorization_id}", self.unauthorize, methods=["DELETE"], status_code=204)
        add("/mcp/odoo-authorize/{request_id}", self.to_odoo, methods=["GET"], include_in_schema=False)
        add("/orgs/{org_id}/mcp", self.of_org, methods=["GET"], response_model=OrgMcpResponse)
        add("/orgs/{org_id}/mcp", self.set_org, methods=["PUT"], response_model=OrgMcpResponse)
        add("/mcp/proposals", self.waiting, methods=["GET"], response_model=list[ProposalResponse])
        add("/mcp/proposals/{proposal_id}", self.proposal, methods=["GET"], response_model=ProposalResponse)
        add(
            "/mcp/proposals/{proposal_id}/approve",
            self.approve_proposal,
            methods=["POST"],
            response_model=ProposalResponse,
        )
        add(
            "/mcp/proposals/{proposal_id}/reject",
            self.reject_proposal,
            methods=["POST"],
            response_model=ProposalResponse,
        )

    @staticmethod
    def consent(request: Request, access: AccessServiceDep, orgs: OrgServiceDep) -> Consent:
        return Consent(access, orgs, Ports.of(request.app).get(AuditTrail))

    async def describe(
        self, request_id: str, request: Request, user_id: CurrentUserId, access: AccessServiceDep, orgs: OrgServiceDep
    ) -> ConsentRequestResponse:
        return await self.consent(request, access, orgs).describe(request_id, user_id)

    async def approve(
        self,
        request_id: str,
        body: ConsentApproval,
        request: Request,
        user_id: CurrentUserId,
        access: AccessServiceDep,
        orgs: OrgServiceDep,
    ) -> ConsentAnswer:
        """The answer is where the panel sends the browser: back to the agent, with its code."""
        await orgs.resolve(body.org_id, user_id, OrgRole.VIEWER)
        url = await self.consent(request, access, orgs).approve(request_id, user_id, body)
        return ConsentAnswer(redirect_url=url)

    async def deny(
        self, request_id: str, request: Request, user_id: CurrentUserId, access: AccessServiceDep, orgs: OrgServiceDep
    ) -> ConsentAnswer:
        return ConsentAnswer(redirect_url=await self.consent(request, access, orgs).deny(request_id))

    async def mine(self, user_id: CurrentUserId) -> list[GrantResponse]:
        return [GrantResponse.of(grant) for grant in await GrantRepository().of_user(user_id)]

    async def revoke(
        self, grant_id: uuid.UUID, request: Request, user_id: CurrentUserId, orgs: OrgServiceDep
    ) -> Response:
        """The person who connected an agent disconnects it, and so does an admin of its organization."""
        grants = GrantRepository()
        grant = await grants.get(grant_id)
        if grant is None or not grant.live:
            raise McpGrantNotFoundError()
        if grant.user_id != user_id:
            try:
                await orgs.resolve(grant.org_id, user_id, OrgRole.ADMIN)
            except (OrganizationNotFoundError, OrgPermissionDeniedError) as outsider:
                raise McpGrantNotFoundError() from outsider
        await grants.revoke(grant_id)
        await (
            Ports.of(request.app)
            .get(AuditTrail)
            .record(
                Actor.user(user_id),
                AuditAction.MCP_DISCONNECTED,
                Subject(SubjectKind.AI_CONNECTION, str(grant_id)),
                AuditScope(grant.org_id),
                {"client": grant.client_name},
            )
        )
        return Response(status_code=204)

    async def odoo_authorizations(self, user_id: CurrentUserId) -> list[OdooAuthorizationResponse]:
        usage = UsageRepository()
        return [
            OdooAuthorizationResponse(
                id=row.id,
                project_id=row.project_id,
                environment_id=row.environment_id,
                environment_name=await usage.environment_name(row.environment_id),
                odoo_name=row.odoo_name,
                odoo_login=row.odoo_login,
                expires_at=row.expires_at,
            )
            for row in await OdooAuthorizations().of_user(user_id)
        ]

    async def to_odoo(self, request_id: str, request: Request) -> RedirectResponse:
        """The short link from the AI: on to the environment's Odoo, signed now, while it waits."""
        row = await OdooAuthorizations().waiting(request_id)
        if row is None:
            raise McpOdooAuthorizationNotFoundError()
        return RedirectResponse(await OdooAuthorizeLinks(Ports.of(request.app)).signed(row), status_code=303)

    async def unauthorize(self, authorization_id: uuid.UUID, user_id: CurrentUserId) -> Response:
        """Only the person who authorized their Odoo user takes it back."""
        if not await OdooAuthorizations().remove(user_id, authorization_id):
            raise McpOdooAuthorizationNotFoundError()
        return Response(status_code=204)

    async def of_org(self, access: OrgAdminAccess) -> OrgMcpResponse:
        return await self.org_answer(access.org_id)

    async def set_org(self, body: OrgMcpUpdate, request: Request, access: OrgAdminAccess) -> OrgMcpResponse:
        """Turning agents off stops every connection at its next call; turning them on again
        lets the same connections back in."""
        await OrgPolicyRepository().set(access.org_id, body.enabled)
        await (
            Ports.of(request.app)
            .get(AuditTrail)
            .record(
                Actor.user(access.user_id),
                AuditAction.MCP_POLICY_CHANGED,
                Subject(SubjectKind.ORG, str(access.org_id)),
                AuditScope(access.org_id),
                {"enabled": body.enabled},
            )
        )
        return await self.org_answer(access.org_id)

    @staticmethod
    async def org_answer(org_id: uuid.UUID) -> OrgMcpResponse:
        return OrgMcpResponse(
            enabled=await OrgPolicyRepository().enabled(org_id),
            grants=[GrantResponse.of(grant) for grant in await GrantRepository().of_org(org_id)],
        )

    async def waiting(self, request: Request, user_id: CurrentUserId) -> list[ProposalResponse]:
        """The proposals waiting for this person: those of projects they administer."""
        proposals = Proposals(request.app)
        return [await self.described(proposal, True) for proposal in await proposals.waiting(user_id)]

    async def proposal(self, proposal_id: uuid.UUID, request: Request, user_id: CurrentUserId) -> ProposalResponse:
        proposals = Proposals(request.app)
        found = await proposals.readable(proposal_id, user_id)
        return await self.described(found, found.project_id in await proposals.decidable(user_id))

    async def approve_proposal(
        self, proposal_id: uuid.UUID, request: Request, user_id: CurrentUserId
    ) -> ProposalResponse:
        return await self.described(await Proposals(request.app).approve(proposal_id, user_id), False)

    async def reject_proposal(
        self, proposal_id: uuid.UUID, request: Request, user_id: CurrentUserId
    ) -> ProposalResponse:
        return await self.described(await Proposals(request.app).reject(proposal_id, user_id), False)

    @staticmethod
    async def described(proposal: Proposal, can_decide: bool) -> ProposalResponse:
        project, environment = await ProposalNames.of(proposal)
        asker = await UserRepository().get(proposal.requested_by)
        return ProposalResponse.of(proposal, asker.display_name or asker.email, project, environment, can_decide)
