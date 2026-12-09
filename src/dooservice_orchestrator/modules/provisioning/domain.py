from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

import msgspec


class CloudName(StrEnum):
    HETZNER = "hetzner"
    DIGITALOCEAN = "digitalocean"
    VULTR = "vultr"


class MachineState(StrEnum):
    """`READY` means an agent claimed the server's token, not that the provider reports it running."""

    CREATING = "creating"
    INSTALLING = "installing"
    READY = "ready"
    FAILED = "failed"


class ServerRegion(msgspec.Struct):
    id: str
    city: str
    country: str


class ServerSize(msgspec.Struct):
    """The price is monthly, in the currency the provider bills; it is never converted."""

    id: str
    label: str
    vcpus: int
    memory_gb: float
    disk_gb: int
    monthly_price: float
    currency: str
    regions: list[str]


class CloudCatalog(msgspec.Struct):
    regions: list[ServerRegion]
    sizes: list[ServerSize]


class Machine(msgspec.Struct):
    provider_id: str
    running: bool
    ip: str


class CloudServer(msgspec.Struct):
    """Any machine in the customer's cloud account, whether or not it was ordered from here."""

    provider_id: str
    name: str
    region: str
    size: str
    ip: str
    running: bool
    monthly_price: float = 0.0
    currency: str = ""
    enrolled: bool = False


class CloudCredential(msgspec.Struct):
    """Carries no token on purpose: a secret never loaded into a response cannot leak through one."""

    org_id: uuid.UUID
    cloud: CloudName
    label: str
    token_hint: str
    updated_at: datetime


class ProvisionedServer(msgspec.Struct):
    id: uuid.UUID
    org_id: uuid.UUID
    cloud: CloudName
    provider_id: str
    name: str
    region: str
    size: str
    ip: str
    state: MachineState
    detail: str
    token_id: uuid.UUID | None
    created_at: datetime
