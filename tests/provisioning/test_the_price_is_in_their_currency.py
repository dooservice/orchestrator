"""What a machine costs, said the way its invoice will say it.

Hetzner bills some accounts in euros and others in dollars, and charges for the public
address apart from the server. The catalogue is read with the customer's own key, so
the account is what decides both.
"""

from __future__ import annotations

from dooservice_orchestrator.modules.provisioning.clouds.hetzner import HetznerCloud

LOCATIONS = {"locations": [{"name": "nbg1", "city": "Nuremberg", "country": "DE"}]}
SERVER_TYPES = {
    "server_types": [
        {
            "name": "cx22",
            "description": "CX22",
            "cores": 2,
            "memory": 4,
            "disk": 40,
            "prices": [{"location": "nbg1", "price_monthly": {"net": "3.85", "gross": "4.59"}}],
        }
    ]
}


IPV4 = {"type": "ipv4", "prices": [{"location": "nbg1", "price_monthly": {"net": "0.50", "gross": "0.60"}}]}


class StubbedHetzner(HetznerCloud):
    def __init__(self, currency: str | None, with_ipv4: bool = True) -> None:
        super().__init__("a-key")
        self.currency = currency
        self.with_ipv4 = with_ipv4
        self.ordered: dict = {}

    async def request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if path.startswith("/locations"):
            return LOCATIONS
        if path.startswith("/server_types"):
            return SERVER_TYPES
        if path.startswith("/pricing"):
            pricing: dict = {}
            if self.currency:
                pricing["currency"] = self.currency
            if self.with_ipv4:
                pricing["primary_ips"] = [IPV4]
            return {"pricing": pricing}
        self.ordered = payload or {}
        return {"server": {"id": 1, "status": "initializing", "public_net": {"ipv4": {"ip": ""}}}}


async def test_the_account_decides_the_currency() -> None:
    catalog = await StubbedHetzner("USD").catalog()

    assert catalog.sizes[0].currency == "USD"


async def test_euros_when_the_provider_does_not_say() -> None:
    """An answer without a currency is Hetzner's own default, not a reason to show a
    price with nothing beside it."""
    catalog = await StubbedHetzner(None).catalog()

    assert catalog.sizes[0].currency == "EUR"


async def test_the_price_carries_the_public_address() -> None:
    """Hetzner charges for the IPv4 apart from the server, and the machine cannot be
    used here without one: 4.59 for the server plus 0.60 for the address."""
    catalog = await StubbedHetzner("EUR").catalog()

    assert catalog.sizes[0].monthly_price == 5.19


async def test_the_server_price_alone_when_there_is_no_address_price() -> None:
    catalog = await StubbedHetzner("EUR", with_ipv4=False).catalog()

    assert catalog.sizes[0].monthly_price == 4.59


async def test_the_machine_is_ordered_with_its_address() -> None:
    """Asked for rather than left to the provider's default: every instance on this
    machine is published in DNS against that address, and its certificates are issued
    over it."""
    hetzner = StubbedHetzner("EUR")

    await hetzner.create("produccion", "nbg1", "cx22", "#!/usr/bin/env bash")

    assert hetzner.ordered["public_net"] == {"enable_ipv4": True, "enable_ipv6": True}
