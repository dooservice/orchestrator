"""Copies of production that delete themselves after a day.

For those who may not open a console on production: a clone with neutralized data on
production's branch. Only the expiry is stored here, kept a week past it while the copy's
address reports it expired.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from tortoise import fields
from tortoise.models import Model

from .constants import EXPIRED_ADDRESS_KEPT_FOR, TEMPORARY_FOR


class TemporaryEnvironmentModel(Model):
    environment_id = fields.CharField(max_length=64, primary_key=True)
    project_id = fields.UUIDField(db_index=True)
    created_by = fields.UUIDField()
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField()
    ended_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "temporary_environments"


class TemporaryCopies:
    async def remember(self, project_id: uuid.UUID, environment_id: str, by: uuid.UUID) -> datetime:
        expires_at = datetime.now(UTC) + TEMPORARY_FOR
        await TemporaryEnvironmentModel.create(
            environment_id=environment_id, project_id=project_id, created_by=by, expires_at=expires_at
        )
        return expires_at

    async def of_project(self, project_id: uuid.UUID) -> dict[str, datetime]:
        rows = await TemporaryEnvironmentModel.filter(project_id=project_id, ended_at__isnull=True)
        return {row.environment_id: row.expires_at for row in rows}

    async def environment_ids(self) -> list[str]:
        """Every copy this orchestrator remembers, expired or not."""
        return [row.environment_id for row in await TemporaryEnvironmentModel.all()]

    async def still_addressed(self, project_ids: list[uuid.UUID]) -> set[str]:
        """These projects' copies whose address still answers: live, or expired within the week it reports so."""
        kept_since = datetime.now(UTC) - EXPIRED_ADDRESS_KEPT_FOR
        rows = await TemporaryEnvironmentModel.filter(project_id__in=project_ids)
        return {row.environment_id for row in rows if row.ended_at is None or row.ended_at > kept_since}

    async def expired(self) -> list[TemporaryEnvironmentModel]:
        return await TemporaryEnvironmentModel.filter(expires_at__lte=datetime.now(UTC), ended_at__isnull=True)

    async def end(self, environment_id: str) -> None:
        await TemporaryEnvironmentModel.filter(environment_id=environment_id).update(ended_at=datetime.now(UTC))

    async def forgotten(self) -> list[TemporaryEnvironmentModel]:
        """Copies expired long enough that their address no longer reports it."""
        return await TemporaryEnvironmentModel.filter(ended_at__lte=datetime.now(UTC) - EXPIRED_ADDRESS_KEPT_FOR)

    async def forget(self, environment_id: str) -> None:
        await TemporaryEnvironmentModel.filter(environment_id=environment_id).delete()

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await TemporaryEnvironmentModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await TemporaryEnvironmentModel.exclude(project_id__in=list(existing)).delete()
