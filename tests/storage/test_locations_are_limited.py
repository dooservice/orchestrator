"""How many off-site locations a backup is written to, and the asymmetry that matters.

An organization may be allowed fewer locations than the platform has. What a *new* backup
is written to therefore depends on that limit — but what an *existing* one can be read
from or deleted from must not, or an organization that drops from three locations to one
is left with copies nobody can download and nobody can remove.

That asymmetry is the whole reason `for_writing` and `anywhere_for` are two methods, so
it is the first thing tested here.
"""

from __future__ import annotations

import uuid

from fastapi import FastAPI

from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage, platform_config


async def test_one_location_writes_to_the_first_only(app: FastAPI, factory: Factory) -> None:
    """One allowed, out of the three the platform has."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(locations=1)

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 1024)

    assert [entry["destination"] for entry in uploads] == ["location-1"]


async def test_the_locations_taken_are_always_the_first_ones_in_order(app: FastAPI, factory: Factory) -> None:
    """Stability is the point: one copy in the second location today and the third
    tomorrow would be two half sets, and neither of them a copy of anything."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(locations=2)

    first = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "monday.zip", 1024)
    second = await storage.plan_upload(org.id, "b2", "e1", "sales", "sales", "tuesday.zip", 1024)

    assert [entry["destination"] for entry in first] == ["location-1", "location-2"]
    assert [entry["destination"] for entry in second] == ["location-1", "location-2"]


async def test_no_location_allowed_writes_nowhere_off_site(app: FastAPI, factory: Factory) -> None:
    """And an empty list is a complete answer, not a failure: the agent keeps the copy
    on its own disk, which is where every backup lived before there was anywhere else."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage(locations=0)

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 1024)

    assert uploads == []
    assert presign.signed == [], "nothing was signed, so nothing was half uploaded"


async def test_a_copy_already_written_stays_downloadable_after_dropping_a_location(
    app: FastAPI, factory: Factory
) -> None:
    """The asymmetry. Written on three locations, now paying for one, and the copy in
    the third is still theirs to fetch."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    generous, _ = build_storage(locations=3)
    await generous.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 1024)
    await BackupCopyModel.filter(backup_id="b1").update(state=CopyState.STORED)
    await BackupCopyModel.filter(backup_id="b1", destination__in=["location-1", "location-2"]).delete()

    thrifty, _ = build_storage(locations=1)
    url = await thrifty.download_url(org.id, "b1")

    assert "location-3" in url, "the only copy left is in a location no longer allowed"


async def test_a_copy_in_a_dropped_location_can_still_be_deleted(app: FastAPI, factory: Factory) -> None:
    """Otherwise it is an object nobody can remove, on storage somebody pays for."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    generous, _ = build_storage(locations=3)
    await generous.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 1024)
    await BackupCopyModel.filter(backup_id="b1").update(state=CopyState.STORED)

    thrifty, presign = build_storage(locations=1)
    touched = await thrifty.forget_backup(org.id, "b1")

    assert sorted(touched) == ["location-1", "location-2", "location-3"]
    assert sorted(name for name, _ in presign.removed) == ["location-1", "location-2", "location-3"]
    assert await BackupCopyModel.filter(backup_id="b1").count() == 0


async def test_an_unmetered_organization_writes_everywhere(app: FastAPI, factory: Factory) -> None:
    """With no limit set, a copy goes everywhere the platform can put one."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(locations=None)

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 1024)

    assert [entry["destination"] for entry in uploads] == ["location-1", "location-2", "location-3"]


async def test_more_locations_allowed_than_the_platform_has_asks_for_what_exists(
    app: FastAPI, factory: Factory
) -> None:
    """Somebody on three locations while only two are configured gets two, not an error:
    what they are allowed is a ceiling, and the platform's own list is the floor."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(config=platform_config(count=2), locations=3)

    uploads = await storage.plan_upload(org.id, "b1", "e1", "sales", "sales", "20261004-full.zip", 1024)

    assert [entry["destination"] for entry in uploads] == ["location-1", "location-2"]


async def test_the_screen_gets_every_location_there_can_be(app: FastAPI, factory: Factory) -> None:
    """Three, though only one is built: what there is to add is shown next to what is in
    use, greyed out, rather than hidden."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(config=platform_config(count=1), locations=1)

    places, mine = await storage.locations(org.id, {})

    assert [(p.position, p.available, p.active) for p in places] == [
        (1, True, True),
        (2, False, False),
        (3, False, False),
    ]
    assert mine is None


async def test_a_location_says_what_each_project_keeps_there(app: FastAPI, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(config=platform_config(count=2), locations=1)
    for backup, environment, size in (("b1", "e-shop", 3), ("b2", "e-shop", 2), ("b3", "e-blog", 1)):
        await storage.plan_upload(org.id, backup, environment, "p", "p", f"{backup}.zip", 10)
        await BackupCopyModel.filter(backup_id=backup).update(state=CopyState.STORED, size_bytes=size * 1024**3)

    places, _ = await storage.locations(org.id, {"e-shop": ("p1", "shop"), "e-blog": ("p2", "blog")})

    first, second = places[0], places[1]
    assert first.active
    assert first.used_bytes == 6 * 1024**3
    assert [(h.project_name, h.used_bytes // 1024**3) for h in first.projects] == [("shop", 5), ("blog", 1)]
    assert second.available, "built, not allowed: greyed out"
    assert not second.active
    assert second.used_bytes == 0


async def test_an_unmetered_organization_has_every_built_location_active(app: FastAPI, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(config=platform_config(count=2), locations=None)

    places, _ = await storage.locations(org.id, {})

    assert [p.active for p in places] == [True, True, False], "the third is not built yet"


async def test_forgetting_everything_takes_the_platforms_copies_and_keeps_its_own_bucket(
    app: FastAPI, factory: Factory
) -> None:
    """The platform deletes what it kept; a bucket the organization configured is theirs,
    and nothing in it is touched."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, presign = build_storage(config=platform_config(count=2), locations=None)
    for backup in ("b1", "b2"):
        await storage.plan_upload(org.id, backup, "e1", "p", "p", f"{backup}.zip", 10)
    await BackupCopyModel.filter(org_id=org.id).update(state=CopyState.STORED)
    await BackupCopyModel.create(
        id=uuid.uuid4(),
        backup_id="b1",
        environment_id="e1",
        org_id=org.id,
        destination="customer-bucket",
        object_key="theirs/b1.zip",
        size_bytes=10,
        state=CopyState.STORED,
    )

    deleted = await storage.forget_all(org.id)

    assert deleted == 4
    assert sorted(name for name, _ in presign.removed) == ["location-1", "location-1", "location-2", "location-2"]
    assert [row.destination for row in await BackupCopyModel.filter(org_id=org.id)] == ["customer-bucket"]
