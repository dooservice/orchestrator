"""Each backup says where it is kept off its server, and a restore can take it from one."""

from __future__ import annotations

from datetime import timedelta

from fastapi import FastAPI

from dooservice_orchestrator.modules.storage.backups.placements import BackupPlacements
from dooservice_orchestrator.modules.storage.config import PlatformStorageConfig, StorageDestinationConfig
from dooservice_orchestrator.modules.storage.models import CopyState
from dooservice_orchestrator.testing.factories import Factory
from dooservice_protocol import BackupOrigin

from .conftest import build_storage

NIGHTLY = "20261011T080000Z-scheduled-full.zip"


def primary_and_vault() -> PlatformStorageConfig:
    def destination(name: str, role: str, area: str) -> StorageDestinationConfig:
        return StorageDestinationConfig(
            name=name, endpoint=f"https://{name}.example.com", access_key="AKIA", secret_key="s", role=role, area=area
        )

    return PlatformStorageConfig(
        destinations=[destination("main", "primary", "eu"), destination("safe", "vault", "na")]
    )


async def stored_twice(factory: Factory):
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(primary_and_vault())
    await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", NIGHTLY, 1024)
    for name in ("main", "safe"):
        await storage.copies.settle("b1", name, CopyState.STORED, org.id, 1024)
    return org, storage


async def test_a_backup_lists_its_places_and_the_vault_says_its_dates(app: FastAPI, factory: Factory) -> None:
    org, storage = await stored_twice(factory)

    [main, safe] = (await BackupPlacements(storage.destinations).of(org.id, "e1"))["b1"]

    assert (main["place"], main["area"], safe["place"], safe["area"]) == ("primary", "eu", "vault", "na")
    stored = safe["stored_at"]
    assert safe["locked_until"] > stored
    assert safe["expires_on"] > safe["locked_until"]
    assert "locked_until" not in main


async def test_the_vault_summary_counts_this_organizations_copies(app: FastAPI, factory: Factory) -> None:
    org, storage = await stored_twice(factory)

    vault = await BackupPlacements(storage.destinations).vault_of(
        org.id, await storage.copies.bytes_by_destination(org.id)
    )

    assert vault is not None
    assert (vault["area"], vault["copies"], vault["used_bytes"], vault["kept_days"], vault["locked_days"]) == (
        "na",
        1,
        1024,
        35,
        14,
    )
    assert vault["next_copy_on"] is not None


async def test_a_restore_asked_from_the_vault_is_signed_there(app: FastAPI, factory: Factory) -> None:
    org, storage = await stored_twice(factory)

    anywhere = await storage.download(org.id, "b1")
    vault = await storage.download(org.id, "b1", origin=BackupOrigin.VAULT)

    assert anywhere.url.startswith("https://main/")
    assert vault.url.startswith("https://safe/")


async def test_moments_from_sqlite_come_back_as_datetimes() -> None:
    when = BackupPlacements.moment("2026-10-12 03:00:00")

    assert when is not None
    assert when.utcoffset() == timedelta(0)
