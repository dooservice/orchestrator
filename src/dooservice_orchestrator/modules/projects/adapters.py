"""The ports other modules define and the projects module implements."""

from __future__ import annotations

from typing import ClassVar
import uuid

from dooservice_orchestrator.modules.access.api import AccessService
from dooservice_orchestrator.modules.access.domain import Permission, ProjectRole, ProjectStanding
from dooservice_orchestrator.modules.access.errors import PermissionDeniedError
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.orgs.api import OrgMemberProjectRepository, OrgMemberRepository
from dooservice_orchestrator.modules.orgs.domain import OrgMember, OrgRole

from .domain import ProjectAgent, ProjectId
from .repository import ProjectRepository


class OrgResourcesAdapter:
    def __init__(self) -> None:
        self.projects = ProjectRepository()
        self.agents = AgentRepository()

    async def has_resources(self, org_id: uuid.UUID) -> bool:
        return await self.projects.count_for_org(org_id) > 0 or await self.agents.count_for_org(org_id) > 0


class AgentAccessAdapter:
    def __init__(self) -> None:
        self.projects = ProjectRepository()
        self.access = AccessService(OrgStandingAdapter())

    async def authorize_agent_delete(self, agent_pk: uuid.UUID, user_id: uuid.UUID) -> None:
        """Every project on the agent must allow it; an agent hosting none may be cleared by anyone."""
        mappings = await self.projects.list_for_agent(agent_pk)
        permitted = set(await self.access.list_permitted_project_ids(user_id, Permission.AGENT_DELETE))
        for mapping in mappings:
            if mapping.project_id not in permitted:
                role = await self.access.role_in(mapping.project_id, user_id)
                raise PermissionDeniedError(str(Permission.AGENT_DELETE), str(role) if role else "none")


class OrgStandingAdapter:
    """Turns the caller's organization role into a project standing.

    Owners and admins reach every project, since they could grant themselves any of them.
    Developers and viewers reach every project or a named list; a developer trusted with
    production also opens its console.
    """

    GRANTS: ClassVar[dict[OrgRole, ProjectRole]] = {
        OrgRole.OWNER: ProjectRole.ADMIN,
        OrgRole.ADMIN: ProjectRole.ADMIN,
        OrgRole.DEVELOPER: ProjectRole.DEVELOPER,
        OrgRole.VIEWER: ProjectRole.VIEWER,
    }

    def __init__(self) -> None:
        self.projects = ProjectRepository()
        self.org_members = OrgMemberRepository()
        self.selections = OrgMemberProjectRepository()

    async def floor_for(self, project_id: ProjectId, user_id: uuid.UUID) -> ProjectStanding | None:
        mapping = await self.projects.find(project_id)
        return None if mapping is None else await self.floor_in(mapping.org, project_id, user_id)

    async def floor_in(
        self, org_id: uuid.UUID | None, project_id: ProjectId, user_id: uuid.UUID
    ) -> ProjectStanding | None:
        if org_id is None:
            return None
        member = await self.org_members.find(org_id, user_id)
        if member is None:
            return None
        if not member.reaches_every_project():
            selected = await self.selections.list_for_member(org_id, user_id)
            if project_id not in selected:
                return None
        return self.standing(member)

    async def floors_for(self, user_id: uuid.UUID) -> dict[ProjectId, ProjectStanding]:
        return {mapping.project_id: standing for mapping, standing in await self.reached(user_id)}

    async def reached(
        self, user_id: uuid.UUID, org_id: uuid.UUID | None = None
    ) -> list[tuple[ProjectAgent, ProjectStanding]]:
        """The projects the caller reaches, of one organization when given, each with its standing."""
        memberships = await self.org_members.list_for_user(user_id, org_id)
        if not memberships:
            return []

        selections = await self.selections.list_for_user(user_id)
        mappings = await self.projects.list_for_orgs([member.org_id for member in memberships])
        by_org = {member.org_id: member for member in memberships}

        reached: list[tuple[ProjectAgent, ProjectStanding]] = []
        for mapping in mappings:
            member = by_org.get(mapping.org)
            if member is None:
                continue
            if not member.reaches_every_project() and mapping.project_id not in selections.get(mapping.org, set()):
                continue
            reached.append((mapping, self.standing(member)))
        return reached

    def standing(self, member: OrgMember) -> ProjectStanding:
        role = self.GRANTS[member.role]
        trusted = role is ProjectRole.DEVELOPER and member.production_console
        return ProjectStanding(role, frozenset({Permission.ENVIRONMENT_CONSOLE_PRODUCTION}) if trusted else frozenset())
