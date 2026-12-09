"""A copy is stored when the bucket holds all of it, and gone when the bucket says so."""

from __future__ import annotations

from fastapi import FastAPI
import pytest

from dooservice_orchestrator.modules.storage.errors import CopiesNotRemovedError, UploadIncompleteError
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage, platform_config


async def test_a_copy_the_bucket_holds_less_of_is_failed(app: FastAPI, factory: Factory) -> None:
    """The agent hears it failed, keeps the file and sends it again on its next round."""
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, presign = build_storage(platform_config(1))
    [plan] = await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", "a-scheduled-full.zip", 1024)
    presign.short[plan["object_key"]] = 512

    with pytest.raises(UploadIncompleteError):
        await storage.confirm_upload(org.id, "b1", "location-1", "upload", [], 1024)

    copy = await BackupCopyModel.get(backup_id="b1")
    assert copy.state == str(CopyState.FAILED)


async def test_a_copy_that_could_not_be_deleted_stays_on_file(app: FastAPI, factory: Factory) -> None:
    """It used to be forgotten anyway, and the object stayed in the bucket with nothing
    pointing at it. Now the request fails, and the agent keeps its record and asks again."""
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, presign = build_storage(platform_config(2))
    await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", "a-scheduled-full.zip", 1024)
    presign.failing.add("location-2")

    with pytest.raises(CopiesNotRemovedError):
        await storage.forget_backup(org.id, "b1")

    assert [copy.destination for copy in await BackupCopyModel.filter(backup_id="b1")] == ["location-2"]


async def test_an_organization_that_leaves_keeps_on_file_what_could_not_be_deleted(
    app: FastAPI, factory: Factory
) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, presign = build_storage(platform_config(2))
    await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", "a-scheduled-full.zip", 1024)
    presign.failing.add("location-1")

    removed = await storage.forget_all(org.id)

    assert removed == 1
    assert [copy.destination for copy in await BackupCopyModel.filter(backup_id="b1")] == ["location-1"]
