"""A backup id is not a key: it shows up in logs and jobs and every member of the
organization sees it. So every way to reach a copy is filtered by the organization that
asks, and a copy filed under another one is not found, not closed and not taken over."""

from __future__ import annotations

from fastapi import FastAPI
import pytest

from dooservice_orchestrator.modules.storage.errors import BackupNotYoursError, StorageNotConfiguredError
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage


async def a_stored_copy(storage, org_id) -> None:
    await storage.plan_upload(org_id, "bkp-1", "env-1", "shop", "shop", "full.zip", 1024)
    await storage.confirm_upload(org_id, "bkp-1", "location-1", "upload-1", [], 1024)


async def test_another_organizations_backup_cannot_be_downloaded(app: FastAPI, factory: Factory) -> None:
    storage, _ = build_storage()
    victim = await factory.org(await factory.user("victim@example.com"), name="victim")
    intruder = await factory.org(await factory.user("intruder@example.com"), name="intruder")
    await a_stored_copy(storage, victim.id)

    with pytest.raises(StorageNotConfiguredError):
        await storage.download_url(intruder.id, "bkp-1")
    assert (await storage.download_url(victim.id, "bkp-1")).startswith("https://location-1/")


async def test_another_organizations_backup_cannot_be_taken_over(app: FastAPI, factory: Factory) -> None:
    storage, _ = build_storage()
    victim = await factory.org(await factory.user("victim@example.com"), name="victim")
    intruder = await factory.org(await factory.user("intruder@example.com"), name="intruder")
    await a_stored_copy(storage, victim.id)

    with pytest.raises(BackupNotYoursError):
        await storage.plan_upload(intruder.id, "bkp-1", "env-9", "x", "x", "evil.zip", 1)
    await storage.abandon_upload(intruder.id, "bkp-1", "location-1", "upload-1")
    with pytest.raises(StorageNotConfiguredError):
        await storage.confirm_upload(intruder.id, "bkp-1", "location-1", "upload-1", [], 1)

    rows = await BackupCopyModel.filter(backup_id="bkp-1")
    assert {row.org_id for row in rows} == {victim.id}
    assert {row.state for row in rows if row.destination == "location-1"} == {str(CopyState.STORED)}
