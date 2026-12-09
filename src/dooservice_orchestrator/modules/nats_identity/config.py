from __future__ import annotations

from typing import ClassVar

import msgspec


class NatsConfig(msgspec.Struct, forbid_unknown_fields=True):
    """`url` is reached from inside the deployment. `agent_url` is handed to agents with
    every identity: empty leaves each where its installer put it, set it moves them on
    their next renewal."""

    section: ClassVar[str] = "nats"

    url: str = "nats://localhost:4222"
    ws_url: str = "ws://localhost:9222"
    creds_path: str = ""
    account_signing_key: str = ""
    account_public_key: str = ""
    agent_url: str = ""
