from __future__ import annotations

from enum import StrEnum
from typing import ClassVar
import uuid

from tortoise import fields
from tortoise.models import Model


class CopyState(StrEnum):
    """How far a copy got.

    `PENDING` is written before any byte moves, so a copy that never completes leaves a
    trace. `FAILED` belongs to the copy, not the backup, which may be good elsewhere.
    """

    PENDING = "pending"
    STORED = "stored"
    FAILED = "failed"


class OrgBackupStorageModel(Model):
    sealed_columns: ClassVar[tuple[str, ...]] = ("secret_key",)

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField(unique=True)
    endpoint = fields.CharField(max_length=255)
    access_key = fields.CharField(max_length=255)
    secret_key = fields.CharField(max_length=512)
    bucket = fields.CharField(max_length=255)
    region = fields.CharField(max_length=64, default="us-east-1")
    updated_by = fields.UUIDField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "org_backup_storage"


class BackupCopyModel(Model):
    """One copy of one backup in one destination.

    `sha256` lets a copy be checked after the server that made it is gone. `sealed` means
    the object is sealed with its organization's key. `released_at` is when its environment
    was deleted.
    """

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    backup_id = fields.CharField(max_length=64, db_index=True)
    environment_id = fields.CharField(max_length=64, db_index=True)
    project_id = fields.UUIDField(null=True)
    org_id = fields.UUIDField(db_index=True)
    destination = fields.CharField(max_length=64)
    object_key = fields.CharField(max_length=512)
    size_bytes = fields.BigIntField(default=0)
    state = fields.CharField(max_length=16, default=str(CopyState.PENDING))
    sha256 = fields.CharField(max_length=64, default="", db_default="")
    sealed = fields.BooleanField(default=False, db_default=False)
    released_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "backup_copies"
        unique_together = (("backup_id", "destination"),)


class BackupCheckModel(Model):
    """One restore test: a backup loaded into a database of its own, counted and dropped.

    `skipped` says why it was not tried and is not a failure.
    """

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    environment_id = fields.CharField(max_length=64)
    agent_id = fields.UUIDField()
    backup_id = fields.CharField(max_length=64, default="")
    ok = fields.BooleanField(default=False)
    skipped = fields.CharField(max_length=255, default="")
    detail = fields.CharField(max_length=512, default="")
    tables = fields.IntField(default=0)
    users = fields.IntField(default=0)
    checked_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "backup_checks"


class StorageFigureModel(Model):
    """What one environment's stored copies weighed on one day, for telling growth from noise."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    environment_id = fields.CharField(max_length=64)
    org_id = fields.UUIDField()
    day = fields.DateField()
    stored_bytes = fields.BigIntField(default=0)

    class Meta(Model.Meta):
        table = "storage_figures"
        unique_together = (("environment_id", "day"),)
