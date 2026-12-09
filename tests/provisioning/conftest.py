"""A cloud that builds nothing, so the tests never reach a provider."""

from __future__ import annotations

from typing import ClassVar

from dooservice_kernel.ports import Ports
import pytest

from dooservice_orchestrator.modules.provisioning.clouds import Clouds
from dooservice_orchestrator.modules.provisioning.clouds.base import Cloud
from dooservice_orchestrator.modules.provisioning.domain import (
    CloudCatalog,
    CloudName,
    CloudServer,
    Machine,
    ServerRegion,
    ServerSize,
)
from dooservice_orchestrator.modules.provisioning.service import ServerProvisioning


class FakeCloud(Cloud):
    """Records what it was asked to build and answers whatever the test sets.

    A class attribute rather than an instance one: the code under test builds its own
    client for every call, with the key it just opened, and a test that wants to look
    at what was sent has nowhere else to look.
    """

    name: ClassVar[CloudName] = CloudName.HETZNER
    created: ClassVar[list[dict]] = []
    destroyed: ClassVar[list[str]] = []
    running: ClassVar[bool] = False
    missing: ClassVar[bool] = False

    @classmethod
    def forget(cls) -> None:
        cls.created = []
        cls.destroyed = []
        cls.running = False
        cls.missing = False

    async def catalog(self) -> CloudCatalog:
        return CloudCatalog(
            regions=[ServerRegion(id="nbg1", city="Nuremberg", country="DE")],
            sizes=[
                ServerSize(
                    id="cx22",
                    label="CX22",
                    vcpus=2,
                    memory_gb=4.0,
                    disk_gb=40,
                    monthly_price=4.59,
                    currency="EUR",
                    regions=["nbg1"],
                )
            ],
        )

    async def create(self, name: str, region: str, size: str, user_data: str) -> Machine:
        FakeCloud.created.append({"name": name, "region": region, "size": size, "user_data": user_data})
        return Machine(provider_id="4242", running=False, ip="")

    async def servers(self) -> list[CloudServer]:
        return [
            CloudServer(
                provider_id="4242",
                name="produccion",
                region="nbg1",
                size="cx22",
                ip="203.0.113.7",
                running=True,
            )
        ]

    async def fetch(self, provider_id: str) -> Machine | None:
        if FakeCloud.missing:
            return None
        return Machine(provider_id=provider_id, running=FakeCloud.running, ip="203.0.113.7")

    async def destroy(self, provider_id: str) -> None:
        """Nothing calls this any more, and the test says so: a cloud this platform
        talks to has no way of deleting a machine."""
        FakeCloud.destroyed.append(provider_id)


@pytest.fixture
def platform_reachable(app):
    """The address a new server's agent connects to, which a deployment sets and a
    test harness has no reason to carry."""
    Ports.of(app).get(ServerProvisioning).cloud_init.nats_url = "nats://nats.example:4222"
    return app


@pytest.fixture
def fake_cloud(monkeypatch: pytest.MonkeyPatch) -> type[FakeCloud]:
    FakeCloud.forget()
    monkeypatch.setitem(Clouds.BY_NAME, CloudName.HETZNER, FakeCloud)
    return FakeCloud
