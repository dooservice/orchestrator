from __future__ import annotations

from typing import ClassVar

import msgspec


class AgentsConfig(msgspec.Struct, forbid_unknown_fields=True):
    """`min_version` can only raise the minimum agent version from the release manifest,
    for when the manifest cannot be reached. An empty `rollout_token` disables the rollout
    report."""

    section: ClassVar[str] = "agents"

    releases_url: str = "https://get.dooservice.sh"
    min_version: str = ""
    rollout_token: str = ""
