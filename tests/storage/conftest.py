"""Stand-ins for the object stores, so the tests never reach a network."""

from __future__ import annotations

import pytest

from dooservice_orchestrator.modules.storage import endpoints
from dooservice_orchestrator.modules.storage.config import PlatformStorageConfig, StorageDestinationConfig
from dooservice_orchestrator.modules.storage.destinations import StorageDestinations
from dooservice_orchestrator.modules.storage.presign import PresignService
from dooservice_orchestrator.modules.storage.repository import BackupCopyRepository, OrgStorageRepository
from dooservice_orchestrator.modules.storage.service import BackupStorage

PLATFORM_SECRET = "platform-secret-key"
CUSTOMER_SECRET = "customer-secret-key"


def platform_config(count: int = 3) -> PlatformStorageConfig:
    return PlatformStorageConfig(
        destinations=[
            StorageDestinationConfig(
                name=f"location-{number}",
                endpoint=f"https://s{number}.example.com",
                access_key=f"AKIA000{number}",
                secret_key=PLATFORM_SECRET,
                bucket="dooservice-backups",
                region="us-east-1",
            )
            for number in range(1, count + 1)
        ]
    )


class FakePresign(PresignService):
    """Signs nothing and records what it was asked to sign.

    `failing` names the destinations that should refuse, which is how the tests get at
    the question that matters: whether one bad destination costs the whole backup.
    """

    def __init__(self) -> None:
        self.signed: list[tuple[str, str]] = []
        self.completed: list[tuple[str, str]] = []
        self.removed: list[tuple[str, str]] = []
        self.checked: list[str] = []
        self.failing: set[str] = set()
        self.short: dict[str, int] = {}

    async def sign_upload(self, destination, object_key: str, file_size: int) -> dict:
        if destination.name in self.failing:
            raise RuntimeError(f"{destination.name} is unreachable")
        self.signed.append((destination.name, object_key))
        return {
            "destination": destination.name,
            "object_key": object_key,
            "upload_id": f"upload-{destination.name}",
            "part_urls": [f"https://{destination.name}/part/1"],
            "part_size": 50 * 1024 * 1024,
        }

    async def complete_upload(self, destination, object_key: str, upload_id: str, parts: list[dict]) -> None:
        self.completed.append((destination.name, object_key))

    async def abort_upload(self, destination, object_key: str, upload_id: str) -> None:
        return None

    async def sign_download(self, destination, object_key: str, expires_in: int = 3600) -> str:
        return f"https://{destination.name}/download/{object_key}"

    async def holds(self, destination, object_key: str, size_bytes: int) -> int:
        return self.short.get(object_key, size_bytes)

    async def remove(self, destination, object_key: str) -> bool:
        if destination.name in self.failing:
            return False
        self.removed.append((destination.name, object_key))
        return True

    async def check(self, destination) -> None:
        if destination.name in self.failing:
            raise RuntimeError("unreachable")
        self.checked.append(destination.endpoint)


class AllowedLocations:
    """How many locations an organization may use, set by the test.

    `None` is every one of them, the default.
    """

    def __init__(self, locations: int | None = None, backup_gb: int | None = None) -> None:
        self.locations = locations
        self.backup_gb = backup_gb

    async def locations_for(self, org_id) -> int | None:
        return self.locations

    async def backup_gb_for(self, org_id) -> int | None:
        return self.backup_gb


def build_storage(
    config: PlatformStorageConfig | None = None, locations: int | None = None
) -> tuple[BackupStorage, FakePresign]:
    presign = FakePresign()
    customer_storage = OrgStorageRepository()
    storage = BackupStorage(
        StorageDestinations(config or platform_config(), customer_storage, AllowedLocations(locations)),
        presign,
        customer_storage,
        BackupCopyRepository(),
    )
    return storage, presign


@pytest.fixture(autouse=True)
def example_names_resolve_publicly(monkeypatch: pytest.MonkeyPatch) -> None:
    """`*.example.com` stands for a customer's real bucket, so it resolves to a public address."""
    real = endpoints.PublicEndpoints.addresses_of

    async def addresses_of(host: str, port: int) -> list[str]:
        if host.endswith(".example.com"):
            return ["93.184.216.34"]
        return await real(host, port)

    monkeypatch.setattr(endpoints.PublicEndpoints, "addresses_of", staticmethod(addresses_of))
