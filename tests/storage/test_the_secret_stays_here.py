"""A customer's storage secret goes in and never comes back out.

The same guarantee the DNS token has, and worth the same kind of test: the secret is
typed into a form, so unlike a platform credential it lives in the database, and a
response model is one field away from returning it by accident.
"""

from __future__ import annotations

from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.storage.models import OrgBackupStorageModel
from dooservice_orchestrator.modules.storage.repository import OrgStorageRepository
from dooservice_orchestrator.modules.storage.service import BackupStorage
from dooservice_orchestrator.testing.factories import Factory

from .conftest import CUSTOMER_SECRET, build_storage, platform_config


async def configure(client: AsyncClient, org_id, secret: str = CUSTOMER_SECRET):
    return await client.put(
        f"/api/v2/orgs/{org_id}/backup-storage",
        json={
            "endpoint": "https://own.example.com",
            "access_key": "AKIAOWNKEY1234",
            "secret_key": secret,
            "bucket": "my-backups",
            "region": "eu-west-1",
        },
    )


async def test_no_route_hands_the_secret_back(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()
    Ports.of(app).replace(BackupStorage, storage)

    saved = await configure(client, org.id)
    shown = await client.get(f"/api/v2/orgs/{org.id}/backup-storage")

    assert saved.status_code == 200
    assert CUSTOMER_SECRET not in saved.text
    assert CUSTOMER_SECRET not in shown.text
    assert shown.json()["own_storage"]["access_key_hint"] == "1234"


async def test_the_secret_is_sealed_in_the_row(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    """A copy of the database — a backup, a stolen file, a support dump — carries the
    tables and not the key that opens them."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()
    Ports.of(app).replace(BackupStorage, storage)
    Ports.of(app).get(BackupStorage).customer_storage.cipher = TokenCipher("a-session-key")

    await configure(client, org.id)

    row = await OrgBackupStorageModel.get(org_id=org.id)
    assert row.secret_key != CUSTOMER_SECRET
    assert row.secret_key.startswith(TokenCipher.PREFIX)


async def test_the_signer_gets_the_secret_back_usable(app: FastAPI, factory: Factory) -> None:
    """Sealed in the row, plain by the time it reaches the thing that signs with it."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage()
    storage.customer_storage = OrgStorageRepository(TokenCipher("a-session-key"))
    storage.destinations.customer_storage = storage.customer_storage

    await storage.save_customer_storage(
        org.id, "https://own.example.com", "AKIAOWN", CUSTOMER_SECRET, "my-backups", "eu-west-1", owner.id
    )
    destination = await storage.customer_storage.destination_for(org.id)

    assert destination is not None
    assert destination.secret_key == CUSTOMER_SECRET


async def test_the_platform_credentials_never_reach_a_response(
    app: FastAPI, client: AsyncClient, factory: Factory
) -> None:
    """The destinations are named on the screen so somebody can see where their
    backups go. Named, and nothing else."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(platform_config())
    Ports.of(app).replace(BackupStorage, storage)

    shown = await client.get(f"/api/v2/orgs/{org.id}/backup-storage")

    assert shown.status_code == 200
    assert "platform-secret-key" not in shown.text
    assert "AKIA0001" not in shown.text
    assert [entry["name"] for entry in shown.json()["platform_destinations"]] == [
        "location-1",
        "location-2",
        "location-3",
    ]


async def test_an_install_with_no_storage_lists_nothing(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    """No destinations configured, so none are listed. An empty list is the answer, not
    a failure: every backup stays on its own server's disk."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    storage, _ = build_storage(platform_config(count=0))
    Ports.of(app).replace(BackupStorage, storage)

    shown = await client.get(f"/api/v2/orgs/{org.id}/backup-storage")

    assert shown.status_code == 200
    assert shown.json()["platform_destinations"] == []
