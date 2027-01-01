from __future__ import annotations

import uuid

from spica.database.unit_of_work import UnitOfWork

from dooservice_orchestrator.modules.identity.api import UserRepository

from .domain import Organization, OrgId, OrgMember, OrgRole, ProjectScope
from .errors import OrganizationNotFoundError, OrgMemberNotFoundError
from .models import OrganizationModel, OrgMemberModel, OrgMemberProjectModel


class OrganizationRepository:
    async def create(self, name: str, slug: str, personal: bool) -> Organization:
        model = await OrganizationModel.create(name=name, slug=slug, personal=personal)
        return model.to_struct()

    async def find(self, org_id: OrgId) -> Organization | None:
        model = await OrganizationModel.get_or_none(id=org_id)
        return model.to_struct() if model else None

    async def get(self, org_id: OrgId) -> Organization:
        organization = await self.find(org_id)
        if organization is None:
            raise OrganizationNotFoundError(str(org_id))
        return organization

    async def slug_exists(self, slug: str) -> bool:
        return await OrganizationModel.filter(slug=slug).exists()

    async def list_all(self) -> list[Organization]:
        """Operator tooling only; anything a session reaches goes through a membership."""
        return [model.to_struct() for model in await OrganizationModel.all().order_by("name")]

    async def operators(self, org_id: OrgId) -> list[tuple[str, str]]:
        """Owners and admins as (email, language), the people alerted about this organization.

        Developers and viewers are left out because they cannot act on the alerts.
        Empty when nobody qualifies; the caller then sends nothing.
        """
        members = await OrgMemberModel.filter(org_id=org_id, role__in=[str(OrgRole.OWNER), str(OrgRole.ADMIN)])
        if not members:
            return []
        users = await UserRepository().list_by_ids([member.user_id for member in members])
        return sorted({(user.email, user.language) for user in users if user.email})

    async def operator_people(self, org_id: OrgId) -> list[tuple[uuid.UUID, str, str, str, str]]:
        """The same people as `operators`, as (id, name, email, language, role), owners first."""
        members = await OrgMemberModel.filter(org_id=org_id, role__in=[str(OrgRole.OWNER), str(OrgRole.ADMIN)])
        roles = {member.user_id: member.role for member in members}
        users = await UserRepository().list_by_ids(list(roles)) if roles else []
        return sorted(
            ((user.id, user.display_name, user.email, user.language, roles[user.id]) for user in users if user.email),
            key=lambda person: (person[4] != str(OrgRole.OWNER), person[2]),
        )

    async def list_by_ids(self, org_ids: list[OrgId]) -> list[Organization]:
        if not org_ids:
            return []
        models = await OrganizationModel.filter(id__in=org_ids).order_by("created_at").all()
        return [model.to_struct() for model in models]

    async def rename(self, org_id: OrgId, name: str) -> Organization:
        updated = await OrganizationModel.filter(id=org_id).update(name=name)
        if updated == 0:
            raise OrganizationNotFoundError(str(org_id))
        return await self.get(org_id)

    async def delete(self, org_id: OrgId) -> None:
        deleted = await OrganizationModel.filter(id=org_id).delete()
        if deleted == 0:
            raise OrganizationNotFoundError(str(org_id))


class OrgMemberRepository:
    async def add(
        self,
        org_id: OrgId,
        user_id: uuid.UUID,
        role: OrgRole,
        scope: ProjectScope = ProjectScope.ALL,
    ) -> OrgMember:
        result = await OrgMemberModel.update_or_create(
            org_id=org_id, user_id=user_id, defaults={"role": str(role), "scope": str(scope)}
        )
        return result[0].to_struct()

    async def find(self, org_id: OrgId, user_id: uuid.UUID) -> OrgMember | None:
        model = await OrgMemberModel.get_or_none(org_id=org_id, user_id=user_id)
        return model.to_struct() if model else None

    async def get(self, org_id: OrgId, user_id: uuid.UUID) -> OrgMember:
        member = await self.find(org_id, user_id)
        if member is None:
            raise OrgMemberNotFoundError(str(org_id), str(user_id))
        return member

    async def list_for_org(self, org_id: OrgId) -> list[OrgMember]:
        models = await OrgMemberModel.filter(org_id=org_id).order_by("created_at").all()
        return [model.to_struct() for model in models]

    async def remove_user(self, user_id: uuid.UUID) -> None:
        await OrgMemberModel.filter(user_id=user_id).delete()

    async def list_for_user(self, user_id: uuid.UUID, org_id: OrgId | None = None) -> list[OrgMember]:
        query = OrgMemberModel.filter(user_id=user_id)
        if org_id is not None:
            query = query.filter(org_id=org_id)
        return [model.to_struct() for model in await query.order_by("created_at")]

    async def set_role(
        self,
        org_id: OrgId,
        user_id: uuid.UUID,
        role: OrgRole,
        scope: ProjectScope | None = None,
        production_console: bool | None = None,
    ) -> OrgMember:
        changes: dict[str, str | bool] = {"role": str(role)}
        if scope is not None:
            changes["scope"] = str(scope)
        if production_console is not None:
            changes["production_console"] = production_console
        updated = await OrgMemberModel.filter(org_id=org_id, user_id=user_id).update(**changes)
        if updated == 0:
            raise OrgMemberNotFoundError(str(org_id), str(user_id))
        return await self.get(org_id, user_id)

    async def remove(self, org_id: OrgId, user_id: uuid.UUID) -> None:
        deleted = await OrgMemberModel.filter(org_id=org_id, user_id=user_id).delete()
        if deleted == 0:
            raise OrgMemberNotFoundError(str(org_id), str(user_id))

    async def remove_all_for_org(self, org_id: OrgId) -> None:
        await OrgMemberModel.filter(org_id=org_id).delete()

    async def count_owners(self, org_id: OrgId) -> int:
        return await OrgMemberModel.filter(org_id=org_id, role=str(OrgRole.OWNER)).count()


class OrgMemberProjectRepository:
    async def set_for_member(self, org_id: OrgId, user_id: uuid.UUID, project_ids: list[uuid.UUID]) -> None:
        """Replaces the whole selection."""
        async with UnitOfWork.atomic():
            await OrgMemberProjectModel.filter(org_id=org_id, user_id=user_id).delete()
            for project_id in project_ids:
                await OrgMemberProjectModel.create(org_id=org_id, user_id=user_id, project_id=project_id)

    async def list_for_member(self, org_id: OrgId, user_id: uuid.UUID) -> list[uuid.UUID]:
        rows = await OrgMemberProjectModel.filter(org_id=org_id, user_id=user_id)
        return [row.project_id for row in rows]

    async def list_for_org(self, org_id: OrgId) -> dict[uuid.UUID, set[uuid.UUID]]:
        selections: dict[uuid.UUID, set[uuid.UUID]] = {}
        for row in await OrgMemberProjectModel.filter(org_id=org_id):
            selections.setdefault(row.user_id, set()).add(row.project_id)
        return selections

    async def list_for_user(self, user_id: uuid.UUID) -> dict[OrgId, set[uuid.UUID]]:
        selections: dict[OrgId, set[uuid.UUID]] = {}
        for row in await OrgMemberProjectModel.filter(user_id=user_id):
            selections.setdefault(row.org_id, set()).add(row.project_id)
        return selections

    async def remove_user(self, user_id: uuid.UUID) -> None:
        await OrgMemberProjectModel.filter(user_id=user_id).delete()

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await OrgMemberProjectModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await OrgMemberProjectModel.exclude(project_id__in=list(existing)).delete()
