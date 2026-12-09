"""Vultr takes user data base64-encoded and an OS by numeric id, looked up by name
because the ids are reassigned when a release is retired."""

from __future__ import annotations

import base64
from typing import ClassVar

from ..domain import CloudCatalog, CloudName, CloudServer, Machine, ServerRegion, ServerSize
from ..errors import CloudRejectedError
from .base import Cloud
from .constants import ACTIVE, MEGABYTES_PER_GIGABYTE, UBUNTU


class VultrCloud(Cloud):
    name: ClassVar[CloudName] = CloudName.VULTR
    base_url: ClassVar[str] = "https://api.vultr.com/v2"

    async def catalog(self) -> CloudCatalog:
        regions = await self.request("GET", "/regions?per_page=500")
        plans = await self.request("GET", "/plans?per_page=500")
        return CloudCatalog(
            regions=[
                ServerRegion(id=entry["id"], city=entry.get("city", entry["id"]), country=entry.get("country", ""))
                for entry in regions.get("regions", [])
            ],
            sizes=[size for size in map(self.as_size, plans.get("plans", [])) if size is not None],
        )

    def as_size(self, entry: dict) -> ServerSize | None:
        memory_gb = float(entry.get("ram", 0)) / MEGABYTES_PER_GIGABYTE
        if not self.usable(memory_gb):
            return None
        vcpus = int(entry.get("vcpu_count", 0))
        return ServerSize(
            id=entry["id"],
            label=f"{vcpus} vCPU · {memory_gb:g} GB",
            vcpus=vcpus,
            memory_gb=memory_gb,
            disk_gb=int(entry.get("disk", 0)),
            monthly_price=round(float(entry.get("monthly_cost", 0)), 2),
            currency="USD",
            regions=list(entry.get("locations", [])),
        )

    async def ubuntu_id(self) -> int:
        answer = await self.request("GET", "/os?per_page=500")
        for entry in answer.get("os", []):
            name = entry.get("name", "")
            if UBUNTU in name and "x64" in name:
                return int(entry["id"])
        raise CloudRejectedError(self.name, f"{UBUNTU} x64 is not on offer")

    async def create(self, name: str, region: str, size: str, user_data: str) -> Machine:
        answer = await self.request(
            "POST",
            "/instances",
            {
                "region": region,
                "plan": size,
                "os_id": await self.ubuntu_id(),
                "label": name,
                "hostname": name,
                "tags": ["dooservice"],
                "user_data": base64.b64encode(user_data.encode()).decode(),
                "backups": "disabled",
            },
        )
        return self.as_machine(answer["instance"])

    async def servers(self) -> list[CloudServer]:
        answer = await self.request("GET", "/instances?per_page=500")
        return [
            CloudServer(
                provider_id=str(instance["id"]),
                name=instance.get("label", "") or instance.get("hostname", ""),
                region=instance.get("region", ""),
                size=instance.get("plan", ""),
                ip=self.as_machine(instance).ip,
                running=instance.get("status") == ACTIVE,
            )
            for instance in answer.get("instances", [])
        ]

    async def fetch(self, provider_id: str) -> Machine | None:
        answer = await self.request("GET", f"/instances/{provider_id}")
        instance = answer.get("instance")
        return self.as_machine(instance) if instance else None

    @staticmethod
    def as_machine(instance: dict) -> Machine:
        """`0.0.0.0` is Vultr's way of saying the address is not assigned yet."""
        ip = instance.get("main_ip", "")
        return Machine(
            provider_id=str(instance["id"]),
            running=instance.get("status") == ACTIVE and instance.get("server_status") in ("ok", "installingbooting"),
            ip="" if ip in ("", "0.0.0.0") else ip,
        )
