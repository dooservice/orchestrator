"""The last known state of each environment, so a project's page opens while its server is away.

The server stays the truth: each live listing replaces what is kept for the project. Between
listings, job results move it, and each heartbeat's usage reading, fresher still, is laid over
it when it is served. A row never moves to another project: the server is untrusted.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

import msgspec
from spica.database.unit_of_work import UnitOfWork
from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import EnvironmentMode, EnvironmentState, ListedEnvironment

from .constants import SNAPSHOT_FIELDS


class EnvironmentSnapshotModel(Model):
    """`listing` is the environment as the server last listed it, secrets already stripped; empty
    until one listing names it."""

    environment_id = fields.UUIDField(primary_key=True)
    project_id = fields.UUIDField()
    agent_id = fields.UUIDField()
    name = fields.CharField(max_length=255, default="")
    mode = fields.CharField(max_length=32, default="")
    runtime_state = fields.CharField(max_length=32, default="")
    listing = fields.JSONField(default=dict)
    refreshed_at = fields.DatetimeField()

    class Meta(Model.Meta):
        table = "environment_snapshots"
        indexes = (Index(fields=("project_id",)),)


class EnvironmentSnapshots:
    @staticmethod
    def key_of(value: object) -> uuid.UUID | None:
        try:
            return uuid.UUID(str(value))
        except ValueError:
            return None

    async def replace(self, project_id: uuid.UUID, agent_pk: uuid.UUID, environments: list[ListedEnvironment]) -> None:
        """What the server just listed for the project; whatever it left out is gone, but for one
        still being created, which its server does not list yet: its job's outcome settles it."""
        now = datetime.now(UTC)
        listed = {each.id: each for each in environments}
        held = await EnvironmentSnapshotModel.filter(environment_id__in=list(listed)).values_list(
            "environment_id", "project_id"
        )
        elsewhere = {environment_id for environment_id, holder in held if holder != project_id}
        rows = [
            EnvironmentSnapshotModel(
                environment_id=key,
                project_id=project_id,
                agent_id=agent_pk,
                name=environment.name,
                mode=str(environment.mode),
                runtime_state=str(environment.runtime_state),
                listing=msgspec.to_builtins(environment),
                refreshed_at=now,
            )
            for key, environment in listed.items()
            if key not in elsewhere
        ]
        async with UnitOfWork.atomic():
            if rows:
                await EnvironmentSnapshotModel.bulk_create(
                    rows, on_conflict=("environment_id",), update_fields=SNAPSHOT_FIELDS
                )
            await (
                EnvironmentSnapshotModel.filter(project_id=project_id)
                .exclude(environment_id__in=list(listed))
                .exclude(runtime_state=str(EnvironmentState.PROVISIONING), name="")
                .delete()
            )

    async def expect(
        self, project_id: uuid.UUID, agent_pk: uuid.UUID, environment_id: uuid.UUID, mode: EnvironmentMode
    ) -> None:
        """An environment being created; it is shown once its job names it."""
        await EnvironmentSnapshotModel.get_or_create(
            environment_id=environment_id,
            defaults={
                "project_id": project_id,
                "agent_id": agent_pk,
                "mode": str(mode),
                "runtime_state": str(EnvironmentState.PROVISIONING),
                "refreshed_at": datetime.now(UTC),
            },
        )

    async def named(self, environment_id: str, name: str) -> None:
        """Its creation finished: running under the name the server gave it."""
        key = self.key_of(environment_id)
        if key is None or not name:
            return
        await EnvironmentSnapshotModel.filter(environment_id=key).update(
            name=name, runtime_state=str(EnvironmentState.RUNNING), refreshed_at=datetime.now(UTC)
        )

    async def moved(self, environment_id: str, runtime_state: str) -> None:
        key = self.key_of(environment_id)
        row = await EnvironmentSnapshotModel.get_or_none(environment_id=key) if key is not None else None
        if row is None or not runtime_state:
            return
        row.runtime_state = runtime_state
        if row.listing:
            row.listing = {**row.listing, "runtime_state": runtime_state}
        row.refreshed_at = datetime.now(UTC)
        await row.save()

    async def of_project(self, project_id: uuid.UUID) -> list[EnvironmentSnapshotModel]:
        return await EnvironmentSnapshotModel.filter(project_id=project_id)

    async def get(self, environment_id: uuid.UUID) -> EnvironmentSnapshotModel | None:
        return await EnvironmentSnapshotModel.get_or_none(environment_id=environment_id)

    async def project_of(self, environment_id: str) -> uuid.UUID | None:
        """Kept here, else in the last usage reading, else in the usage history."""
        key = self.key_of(environment_id)
        if key is None:
            return None
        row = await EnvironmentSnapshotModel.get_or_none(environment_id=key).only("environment_id", "project_id")
        if row is not None:
            return row.project_id
        return await UsageRepository().project_of(environment_id)

    async def forget(self, environment_id: str) -> None:
        key = self.key_of(environment_id)
        if key is not None:
            await EnvironmentSnapshotModel.filter(environment_id=key).delete()

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await EnvironmentSnapshotModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await EnvironmentSnapshotModel.exclude(project_id__in=list(existing)).delete()
