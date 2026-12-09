"""How closing an account reaches the organizations it belongs to."""

from __future__ import annotations

import uuid

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports

from .domain import OrgId, OrgRole
from .events import OrgDeleted
from .ports import OrgClosingPort, OrgResourcesPort
from .repository import OrganizationRepository, OrgMemberProjectRepository, OrgMemberRepository


class MembershipAdapter:
    """Identity's MembershipPort: what closing an account would leave behind, and its cleanup.

    An organization the account alone owns blocks the closing, except the personal one,
    which goes with the account as long as it holds no projects or servers.
    Other modules' ports are fetched lazily because they are published after this one.
    """

    def __init__(self, ports: Ports, events: Events) -> None:
        self.ports = ports
        self.events = events
        self.organizations = OrganizationRepository()
        self.members = OrgMemberRepository()
        self.selections = OrgMemberProjectRepository()

    async def sole_owner_org_ids(self, user_id: uuid.UUID) -> list[str]:
        orphaned = []
        for org_id in await self.solely_owned(user_id):
            organization = await self.organizations.get(org_id)
            resources = self.ports.get(OrgResourcesPort)
            if not organization.personal or await resources.has_resources(org_id):
                orphaned.append(str(org_id))
        return orphaned

    async def remove_user_everywhere(self, user_id: uuid.UUID) -> list[str]:
        """Return the removed organizations, to be announced once the caller's transaction commits."""
        closing = self.ports.get(OrgClosingPort)
        removed = []
        for org_id in await self.solely_owned(user_id):
            if (await self.organizations.get(org_id)).personal:
                await closing.close(org_id)
                await self.members.remove_all_for_org(org_id)
                await self.organizations.delete(org_id)
                removed.append(str(org_id))
        await self.selections.remove_user(user_id)
        await self.members.remove_user(user_id)
        return removed

    async def announce_removed(self, org_ids: list[str]) -> None:
        for org_id in org_ids:
            await self.events.publish(OrgDeleted(uuid.UUID(org_id)))

    async def solely_owned(self, user_id: uuid.UUID) -> list[OrgId]:
        return [
            member.org_id
            for member in await self.members.list_for_user(user_id)
            if member.role is OrgRole.OWNER and await self.members.count_owners(member.org_id) == 1
        ]
