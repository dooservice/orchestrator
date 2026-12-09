from __future__ import annotations

from datetime import datetime
import uuid

from tortoise.functions import Sum

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.resources.api import UsageRepository

from .constants import CUSTOMER_DESTINATION
from .domain import CustomerStorage, Destination
from .models import BackupCopyModel, CopyState, OrgBackupStorageModel, StorageFigureModel


class OrgStorageRepository:
    """The only place a customer's storage secret is sealed or opened.

    Above this boundary the key is always usable; below it, always sealed.
    """

    def __init__(self, cipher: TokenCipher | None = None) -> None:
        self.cipher = cipher

    def sealed(self, secret_key: str) -> str:
        return self.cipher.encrypt(secret_key) if self.cipher else secret_key

    def opened(self, secret_key: str) -> str:
        return self.cipher.decrypt(secret_key) if self.cipher else secret_key

    async def save(
        self,
        org_id: uuid.UUID,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str,
        updated_by: uuid.UUID | None = None,
    ) -> CustomerStorage:
        result = await OrgBackupStorageModel.update_or_create(
            org_id=org_id,
            defaults={
                "endpoint": endpoint,
                "access_key": access_key,
                "secret_key": self.sealed(secret_key),
                "bucket": bucket,
                "region": region,
                "updated_by": updated_by,
            },
        )
        return self.as_shown(result[0])

    async def find(self, org_id: uuid.UUID) -> CustomerStorage | None:
        model = await OrgBackupStorageModel.get_or_none(org_id=org_id)
        return self.as_shown(model) if model else None

    async def destination_for(self, org_id: uuid.UUID) -> Destination | None:
        """The secret opened. Only the signer should ask for this."""
        model = await OrgBackupStorageModel.get_or_none(org_id=org_id)
        if model is None:
            return None
        return Destination(
            name=CUSTOMER_DESTINATION,
            endpoint=model.endpoint,
            access_key=model.access_key,
            secret_key=self.opened(model.secret_key),
            bucket=model.bucket,
            region=model.region,
            owned_by_customer=True,
        )

    async def forget(self, org_id: uuid.UUID) -> None:
        await OrgBackupStorageModel.filter(org_id=org_id).delete()

    @staticmethod
    def as_shown(model: OrgBackupStorageModel) -> CustomerStorage:
        return CustomerStorage(
            org_id=model.org_id,
            endpoint=model.endpoint,
            bucket=model.bucket,
            region=model.region,
            access_key_hint=model.access_key[-4:],
        )


class EnvironmentProjects:
    """Kept on each copy so its backups stay its project's after the environment is gone."""

    @staticmethod
    async def of(environment_id: str) -> uuid.UUID | None:
        return await UsageRepository().project_of(environment_id)


class BackupCopyRepository:
    @staticmethod
    async def record(
        backup_id: str,
        environment_id: str,
        org_id: uuid.UUID,
        destination: str,
        object_key: str,
        sha256: str = "",
        sealed: bool = False,
    ) -> BackupCopyModel:
        result = await BackupCopyModel.update_or_create(
            backup_id=backup_id,
            destination=destination,
            defaults={
                "environment_id": environment_id,
                "project_id": await EnvironmentProjects.of(environment_id),
                "org_id": org_id,
                "object_key": object_key,
                "state": str(CopyState.PENDING),
                "sha256": sha256,
                "sealed": sealed,
            },
        )
        return result[0]

    @staticmethod
    async def settle(
        backup_id: str, destination: str, state: CopyState, org_id: uuid.UUID, size_bytes: int = 0
    ) -> None:
        await BackupCopyModel.filter(backup_id=backup_id, destination=destination, org_id=org_id).update(
            state=str(state), size_bytes=size_bytes
        )

    @staticmethod
    async def find(backup_id: str, destination: str, org_id: uuid.UUID) -> BackupCopyModel | None:
        """Another organization's copy of the same id is not found: ids appear in logs and jobs."""
        return await BackupCopyModel.get_or_none(backup_id=backup_id, destination=destination, org_id=org_id)

    @staticmethod
    async def held_by_other(backup_id: str, org_id: uuid.UUID) -> bool:
        return await BackupCopyModel.filter(backup_id=backup_id).exclude(org_id=org_id).exists()

    @staticmethod
    async def bytes_by_destination(org_id: uuid.UUID) -> dict[str, dict[str, int]]:
        """Stored copies only: an uploading or failed copy holds nothing anybody can restore."""
        rows = (
            await BackupCopyModel.filter(org_id=org_id, state=str(CopyState.STORED))
            .group_by("destination", "environment_id")
            .annotate(total=Sum("size_bytes"))
            .values("destination", "environment_id", "total")
        )
        held: dict[str, dict[str, int]] = {}
        for row in rows:
            held.setdefault(row["destination"], {})[str(row["environment_id"])] = int(row["total"] or 0)
        return held

    @staticmethod
    async def project_of(backup_id: str, org_id: uuid.UUID) -> uuid.UUID | None:
        found = await BackupCopyModel.filter(backup_id=backup_id, org_id=org_id).exclude(project_id=None).first()
        return found.project_id if found is not None else None

    @staticmethod
    async def stored_copies(backup_id: str, org_id: uuid.UUID) -> list[BackupCopyModel]:
        return await BackupCopyModel.filter(backup_id=backup_id, org_id=org_id, state=str(CopyState.STORED))

    @staticmethod
    async def waiting_since_before(cutoff: datetime) -> list[BackupCopyModel]:
        """Copies still pending from an upload that began before the cutoff, and so never will finish."""
        return await BackupCopyModel.filter(state=str(CopyState.PENDING), created_at__lt=cutoff)

    @staticmethod
    async def for_org_in(org_id: uuid.UUID, destinations: list[str]) -> list[BackupCopyModel]:
        """Whatever their state."""
        return await BackupCopyModel.filter(org_id=org_id, destination__in=destinations)

    @staticmethod
    async def forget_org_in(org_id: uuid.UUID, destinations: list[str]) -> None:
        """Touches no objects."""
        await BackupCopyModel.filter(org_id=org_id, destination__in=destinations).delete()

    @staticmethod
    async def list_for_backup(backup_id: str) -> list[BackupCopyModel]:
        return await BackupCopyModel.filter(backup_id=backup_id)

    @staticmethod
    async def belongs_to(backup_id: str, org_id: uuid.UUID) -> bool:
        """A backup with no row answers yes: it may predate the register.

        Refusing it would leave objects nobody can remove. What this refuses is a backup filed
        under somebody else.
        """
        rows = await BackupCopyModel.filter(backup_id=backup_id)
        return all(row.org_id == org_id for row in rows)

    @staticmethod
    async def drop_row(copy_id: uuid.UUID) -> None:
        await BackupCopyModel.filter(id=copy_id).delete()

    @staticmethod
    async def forget_destination(destination: str) -> int:
        """Touches no objects: the next adoption files them again."""
        rows = await BackupCopyModel.filter(destination=destination).count()
        await BackupCopyModel.filter(destination=destination).delete()
        return rows


class StorageFigureRepository:
    @staticmethod
    async def forget_org(org_id: uuid.UUID) -> None:
        await StorageFigureModel.filter(org_id=org_id).delete()
