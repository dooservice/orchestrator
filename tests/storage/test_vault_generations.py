"""A vault copy restores from the vault alone: no file it names expires or unlocks before it."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from urllib.parse import parse_qs, urlsplit
import uuid

from fastapi import FastAPI
import pytest

from dooservice_orchestrator.modules.storage.config import PlatformStorageConfig, StorageDestinationConfig
from dooservice_orchestrator.modules.storage.constants import VAULT_GENERATION_SPAN
from dooservice_orchestrator.modules.storage.errors import VaultFilesRefusedError
from dooservice_orchestrator.modules.storage.exports.filestore_schemas import AgentFilestoreRequest
from dooservice_orchestrator.modules.storage.exports.filestore_service import FilestoreStorage
from dooservice_orchestrator.modules.storage.vault.generations import VaultGenerations
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage

NIGHTLY_ARCHIVE = "20261214T080000Z-scheduled-full.tar"
NIGHTLY_ZIP = "20261214T080000Z-scheduled-full.zip"
DIGEST = "a9993e364706816aba3e25717850c26c9cd0d89d"
ENVIRONMENTS = [str(uuid.UUID(int=number)) for number in (4, 9, 14, 19)]


def destination(
    name: str, role: str = "primary", writing: bool = True, files_kept_days: int = 0, files_locked_days: int = 0
) -> StorageDestinationConfig:
    return StorageDestinationConfig(
        name=name,
        endpoint=f"https://{name}.example.com",
        access_key="AKIA",
        secret_key="secret",
        role=role,
        writing=writing,
        files_kept_days=files_kept_days,
        files_locked_days=files_locked_days,
    )


def vault_v2() -> StorageDestinationConfig:
    return destination("vault-v2", "vault", files_kept_days=64, files_locked_days=43)


def with_both_vaults() -> PlatformStorageConfig:
    return PlatformStorageConfig(
        destinations=[destination("b2"), destination("vault-v1", "vault", writing=False), vault_v2()]
    )


def test_no_file_expires_or_unlocks_before_a_copy_that_names_it() -> None:
    """A copy made at any hour of a generation, its upload ending a day later at most, against
    a file uploaded the moment the generation began: the soonest any of its files can go."""
    vault = vault_v2()
    start = datetime(2026, 12, 1, tzinfo=UTC)
    for environment_id in ENVIRONMENTS:
        for hour in range(0, 24 * 120, 5):
            made = start + timedelta(hours=hour)
            began = datetime.combine(VaultGenerations.began(environment_id, made.date()), time(), UTC)
            landed = made + timedelta(days=1)
            assert began <= made
            assert began + timedelta(days=vault.files_kept_days) >= landed + timedelta(days=vault.kept_days)
            assert began + timedelta(days=vault.files_locked_days) >= landed + timedelta(days=vault.locked_days)


def test_a_vault_whose_files_would_go_before_its_copies_is_refused() -> None:
    with pytest.raises(ValueError, match="files_kept_days"):
        destination("vault-v2", "vault", files_kept_days=56, files_locked_days=43)
    with pytest.raises(ValueError, match="files_locked_days"):
        destination("vault-v2", "vault", files_kept_days=64, files_locked_days=35)
    assert vault_v2().files_kept_days == vault_v2().kept_days + VAULT_GENERATION_SPAN


def test_full_uploads_spread_over_the_weeks() -> None:
    monday = datetime(2026, 12, 14, tzinfo=UTC).date()

    began = {VaultGenerations.began(environment_id, monday) for environment_id in ENVIRONMENTS}

    assert len(began) == 4
    assert all(day.weekday() == 0 and monday - timedelta(days=21) <= day <= monday for day in began)


def test_files_go_only_to_the_generation_of_today_or_yesterday() -> None:
    environment_id = ENVIRONMENTS[0]
    now = datetime(2026, 12, 15, 0, 30, tzinfo=UTC)
    today = VaultGenerations.of(environment_id, now.date())
    earlier = VaultGenerations.of(environment_id, now.date() - timedelta(days=28))

    assert VaultGenerations.writable(environment_id, today, now)
    assert not VaultGenerations.writable(environment_id, earlier, now)


async def test_a_backup_with_its_files_goes_only_to_the_vault_that_keeps_them(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, presign = build_storage(with_both_vaults())

    archive = await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", NIGHTLY_ARCHIVE, 1024)
    zipped = await storage.plan_upload(org.id, "b2", "e2", "shop", "dev", NIGHTLY_ZIP, 1024)

    assert [entry["destination"] for entry in archive] == ["b2", "vault-v2"]
    assert presign.signed[1][1].startswith(f"copies/{org.id}/shop/shop/")
    assert [entry["destination"] for entry in zipped] == ["b2", "vault-v2"]
    assert presign.signed[3][1].startswith(f"copies/{org.id}/shop/dev/")


def files_request(environment_id: str, generation: str = "", destination: str = "") -> AgentFilestoreRequest:
    return AgentFilestoreRequest(
        credential="jwt",
        environment_id=environment_id,
        project_name="shop",
        environment_name="shop",
        digests=[DIGEST],
        filename=NIGHTLY_ZIP,
        destination=destination,
        generation=generation,
    )


async def test_only_an_agent_that_sends_files_is_offered_the_vault_generation(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(with_both_vaults())
    environment_id = ENVIRONMENTS[1]

    older = await FilestoreStorage(storage, org.id, files_request(environment_id)).uploads()
    newer = await FilestoreStorage(storage, org.id, files_request(environment_id), vault_files=True).uploads()

    assert (older["vault_due"], older["vault_files"]) == (True, None)
    assert newer["vault_files"] == {
        "destination": "vault-v2",
        "generation": VaultGenerations.of(environment_id, datetime.now(UTC).date()),
    }


async def test_vault_links_take_only_content_matching_the_name(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(with_both_vaults())
    environment_id = ENVIRONMENTS[2]
    generation = VaultGenerations.of(environment_id, datetime.now(UTC).date())
    asked = files_request(environment_id, generation, "vault-v2")

    reply = await FilestoreStorage(storage, org.id, asked, vault_files=True).uploads()
    url = urlsplit(reply["destinations"][0]["urls"][0])

    assert url.path.endswith(f"/files/{org.id}/shop/shop/g{generation}/a9/{DIGEST}")
    assert "x-amz-checksum-sha1" in parse_qs(url.query)["X-Amz-SignedHeaders"][0].split(";")
    with pytest.raises(VaultFilesRefusedError):
        await FilestoreStorage(storage, org.id, asked).uploads()
    stale = files_request(environment_id, "20260105", "vault-v2")
    with pytest.raises(VaultFilesRefusedError):
        await FilestoreStorage(storage, org.id, stale, vault_files=True).uploads()
