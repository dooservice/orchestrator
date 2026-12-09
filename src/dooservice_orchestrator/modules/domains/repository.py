from __future__ import annotations

import uuid

from .domain import HostnameOwner
from .models import PublishedHostnameModel


class PublishedHostnameRepository:
    @staticmethod
    async def find(owner_kind: HostnameOwner, owner_id: str) -> PublishedHostnameModel | None:
        return await PublishedHostnameModel.get_or_none(owner_kind=str(owner_kind), owner_id=owner_id)

    @staticmethod
    async def by_fqdn(fqdn: str) -> PublishedHostnameModel | None:
        return await PublishedHostnameModel.get_or_none(fqdn=fqdn)

    @staticmethod
    async def save(
        owner_kind: HostnameOwner,
        owner_id: str,
        label: str,
        fqdn: str,
        target: str,
        project_id: uuid.UUID | None = None,
        agent_pk: uuid.UUID | None = None,
    ) -> PublishedHostnameModel:
        result = await PublishedHostnameModel.update_or_create(
            owner_kind=str(owner_kind),
            owner_id=owner_id,
            defaults={
                "label": label,
                "fqdn": fqdn,
                "target": target,
                "project_id": project_id,
                "agent_pk": agent_pk,
            },
        )
        return result[0]

    @staticmethod
    async def take(owner_kind: HostnameOwner, owner_id: str) -> PublishedHostnameModel | None:
        """Read and delete in one step, so retiring a hostname cannot leave the row behind."""
        row = await PublishedHostnameRepository.find(owner_kind, owner_id)
        if row is not None:
            await PublishedHostnameModel.filter(id=row.id).delete()
        return row

    @staticmethod
    async def take_for_project(project_id: uuid.UUID) -> list[PublishedHostnameModel]:
        rows = await PublishedHostnameModel.filter(project_id=project_id)
        if rows:
            await PublishedHostnameModel.filter(project_id=project_id).delete()
        return rows

    @staticmethod
    async def take_for_agent(agent_pk: uuid.UUID) -> list[PublishedHostnameModel]:
        rows = await PublishedHostnameModel.filter(agent_pk=agent_pk)
        if rows:
            await PublishedHostnameModel.filter(agent_pk=agent_pk).delete()
        return rows

    @staticmethod
    async def list_for_agent(agent_pk: uuid.UUID) -> list[PublishedHostnameModel]:
        return await PublishedHostnameModel.filter(agent_pk=agent_pk)

    @staticmethod
    async def fqdns_for_agent(agent_pk: uuid.UUID) -> list[str]:
        """The names its certificate must cover."""
        rows = await PublishedHostnameModel.filter(agent_pk=agent_pk)
        return sorted({row.fqdn for row in rows if row.fqdn})

    @staticmethod
    async def list_all() -> list[PublishedHostnameModel]:
        return await PublishedHostnameModel.all().order_by("fqdn")
