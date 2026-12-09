"""Which destinations an organization gets, and what happens to the copies.

Every organization reaches every destination the platform has configured, plus its own
bucket if it added one. So the cases that matter are the edges: an install with nothing
configured, a destination that is down, and a copy whose destination has since gone.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import FastAPI

from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory

from .conftest import CUSTOMER_SECRET, build_storage, platform_config


async def test_an_organization_gets_every_destination(app: FastAPI, factory: Factory) -> None:
    """One copy in one provider is not a backup against losing that provider. And the key
    starts with the organization, by id: it is the cut that keeps one customer away from
    another, and it does not move because somebody renamed their organization."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage()

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "20260826-full.zip", 1024)

    assert [entry["destination"] for entry in uploads] == ["location-1", "location-2", "location-3"]
    expected = f"{org.id}/sales/sales/{datetime.now(UTC):%Y-%m}/20260826-full.zip"
    assert all(key == expected for _, key in presign.signed)


async def test_the_customers_own_bucket_is_added_to_ours(app: FastAPI, factory: Factory) -> None:
    """Added, never instead. The copy we keep is what lets us help when somebody
    deletes something they needed."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()
    await storage.save_customer_storage(
        org.id, "https://own.example.com", "AKIAOWN", CUSTOMER_SECRET, "my-backups", "eu-west-1", owner.id
    )

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    assert [entry["destination"] for entry in uploads] == ["location-1", "location-2", "location-3", "customer"]


async def test_every_destination_is_recorded_before_the_upload_starts(app: FastAPI, factory: Factory) -> None:
    """A copy that is signed and never finishes leaves a row somebody can find,
    which is the difference between a backup known to be incomplete and one that is
    silently absent."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()

    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    rows = await BackupCopyModel.filter(backup_id="b1")
    assert len(rows) == 3
    assert {row.state for row in rows} == {str(CopyState.PENDING)}


async def test_a_destination_that_is_down_does_not_cost_the_backup(app: FastAPI, factory: Factory) -> None:
    """Failing the whole backup because the third destination is unreachable would be
    worse than the alternative."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage()
    presign.failing = {"location-2"}

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    assert [entry["destination"] for entry in uploads] == ["location-1", "location-3"]
    down = await BackupCopyModel.get(backup_id="b1", destination="location-2")
    assert down.state == str(CopyState.FAILED)


async def test_a_confirmed_copy_records_what_it_weighs(app: FastAPI, factory: Factory) -> None:
    """Closed against the key this side signed and wrote down, not against whatever the
    agent says: the answer was already on the row."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage()
    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    await storage.confirm_upload(
        org.id, "b1", "location-1", "upload-location-1", [{"PartNumber": 1, "ETag": "x"}], 4096
    )

    row = await BackupCopyModel.get(backup_id="b1", destination="location-1")
    assert row.state == str(CopyState.STORED)
    assert row.size_bytes == 4096
    assert presign.completed == [("location-1", row.object_key)]


async def test_a_download_comes_from_a_copy_that_is_actually_there(app: FastAPI, factory: Factory) -> None:
    """Only one of the three finished, and that is the one the link points at."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()
    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)
    await storage.confirm_upload(org.id, "b1", "location-2", "u", [], 4096)

    copy = await BackupCopyModel.get(backup_id="b1", destination="location-2")
    assert await storage.download_url(org.id, "b1") == f"https://location-2/download/{copy.object_key}"


async def test_deleting_a_backup_removes_every_copy(app: FastAPI, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage()
    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    removed = await storage.forget_backup(org.id, "b1")

    assert sorted(removed) == ["location-1", "location-2", "location-3"]
    assert len(presign.removed) == 3
    assert await BackupCopyModel.filter(backup_id="b1").count() == 0


async def test_backups_taken_before_this_existed_are_adopted(app: FastAPI, factory: Factory) -> None:
    """The 8 GB already sitting in the bucket. Without this they become unreachable
    the moment the agents stop holding credentials."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()

    await storage.adopt(org.id, "old", "e1", "location-1", "sales/20260101-full.zip", 3_500_000_000)

    assert await storage.download_url(org.id, "old") == "https://location-1/download/sales/20260101-full.zip"


async def test_without_platform_destinations_nothing_is_signed(app: FastAPI, factory: Factory) -> None:
    """A development install has no storage configured, and backups stay local."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage(platform_config(count=0))

    assert await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024) == []
    assert presign.signed == []


async def test_the_object_goes_before_the_row(app: FastAPI, factory: Factory) -> None:
    """A row without an object is a discrepancy somebody can find. An object without a
    row is storage nobody knows they are paying for, and nothing left to find it by."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage()
    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)
    order: list[str] = []
    remove_object, drop_row = presign.remove, storage.copies.drop_row

    async def removing_the_object(destination, object_key) -> bool:
        order.append("object")
        return await remove_object(destination, object_key)

    async def dropping_the_row(copy_id) -> None:
        order.append("row")
        await drop_row(copy_id)

    presign.remove, storage.copies.drop_row = removing_the_object, dropping_the_row
    await storage.forget_backup(org.id, "b1")

    assert order[:2] == ["object", "row"]


async def test_a_destination_no_longer_reachable_keeps_its_row(app: FastAPI, factory: Factory) -> None:
    """The platform dropped those providers, so nothing can sign for those buckets. The
    copies are still there, and these rows are the only thing that remembers them."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()
    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    gone, presign = build_storage(platform_config(count=0))
    removed = await gone.forget_backup(org.id, "b1")

    assert removed == []
    assert presign.removed == []
    assert await BackupCopyModel.filter(backup_id="b1").count() == 3


async def test_a_backup_filed_under_another_organization_is_not_yours(app: FastAPI, factory: Factory) -> None:
    """An id is otherwise the only thing between one customer and another's backups."""
    first = await factory.signed_in_user("first@example.com")
    first_org = await factory.org(first, name="first")
    second = await factory.signed_in_user("second@example.com")
    second_org = await factory.org(second, name="second")
    storage, _ = build_storage()
    await storage.plan_upload(first_org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)

    assert await storage.copies.belongs_to("b1", first_org.id) is True
    assert await storage.copies.belongs_to("b1", second_org.id) is False
    assert await storage.copies.belongs_to("never-seen", second_org.id) is True


async def test_the_key_starts_with_the_organization(app: FastAPI, factory: Factory) -> None:
    """By its id, not its name: the id is the one thing that does not change when somebody
    renames their organization, and it makes a customer who leaves one prefix instead of
    a walk over every object."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage()

    await storage.plan_upload(org.id, "b1", "e1", "sales", "sales-development-0123", "backup.zip", 1024)

    _, key = presign.signed[0]
    parts = key.split("/")
    assert parts[0] == str(org.id)
    assert parts[1] == "sales"
    assert parts[2] == "sales-development-0123"
    assert parts[3] == f"{datetime.now(UTC):%Y-%m}"
    assert parts[4] == "backup.zip"


async def test_two_environments_named_alike_no_longer_share_a_folder(app: FastAPI, factory: Factory) -> None:
    """The key used to be `{environment}/{file}`, flat off the root of the bucket, and two
    customers not colliding rested on project names being unique platform-wide — a
    guarantee another module gives."""
    first = await factory.signed_in_user("first@example.com")
    first_org = await factory.org(first, name="first")
    second = await factory.signed_in_user("second@example.com")
    second_org = await factory.org(second, name="second")
    storage, presign = build_storage()

    await storage.plan_upload(first_org.id, "b1", "e1", "sales", "sales", "backup.zip", 1024)
    await storage.plan_upload(second_org.id, "b2", "e2", "sales", "sales", "backup.zip", 1024)

    keys = {key for _, key in presign.signed}
    assert len(keys) == 2


async def test_a_key_written_the_old_way_still_downloads(app: FastAPI, factory: Factory) -> None:
    """What is already uploaded is still found: the row keeps its exact key, so the new
    layout does not mean moving a single object."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()

    await storage.adopt(org.id, "older", "e1", "location-1", "sales/20260101-full.zip", 4096)

    assert await storage.download_url(org.id, "older") == "https://location-1/download/sales/20260101-full.zip"
