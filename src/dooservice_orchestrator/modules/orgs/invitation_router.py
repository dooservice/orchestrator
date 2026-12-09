from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_kernel.network import ClientAddress
from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrailDep
from dooservice_orchestrator.modules.identity.api import CurrentUserId, UserRepositoryDep

from .dependencies import InvitationServiceDep
from .guards import OrgAdminAccess
from .invitation_schemas import (
    InvitationPreviewResponse,
    InvitationResponse,
    InvitationTokenRequest,
    SendInvitationRequest,
)
from .invitation_service import InvitationOffer
from .schemas import OrgResponse, StatusReply


class OrgInvitationsController:
    """Inviting is how anybody joins an organization; there is no adding an account directly."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/invitations", tags=["orgs"])
        self.router.add_api_route("", self.list_invitations, methods=["GET"], response_model=list[InvitationResponse])
        self.router.add_api_route("", self.send, methods=["POST"], status_code=201, response_model=InvitationResponse)
        self.router.add_api_route(
            "/{invitation_id}/resend", self.resend, methods=["POST"], response_model=InvitationResponse
        )
        self.router.add_api_route("/{invitation_id}", self.revoke, methods=["DELETE"], response_model=StatusReply)

    async def list_invitations(
        self, access: OrgAdminAccess, invitations: InvitationServiceDep, users: UserRepositoryDep
    ) -> list[InvitationResponse]:
        pending = await invitations.invitations.list_pending(access.org_id)
        inviters = {invitation.invited_by for invitation in pending if invitation.invited_by}
        names = {user.id: user.display_name or user.email for user in await users.list_by_ids(list(inviters))}
        return [
            InvitationResponse.of(invitation, names.get(invitation.invited_by, "") if invitation.invited_by else "")
            for invitation in pending
        ]

    async def send(
        self,
        data: SendInvitationRequest,
        access: OrgAdminAccess,
        invitations: InvitationServiceDep,
        audit: AuditTrailDep,
    ) -> InvitationResponse:
        offer = InvitationOffer(data.email, data.role, data.scope, data.project_ids, data.production_console)
        invitation = await invitations.send(access, offer)
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.INVITATION_SENT,
            Subject(SubjectKind.INVITATION, str(invitation.id)),
            AuditScope(access.org_id),
            {"role": str(invitation.role), "scope": str(invitation.scope), "resent": False},
        )
        return InvitationResponse.of(invitation)

    async def resend(
        self,
        invitation_id: uuid.UUID,
        access: OrgAdminAccess,
        invitations: InvitationServiceDep,
        audit: AuditTrailDep,
    ) -> InvitationResponse:
        invitation = await invitations.resend(access, invitation_id)
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.INVITATION_SENT,
            Subject(SubjectKind.INVITATION, str(invitation.id)),
            AuditScope(access.org_id),
            {"role": str(invitation.role), "scope": str(invitation.scope), "resent": True},
        )
        return InvitationResponse.of(invitation)

    async def revoke(
        self, invitation_id: uuid.UUID, access: OrgAdminAccess, invitations: InvitationServiceDep, audit: AuditTrailDep
    ) -> StatusReply:
        invitation = await invitations.revoke(access, invitation_id)
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.INVITATION_REVOKED,
            Subject(SubjectKind.INVITATION, str(invitation.id)),
            AuditScope(access.org_id),
            {"role": str(invitation.role)},
        )
        return StatusReply()


class InvitationLinksController:
    """What the email's link opens: a look without a session, and acceptance with one."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/invitations", tags=["orgs"])
        self.router.add_api_route("/preview", self.preview, methods=["POST"], response_model=InvitationPreviewResponse)
        self.router.add_api_route("/accept", self.accept, methods=["POST"], response_model=OrgResponse)

    async def preview(
        self, data: InvitationTokenRequest, request: Request, invitations: InvitationServiceDep
    ) -> InvitationPreviewResponse:
        """Taken in the body, never the address, so the token stays out of access logs."""
        invitation, organization, inviter = await invitations.preview(data.token, ClientAddress.of(request))
        return InvitationPreviewResponse(
            org_name=organization.name,
            inviter_name=inviter,
            email=invitation.email,
            role=invitation.role,
            status=invitation.state(datetime.now(UTC)),
            expires_at=invitation.expires_at,
        )

    async def accept(
        self,
        data: InvitationTokenRequest,
        request: Request,
        user_id: CurrentUserId,
        invitations: InvitationServiceDep,
        audit: AuditTrailDep,
    ) -> OrgResponse:
        accepted = await invitations.accept(data.token, user_id, ClientAddress.of(request))
        scope = AuditScope(accepted.organization.id)
        role = str(accepted.member.role)
        await audit.record(
            Actor.user(user_id),
            AuditAction.INVITATION_ACCEPTED,
            Subject(SubjectKind.INVITATION, str(accepted.invitation.id)),
            scope,
            {"role": role},
        )
        if accepted.joined:
            await audit.record(
                Actor.user(user_id),
                AuditAction.MEMBER_ADDED,
                Subject(SubjectKind.MEMBER, str(user_id)),
                scope,
                {"role": role},
            )
        return OrgResponse.from_org(accepted.organization, accepted.member.role)
