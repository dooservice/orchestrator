"""What a failed upload leaves behind, and clearing it.

A failure used to leave the parts already sent in the bucket, where no listing shows
them, and a copy on file as `pending` for ever. The agent now aborts what it gives up
on; the sweep clears what piled up before it did.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import mock

from fastapi import FastAPI

from dooservice_orchestrator.modules.storage.backups.sweep import UploadSweep
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.modules.storage.repository import BackupCopyRepository
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage, platform_config


class Upload:
    def __init__(self, key: str, upload_id: str, started: datetime) -> None:
        self.key, self.upload_id, self.started = key, upload_id, started


class Bucket:
    """Holds unfinished uploads and remembers which ones it was told to abort."""

    def __init__(self, uploads: list[Upload]) -> None:
        self.uploads = uploads
        self.aborted: list[str] = []

    async def open_multipart_uploads(self) -> list[Upload]:
        return self.uploads

    async def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        self.aborted.append(upload_id)


async def test_an_abandoned_upload_is_aborted_and_the_copy_settled(app: FastAPI, factory: Factory) -> None:
    """The key comes from the row, as on a confirmation: it is the one this side signed."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage(locations=1)
    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 6 * 1024**3)

    with mock.patch.object(presign, "abort_upload", new=mock.AsyncMock()) as abort:
        await storage.abandon_upload(org.id, "b1", "location-1", "upload-location-1")

    copy = await BackupCopyModel.get(backup_id="b1", destination="location-1")
    assert copy.state == CopyState.FAILED, "no longer expected"
    assert abort.await_args is not None
    assert abort.await_args.args[1] == copy.object_key


async def test_aborting_an_upload_nobody_signed_is_a_no_op(app: FastAPI, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage(locations=1)

    with mock.patch.object(presign, "abort_upload", new=mock.AsyncMock()) as abort:
        await storage.abandon_upload(org.id, "nunca", "location-1", "u")

    abort.assert_not_awaited()


async def test_the_sweep_reports_before_it_acts(app: FastAPI, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    old = datetime.now(UTC) - timedelta(days=3)
    await BackupCopyRepository.record("b1", "e1", org.id, "location-1", "k1")
    await BackupCopyModel.filter(backup_id="b1").update(created_at=old)
    bucket = Bucket([Upload("k1", "u1", old)])

    with mock.patch(
        "dooservice_orchestrator.modules.storage.backups.sweep.PresignService.client_for", return_value=bucket
    ):
        outcome = await UploadSweep(platform_config(count=1), BackupCopyRepository()).run()

    assert (outcome.aborted, outcome.settled) == (1, 1)
    assert bucket.aborted == [], "a report, not an action"
    assert (await BackupCopyModel.get(backup_id="b1")).state == CopyState.PENDING


async def test_the_sweep_clears_only_what_is_more_than_a_day_old(app: FastAPI, factory: Factory) -> None:
    """Part URLs last twelve hours, so an older upload cannot finish — and a younger one
    may simply still be running."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    old, fresh = datetime.now(UTC) - timedelta(days=3), datetime.now(UTC) - timedelta(hours=2)
    await BackupCopyRepository.record("old", "e1", org.id, "location-1", "k1")
    await BackupCopyRepository.record("new", "e1", org.id, "location-1", "k2")
    await BackupCopyModel.filter(backup_id="old").update(created_at=old)
    bucket = Bucket([Upload("k1", "u-old", old), Upload("k2", "u-new", fresh)])

    with mock.patch(
        "dooservice_orchestrator.modules.storage.backups.sweep.PresignService.client_for", return_value=bucket
    ):
        outcome = await UploadSweep(platform_config(count=1), BackupCopyRepository()).run(dry_run=False)

    assert bucket.aborted == ["u-old"]
    assert outcome.settled == 1
    assert (await BackupCopyModel.get(backup_id="old")).state == CopyState.FAILED
    assert (await BackupCopyModel.get(backup_id="new")).state == CopyState.PENDING
