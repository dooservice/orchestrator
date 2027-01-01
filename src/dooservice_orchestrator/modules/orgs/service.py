from __future__ import annotations

import uuid

from spica.database.unit_of_work import UnitOfWork
from spica.events.events import Events

from dooservice_orchestrator.modules.identity.api import UserRepository

from .constants import SLUG_CHARACTERS, SLUG_MAX_LENGTH
from .domain import OrgAccess, Organization, OrgId, OrgMember, OrgRole, ProjectScope
from .errors import (
    LastOrgOwnerError,
    OrganizationNotFoundError,
    OrgHasResourcesError,
    OrgPermissionDeniedError,
    OwnRoleError,
    PersonalOrgError,
    RoleReachesEverythingError,
)
from .events import OrgDeleted
from .ports import OrgClosingPort, OrgResourcesPort
from .repository import OrganizationRepository, OrgMemberProjectRepository, OrgMemberRepository


class OrgService:
    def __init__(
        self,
        organizations: OrganizationRepository,
        members: OrgMemberRepository,
        member_projects: OrgMemberProjectRepository,
        users: UserRepository,
        resources: OrgResourcesPort,
        closing: OrgClosingPort,
        events: Events | None = None,
    ) -> None:
        self.organizations = organizations
        self.members = members
        self.member_projects = member_projects
        self.users = users
        self.resources = resources
        self.closing = closing
        self.events = events

    def slugify(self, value: str) -> str:
        words = "".join(c if c in SLUG_CHARACTERS else " " for c in value.lower()).split()
        slug = "-".join(words)[:SLUG_MAX_LENGTH].strip("-")
        return slug or "org"

    async def unique_slug(self, value: str) -> str:
        base = self.slugify(value)
        slug = base
        while await self.organizations.slug_exists(slug):
            slug = f"{base}-{uuid.uuid4().hex[:6]}"
        return slug

    async def create(
        self,
        user_id: uuid.UUID,
        name: str,
        personal: bool = False,
    ) -> Organization:
        slug = await self.unique_slug(name)
        async with UnitOfWork.atomic():
            organization = await self.organizations.create(name=name, slug=slug, personal=personal)
            await self.members.add(organization.id, user_id, OrgRole.OWNER)
        return organization

    async def list_for_user(self, user_id: uuid.UUID) -> list[tuple[Organization, OrgRole]]:
        """Creates the personal organization on first call, so a fresh account always has one."""
        memberships = await self.members.list_for_user(user_id)
        organizations = await self.organizations.list_by_ids([member.org_id for member in memberships])
        if not any(organization.personal for organization in organizations):
            personal = await self.ensure_personal(user_id)
            organizations = [personal, *organizations]
            memberships = await self.members.list_for_user(user_id)
        roles = {member.org_id: member.role for member in memberships}
        return [(organization, roles[organization.id]) for organization in organizations if organization.id in roles]

    async def ensure_personal(self, user_id: uuid.UUID) -> Organization:
        memberships = await self.members.list_for_user(user_id)
        for organization in await self.organizations.list_by_ids([member.org_id for member in memberships]):
            if organization.personal:
                return organization
        user = await self.users.get(user_id)
        name = user.display_name or user.email.split("@", maxsplit=1)[0]
        return await self.create(user_id, name, personal=True)

    async def resolve(self, org_id: OrgId, user_id: uuid.UUID, minimum: OrgRole) -> OrgAccess:
        """A non-member gets the same 404 as an unknown organization, so existence cannot be probed."""
        member = await self.members.find(org_id, user_id)
        if member is None:
            raise OrganizationNotFoundError(str(org_id))
        access = OrgAccess(org=await self.organizations.get(org_id), user_id=user_id, role=member.role)
        if not access.allows(minimum):
            raise OrgPermissionDeniedError(str(member.role), str(minimum))
        return access

    async def resolve_default(self, org_id: OrgId | None, user_id: uuid.UUID, minimum: OrgRole) -> OrgAccess:
        """Same as `resolve`, but an omitted organization means the personal one."""
        if org_id is not None:
            return await self.resolve(org_id, user_id, minimum)
        personal = await self.ensure_personal(user_id)
        return OrgAccess(org=personal, user_id=user_id, role=OrgRole.OWNER)

    @staticmethod
    def ensure_can_manage(access: OrgAccess, role: OrgRole) -> None:
        """An owner manages anybody; anybody else only the roles strictly below their own.

        So an admin can never make an owner, promote themselves, or remove an admin or owner.
        """
        if access.role is OrgRole.OWNER:
            return
        if OrgAccess.RANKED.index(role) < OrgAccess.RANKED.index(access.role):
            return
        raise OrgPermissionDeniedError(str(access.role), str(OrgRole.OWNER))

    async def set_member_role(
        self,
        access: OrgAccess,
        user_id: uuid.UUID,
        role: OrgRole,
        scope: ProjectScope | None = None,
    ) -> OrgMember:
        if user_id == access.user_id:
            raise OwnRoleError()
        current = await self.members.get(access.org_id, user_id)
        self.ensure_can_manage(access, current.role)
        self.ensure_can_manage(access, role)
        demoting_owner = current.role is OrgRole.OWNER and role is not OrgRole.OWNER
        if demoting_owner and await self.members.count_owners(access.org_id) == 1:
            raise LastOrgOwnerError(str(access.org_id))
        return await self.members.set_role(access.org_id, user_id, role, scope)

    async def set_member_projects(
        self,
        access: OrgAccess,
        user_id: uuid.UUID,
        scope: ProjectScope,
        project_ids: list[uuid.UUID],
        production_console: bool = False,
    ) -> OrgMember:
        """Owners and admins reach everything; narrowing them is refused rather than ignored."""
        member = await self.members.get(access.org_id, user_id)
        if member.role in (OrgRole.OWNER, OrgRole.ADMIN):
            raise RoleReachesEverythingError(str(member.role))
        self.ensure_can_manage(access, member.role)

        async with UnitOfWork.atomic():
            await self.member_projects.set_for_member(
                access.org_id, user_id, project_ids if scope is ProjectScope.SELECTED else []
            )
            return await self.members.set_role(
                access.org_id, user_id, member.role, scope, production_console and member.role is OrgRole.DEVELOPER
            )

    async def remove_member(self, access: OrgAccess, user_id: uuid.UUID) -> None:
        """Anybody may leave, as long as an owner stays."""
        member = await self.members.get(access.org_id, user_id)
        if user_id != access.user_id:
            self.ensure_can_manage(access, member.role)
        if member.role is OrgRole.OWNER and await self.members.count_owners(access.org_id) == 1:
            raise LastOrgOwnerError(str(access.org_id))
        await self.members.remove(access.org_id, user_id)

    async def delete(self, access: OrgAccess) -> None:
        """Refuses while projects or a dedicated agent still point at the organization.

        Whatever another module keeps for it is closed first, through `OrgClosingPort`.
        `OrgDeleted` is published after the rows are gone, so other modules drop their data.
        """
        if access.org.personal:
            raise PersonalOrgError(str(access.org_id))
        if await self.resources.has_resources(access.org_id):
            raise OrgHasResourcesError(str(access.org_id))
        await self.closing.close(access.org_id)
        async with UnitOfWork.atomic():
            await self.members.remove_all_for_org(access.org_id)
            await self.organizations.delete(access.org_id)
        if self.events is not None:
            await self.events.publish(OrgDeleted(access.org_id))
