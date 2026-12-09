"""The vault gets one nightly backup a week per environment, and nobody deletes from it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

from dooservice_orchestrator.modules.storage.backups.sweep import UploadSweep
from dooservice_orchestrator.modules.storage.config import PlatformStorageConfig, StorageDestinationConfig
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.modules.storage.repository import BackupCopyRepository
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage

NIGHTLY = "20261011T080000Z-scheduled-full.zip"
MANUAL = "20261011T150000Z-manual-full.zip"


def with_a_vault() -> PlatformStorageConfig:
    def destination(name: str, role: str) -> StorageDestinationConfig:
        return StorageDestinationConfig(
            name=name, endpoint=f"https://{name}.example.com", access_key="AKIA", secret_key="secret", role=role
        )

    return PlatformStorageConfig(destinations=[destination("b2", "primary"), destination("r2", "vault")])


async def test_the_first_nightly_backup_of_the_week_also_goes_to_the_vault(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(with_a_vault())

    first = await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", NIGHTLY, 1024)
    await storage.copies.settle("b1", "r2", CopyState.STORED, org.id, 1024)
    second = await storage.plan_upload(org.id, "b2", "e1", "shop", "shop", NIGHTLY, 1024)

    assert [entry["destination"] for entry in first] == ["b2", "r2"]
    assert [entry["destination"] for entry in second] == ["b2"]


async def test_a_manual_backup_never_goes_to_the_vault(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(with_a_vault())

    uploads = await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", MANUAL, 1024)

    assert [entry["destination"] for entry in uploads] == ["b2"]


async def test_backups_that_stay_on_the_server_do_not_reach_the_vault_either(app: FastAPI, factory: Factory) -> None:
    """The vault insures what leaves the server; backups kept at home have nothing to insure."""
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(with_a_vault(), locations=0)

    assert await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", NIGHTLY, 1024) == []


async def test_deleting_a_backup_leaves_its_vault_copy(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, presign = build_storage(with_a_vault())
    await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", NIGHTLY, 1024)

    removed = await storage.forget_backup(org.id, "b1")

    assert removed == ["b2"]
    assert [name for name, _ in presign.removed] == ["b2"]
    assert await BackupCopyModel.filter(backup_id="b1", destination="r2").exists()


async def test_the_sweep_forgets_vault_copies_the_bucket_has_expired(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(with_a_vault())
    await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", NIGHTLY, 1024)
    await storage.copies.settle("b1", "r2", CopyState.STORED, org.id, 1024)
    await BackupCopyModel.filter(destination="r2").update(created_at=datetime.now(UTC) - timedelta(days=40))
    sweep = UploadSweep(with_a_vault(), BackupCopyRepository())

    expired = await sweep.expire("r2", 35, datetime.now(UTC), dry_run=False)

    assert expired == 1
    assert not await BackupCopyModel.filter(destination="r2").exists()
    assert await BackupCopyModel.filter(destination="b2").exists()
