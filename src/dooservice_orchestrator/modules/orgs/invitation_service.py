from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

import msgspec
from spica.database.unit_of_work import UnitOfWork
from spica.events.events import Events

from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.identity.ports import AttemptLimits

from .constants import (
    INVITATION_FALLBACK_LANGUAGE,
    INVITATION_LOOKUPS_PER_ADDRESS,
    INVITATION_TTL_SECONDS,
    INVITATION_WINDOW_SECONDS,
    INVITATIONS_PER_INVITER,
    INVITATIONS_PER_ORG,
)
from .domain import Invitation, InvitationStatus, OrgAccess, Organization, OrgMember, OrgRole, ProjectScope
from .errors import (
    InvitationExpiredError,
    InvitationNotFoundError,
    InvitationRevokedError,
    InvitationUsedError,
    InvitationWrongAccountError,
    OrgMemberAlreadyExistsError,
    PersonalOrgError,
)
from .events import MembersChanged
from .invitation_mails import InvitationMails
from .invitation_repository import InvitationRepository, InvitationToken
from .repository import OrganizationRepository, OrgMemberProjectRepository, OrgMemberRepository
from .service import OrgService


class Acceptance(msgspec.Struct):
    """`joined` is false for somebody who was already a member and keeps their role."""

    invitation: Invitation
    organization: Organization
    member: OrgMember
    joined: bool


class InvitationOffer:
    """What an invitation grants, narrowed the way a membership would be: owners and admins
    reach every project, and only a developer may hold the production console."""

    def __init__(
        self, email: str, role: OrgRole, scope: ProjectScope, project_ids: list[uuid.UUID], production_console: bool
    ) -> None:
        reaches_everything = role in (OrgRole.OWNER, OrgRole.ADMIN)
        self.email = email
        self.role = role
        self.scope = ProjectScope.ALL if reaches_everything else scope
        self.project_ids = project_ids if self.scope is ProjectScope.SELECTED else []
        self.production_console = production_console and role is OrgRole.DEVELOPER


class InvitationLimits:
    """Sending is limited per organization and per inviter; looking a token up, per address."""

    def __init__(self, limits: AttemptLimits) -> None:
        self.limits = limits

    async def sending(self, access: OrgAccess) -> None:
        await self.limits.admit(f"invitation:org:{access.org_id}", INVITATIONS_PER_ORG, INVITATION_WINDOW_SECONDS)
        await self.limits.admit(f"invitation:by:{access.user_id}", INVITATIONS_PER_INVITER, INVITATION_WINDOW_SECONDS)

    async def lookup(self, address: str) -> None:
        await self.limits.admit(
            f"invitation:lookup:{address}", INVITATION_LOOKUPS_PER_ADDRESS, INVITATION_WINDOW_SECONDS
        )


class InvitationService:
    """The inviter gets the same answer whether or not the address has an account; only the
    email's language depends on it, and the inviter never sees the email."""

    def __init__(
        self,
        invitations: InvitationRepository,
        organizations: OrganizationRepository,
        members: OrgMemberRepository,
        selections: OrgMemberProjectRepository,
        users: UserRepository,
        mails: InvitationMails,
        limits: InvitationLimits,
        events: Events | None = None,
    ) -> None:
        self.invitations = invitations
        self.organizations = organizations
        self.members = members
        self.selections = selections
        self.users = users
        self.mails = mails
        self.limits = limits
        self.events = events

    async def send(self, access: OrgAccess, offer: InvitationOffer) -> Invitation:
        """A pending invitation to the same address is replaced, so only the newest link works."""
        OrgService.ensure_can_manage(access, offer.role)
        if access.org.personal:
            raise PersonalOrgError(str(access.org_id))
        invitee = await self.users.find_by_email(offer.email)
        if invitee is not None and await self.members.find(access.org_id, invitee.id) is not None:
            raise OrgMemberAlreadyExistsError(offer.email)
        await self.limits.sending(access)
        token, digest = InvitationToken.issue()
        async with UnitOfWork.atomic():
            await self.invitations.revoke_pending_to(access.org_id, offer.email)
            invitation = await self.invitations.create(
                access.org_id,
                offer.email,
                offer.role,
                offer.scope,
                offer.project_ids,
                offer.production_console,
                access.user_id,
                digest,
                self.expiry(),
            )
        await self.deliver(access, invitation, token, invitee.language if invitee else "")
        await self.announce(access)
        return invitation

    async def resend(self, access: OrgAccess, invitation_id: uuid.UUID) -> Invitation:
        """A new link and a new week; the old link stops working."""
        invitation = await self.invitations.get(access.org_id, invitation_id)
        OrgService.ensure_can_manage(access, invitation.role)
        if invitation.status is not InvitationStatus.PENDING:
            raise InvitationNotFoundError()
        await self.limits.sending(access)
        token, digest = InvitationToken.issue()
        invitation = await self.invitations.renew(invitation.id, digest, self.expiry())
        invitee = await self.users.find_by_email(invitation.email)
        await self.deliver(access, invitation, token, invitee.language if invitee else "")
        return invitation

    async def revoke(self, access: OrgAccess, invitation_id: uuid.UUID) -> Invitation:
        invitation = await self.invitations.get(access.org_id, invitation_id)
        OrgService.ensure_can_manage(access, invitation.role)
        if not await self.invitations.finish(invitation.id, InvitationStatus.REVOKED):
            raise InvitationNotFoundError()
        await self.announce(access)
        return invitation

    async def preview(self, token: str, address: str) -> tuple[Invitation, Organization, str]:
        """Only for whoever holds the link: the token is the proof."""
        await self.limits.lookup(address)
        invitation = await self.invitations.find_by_token(token)
        organization = await self.organizations.find(invitation.org_id) if invitation else None
        if invitation is None or organization is None:
            raise InvitationNotFoundError()
        return invitation, organization, await self.inviter_name(invitation)

    async def accept(self, token: str, user_id: uuid.UUID, address: str) -> Acceptance:
        """The session's email must be the invited one. Somebody already a member keeps the
        role they have; the invitation is spent either way."""
        invitation, organization, _ = await self.preview(token, address)
        self.ensure_open(invitation)
        user = await self.users.get(user_id)
        if user.email.strip().lower() != invitation.email.strip().lower():
            raise InvitationWrongAccountError()
        async with UnitOfWork.atomic():
            if not await self.invitations.finish(invitation.id, InvitationStatus.ACCEPTED, user_id):
                raise InvitationUsedError()
            existing = await self.members.find(organization.id, user_id)
            member = existing or await self.join(invitation, user_id)
        if self.events is not None:
            await self.events.publish(MembersChanged(organization.id))
        return Acceptance(invitation, organization, member, joined=existing is None)

    async def join(self, invitation: Invitation, user_id: uuid.UUID) -> OrgMember:
        await self.members.add(invitation.org_id, user_id, invitation.role, invitation.scope)
        await self.selections.set_for_member(invitation.org_id, user_id, invitation.project_ids)
        return await self.members.set_role(
            invitation.org_id, user_id, invitation.role, invitation.scope, invitation.production_console
        )

    @staticmethod
    def ensure_open(invitation: Invitation) -> None:
        match invitation.state(datetime.now(UTC)):
            case InvitationStatus.ACCEPTED:
                raise InvitationUsedError()
            case InvitationStatus.REVOKED:
                raise InvitationRevokedError()
            case InvitationStatus.EXPIRED:
                raise InvitationExpiredError()
            case InvitationStatus.PENDING:
                return

    @staticmethod
    def expiry() -> datetime:
        return datetime.now(UTC) + timedelta(seconds=INVITATION_TTL_SECONDS)

    async def inviter_name(self, invitation: Invitation) -> str:
        if invitation.invited_by is None:
            return ""
        inviters = await self.users.list_by_ids([invitation.invited_by])
        return next((inviter.display_name or inviter.email for inviter in inviters), "")

    async def deliver(self, access: OrgAccess, invitation: Invitation, token: str, invitee_language: str) -> None:
        inviter = await self.users.get(access.user_id)
        language = invitee_language or inviter.language or INVITATION_FALLBACK_LANGUAGE
        await self.mails.send(invitation, token, access.org.name, inviter.display_name or inviter.email, language)

    async def announce(self, access: OrgAccess) -> None:
        if self.events is not None:
            await self.events.publish(MembersChanged(access.org_id))
