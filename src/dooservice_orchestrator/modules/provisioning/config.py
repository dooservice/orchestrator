from __future__ import annotations

from typing import ClassVar

import msgspec


class ProvisioningConfig(msgspec.Struct, forbid_unknown_fields=True):
    """The installer is fetched by URL so a new server always installs the current agent.

    `agent_nats_url` is the public NATS address agents reach, not the internal one this
    process uses. Empty refuses to create servers rather than build one that reaches nothing.
    """

    section: ClassVar[str] = "provisioning"

    install_script_url: str = "https://get.dooservice.sh/install.sh"
    agent_nats_url: str = ""
