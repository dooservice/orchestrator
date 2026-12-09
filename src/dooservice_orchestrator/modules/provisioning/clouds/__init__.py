from __future__ import annotations

from typing import ClassVar

from ..domain import CloudName
from .base import Cloud
from .digitalocean import DigitalOceanCloud
from .hetzner import HetznerCloud
from .vultr import VultrCloud


class Clouds:
    BY_NAME: ClassVar[dict[CloudName, type[Cloud]]] = {
        CloudName.HETZNER: HetznerCloud,
        CloudName.DIGITALOCEAN: DigitalOceanCloud,
        CloudName.VULTR: VultrCloud,
    }

    @classmethod
    def api(cls, cloud: CloudName, token: str) -> Cloud:
        return cls.BY_NAME[cloud](token)
