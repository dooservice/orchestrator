from __future__ import annotations

from typing import ClassVar

from ..domain import CloudCatalog, CloudName, CloudServer, Machine, ServerRegion, ServerSize
from .base import Cloud
from .constants import ACTIVE, DIGITALOCEAN_IMAGE, MEGABYTES_PER_GIGABYTE


class DigitalOceanCloud(Cloud):
    name: ClassVar[CloudName] = CloudName.DIGITALOCEAN
    base_url: ClassVar[str] = "https://api.digitalocean.com/v2"

    async def catalog(self) -> CloudCatalog:
        regions = await self.request("GET", "/regions?per_page=200")
        sizes = await self.request("GET", "/sizes?per_page=200")
        return CloudCatalog(
            regions=[
                ServerRegion(id=entry["slug"], city=entry.get("name", entry["slug"]), country="")
                for entry in regions.get("regions", [])
                if entry.get("available", True)
            ],
            sizes=[size for size in map(self.as_size, sizes.get("sizes", [])) if size is not None],
        )

    def as_size(self, entry: dict) -> ServerSize | None:
        memory_gb = float(entry.get("memory", 0)) / MEGABYTES_PER_GIGABYTE
        if not entry.get("available", True) or not self.usable(memory_gb):
            return None
        return ServerSize(
            id=entry["slug"],
            label=entry.get("description", entry["slug"]),
            vcpus=int(entry.get("vcpus", 0)),
            memory_gb=memory_gb,
            disk_gb=int(entry.get("disk", 0)),
            monthly_price=round(float(entry.get("price_monthly", 0)), 2),
            currency="USD",
            regions=list(entry.get("regions", [])),
        )

    async def create(self, name: str, region: str, size: str, user_data: str) -> Machine:
        answer = await self.request(
            "POST",
            "/droplets",
            {
                "name": name,
                "region": region,
                "size": size,
                "image": DIGITALOCEAN_IMAGE,
                "user_data": user_data,
                "monitoring": True,
                "tags": ["dooservice"],
            },
        )
        return self.as_machine(answer["droplet"])

    async def servers(self) -> list[CloudServer]:
        answer = await self.request("GET", "/droplets?per_page=200")
        return [
            CloudServer(
                provider_id=str(droplet["id"]),
                name=droplet.get("name", ""),
                region=droplet.get("region", {}).get("slug", ""),
                size=droplet.get("size_slug", ""),
                ip=self.as_machine(droplet).ip,
                running=droplet.get("status") == ACTIVE,
            )
            for droplet in answer.get("droplets", [])
        ]

    async def fetch(self, provider_id: str) -> Machine | None:
        answer = await self.request("GET", f"/droplets/{provider_id}")
        droplet = answer.get("droplet")
        return self.as_machine(droplet) if droplet else None

    @staticmethod
    def as_machine(droplet: dict) -> Machine:
        """A droplet has no networks while it is being built, so an empty address means not yet."""
        addresses = droplet.get("networks", {}).get("v4", [])
        public = next((entry for entry in addresses if entry.get("type") == "public"), None)
        return Machine(
            provider_id=str(droplet["id"]),
            running=droplet.get("status") == ACTIVE,
            ip=public["ip_address"] if public else "",
        )
