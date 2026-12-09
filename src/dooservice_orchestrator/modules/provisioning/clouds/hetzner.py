"""Prices are in the currency the account is billed in, which Hetzner sets per customer.

They include the public IPv4, which Hetzner bills separately; every server here needs one.
"""

from __future__ import annotations

from typing import ClassVar

from ..domain import CloudCatalog, CloudName, CloudServer, Machine, ServerRegion, ServerSize
from .base import Cloud
from .constants import DEFAULT_CURRENCY, HETZNER_IMAGE, HETZNER_RUNNING


class HetznerCloud(Cloud):
    name: ClassVar[CloudName] = CloudName.HETZNER
    base_url: ClassVar[str] = "https://api.hetzner.cloud/v1"

    async def catalog(self) -> CloudCatalog:
        locations = await self.request("GET", "/locations")
        types = await self.request("GET", "/server_types?per_page=100")
        pricing = (await self.request("GET", "/pricing")).get("pricing", {})
        currency = str(pricing.get("currency") or DEFAULT_CURRENCY)
        ipv4 = self.ipv4_price(pricing)
        return CloudCatalog(
            regions=[
                ServerRegion(id=entry["name"], city=entry.get("city", ""), country=entry.get("country", ""))
                for entry in locations.get("locations", [])
            ],
            sizes=[
                size
                for size in (self.as_size(entry, currency, ipv4) for entry in types.get("server_types", []))
                if size is not None
            ],
        )

    @staticmethod
    def ipv4_price(pricing: dict) -> float:
        """Zero when Hetzner does not list it: a slightly low price beats no price."""
        for entry in pricing.get("primary_ips", []):
            if entry.get("type") != "ipv4":
                continue
            prices = entry.get("prices", [])
            if prices:
                return float(prices[0]["price_monthly"]["gross"])
        return 0.0

    def as_size(self, entry: dict, currency: str, ipv4: float) -> ServerSize | None:
        """The per-location prices are what says where a type can be bought; deprecated
        types are still listed but can no longer be ordered."""
        memory_gb = float(entry.get("memory", 0))
        if entry.get("deprecated") or not self.usable(memory_gb):
            return None
        prices = entry.get("prices", [])
        if not prices:
            return None
        return ServerSize(
            id=entry["name"],
            label=entry.get("description", entry["name"]),
            vcpus=int(entry.get("cores", 0)),
            memory_gb=memory_gb,
            disk_gb=int(entry.get("disk", 0)),
            monthly_price=round(float(prices[0]["price_monthly"]["gross"]) + ipv4, 2),
            currency=currency,
            regions=[price["location"] for price in prices],
        )

    async def create(self, name: str, region: str, size: str, user_data: str) -> Machine:
        answer = await self.request(
            "POST",
            "/servers",
            {
                "name": name,
                "server_type": size,
                "image": HETZNER_IMAGE,
                "location": region,
                "user_data": user_data,
                "start_after_create": True,
                "public_net": {"enable_ipv4": True, "enable_ipv6": True},
                "labels": {"managed-by": "dooservice"},
            },
        )
        return self.as_machine(answer["server"])

    async def servers(self) -> list[CloudServer]:
        answer = await self.request("GET", "/servers?per_page=50")
        return [
            CloudServer(
                provider_id=str(server["id"]),
                name=server.get("name", ""),
                region=server.get("datacenter", {}).get("location", {}).get("name", ""),
                size=server.get("server_type", {}).get("name", ""),
                ip=(server.get("public_net", {}).get("ipv4") or {}).get("ip", ""),
                running=server.get("status") == HETZNER_RUNNING,
            )
            for server in answer.get("servers", [])
        ]

    async def fetch(self, provider_id: str) -> Machine | None:
        answer = await self.request("GET", f"/servers/{provider_id}")
        server = answer.get("server")
        return self.as_machine(server) if server else None

    @staticmethod
    def as_machine(server: dict) -> Machine:
        public = server.get("public_net", {}).get("ipv4") or {}
        return Machine(
            provider_id=str(server["id"]),
            running=server.get("status") == HETZNER_RUNNING,
            ip=public.get("ip", ""),
        )
